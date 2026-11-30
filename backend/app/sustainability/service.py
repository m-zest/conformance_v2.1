"""Runs the impact calculation for recorded requests: in the recorder's background worker, never on the
request path, plus a loop that replaces estimates with GPU measurements and a recompute for history."""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select

from ..config import settings
from ..models import Application, RequestImpact, RequestLog
from . import grid as grid_mod
from . import impacts
from . import profile as profile_mod
from .impacts import Impact, Measurement, RequestFacts
from .profile import Profile, ProfileError
from .sampler import Interval, MeasuredQueue, PowerSampler, energy_shares

log = logging.getLogger("conformance.sustainability")

SPAN_FIELDS = {
    "conformance.impact_method": "method",
    "conformance.impact_zone": "zone",
    "conformance.energy_kwh_min": "energy_kwh_min",
    "conformance.energy_kwh_max": "energy_kwh_max",
    "conformance.co2e_kg_min": "gwp_kg_min",
    "conformance.co2e_kg_max": "gwp_kg_max",
    "conformance.grid_gco2e_per_kwh": "grid_gco2e_per_kwh",
    "conformance.grid_source": "grid_source",
}


def span_attributes(impact: Impact | RequestImpact) -> dict[str, Any]:
    attrs = {key: getattr(impact, field) for key, field in SPAN_FIELDS.items() if getattr(impact, field) is not None}
    attrs["conformance.co2e_basis"] = "location-based"
    return attrs


def to_row(request_id: str, ts: datetime, impact: Impact) -> RequestImpact:
    data = impact.as_dict()
    return RequestImpact(request_id=request_id, ts=ts, computed_at=datetime.now(UTC),
                         **{k: v for k, v in data.items() if k in RequestImpact.__table__.columns})


class SustainabilityService:
    def __init__(self) -> None:
        self.queue = MeasuredQueue()
        self.hourly: grid_mod.HourlyGrid | None = None
        self.sampler: PowerSampler | None = None
        self.failed = 0
        self._task: asyncio.Task | None = None

    # ---- configuration ----------------------------------------------------------------------------------

    def profile(self) -> Profile | ProfileError:
        return profile_mod.active()

    def configure(self) -> None:
        prof = self.profile()
        if isinstance(prof, ProfileError):
            return
        if settings.electricitymaps_api_key and prof.hourly != "off":
            self.hourly = grid_mod.HourlyGrid(settings.electricitymaps_api_key, zones=prof.electricitymaps_zones)
        if prof.power_sampler_url:
            self.sampler = PowerSampler(prof.power_sampler_url)

    def start(self) -> None:
        self.configure()
        if self.sampler is not None and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._measure_loop(), name="power-measurements")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    # ---- one request ------------------------------------------------------------------------------------

    async def assess(self, facts: RequestFacts, ts: datetime) -> Impact | None:
        """The impact of a finished request; None when sustainability is off or the request was blocked."""
        if not settings.sustainability_enabled:
            return None
        prof = self.profile()
        if isinstance(prof, ProfileError):
            return None
        try:
            placed = prof.place(facts.model, facts.protocol, facts.tool)
            grid = await grid_mod.factor(placed.zone, ts, prof, self.hourly) if placed.zone else None
            impact = impacts.compute(facts, placed, prof, grid)
        except Exception:
            self.failed += 1
            log.exception("impact calculation failed for %s", facts.request_id)
            return None
        if impact and placed.provider == "local" and placed.hardware == "gpu" and self.sampler is not None:
            end = ts + timedelta(seconds=max(facts.latency_s, 0.001))
            self.queue.add(Interval(facts.request_id, ts, end, facts.output_tokens))
            impact.warnings.append("measurement-pending")
        return impact

    @staticmethod
    def facts_from_row(row: RequestLog, tool: str) -> RequestFacts:
        seconds = (row.upstream_ms or row.latency_ms or 0.0) / 1000
        return RequestFacts(request_id=row.id, model=row.model, protocol=row.protocol, tool=tool, source=row.source,
                            action=row.action, output_tokens=int(row.output_tokens or 0),
                            input_tokens=int(row.input_tokens or 0), latency_s=seconds,
                            tokens_estimated=bool(row.usage_estimated))

    # ---- GPU measurements -------------------------------------------------------------------------------

    async def _measure_loop(self) -> None:
        while True:
            try:
                await self.measure_due()
            except Exception:
                log.exception("power measurement failed")
            await asyncio.sleep(15)

    async def measure_due(self, now: datetime | None = None) -> int:
        """Replace the estimate of every local GPU request that is due with its measured energy."""
        if self.sampler is None:
            return 0
        from ..db import SessionLocal

        due = self.queue.due(now)
        done = 0
        for interval in due:
            group = self.queue.overlapping(interval)
            start, end = min(i.start for i in group), max(i.end for i in group)
            found = await self.sampler.samples(start - timedelta(seconds=1), end + timedelta(seconds=1))
            if found is None:
                continue   # sampler unreachable: the estimate stays, with its measurement-pending warning
            points, device = found
            joules = energy_shares(points, group).get(interval.request_id, 0.0)
            async with SessionLocal() as session, session.begin():
                row = (await session.execute(select(RequestLog).where(RequestLog.id == interval.request_id))
                       ).scalar_one_or_none()
                if row is None:
                    continue
                tool = await _tool_slug(session, row.app_id)
                prof = self.profile()
                if isinstance(prof, ProfileError):
                    continue
                placed = prof.place(row.model, row.protocol, tool)
                grid = await grid_mod.factor(placed.zone, row.ts, prof, self.hourly) if placed.zone else None
                measured = Measurement(energy_kwh=joules / 3_600_000,
                                       detail=f"Measured: NVML board power of {device}, {len(points)} readings")
                impact = impacts.compute(self.facts_from_row(row, tool), placed, prof, grid, measured)
                if impact is not None:
                    await session.execute(delete(RequestImpact).where(RequestImpact.request_id == row.id))
                    session.add(to_row(row.id, row.ts, impact))
                    done += 1
        return done

    # ---- history ----------------------------------------------------------------------------------------

    async def recompute(self, since: datetime | None = None, actor: str = "system") -> dict[str, Any]:
        """Recalculate stored impacts, for example after an EcoLogits or factor update. Audited."""
        from ..db import SessionLocal
        from ..security import audit

        prof = self.profile()
        if isinstance(prof, ProfileError):
            raise prof
        counts: dict[str, int] = {}
        async with SessionLocal() as session:
            slugs = {a.id: a.slug for a in (await session.execute(select(Application))).scalars()}
            query = select(RequestLog).order_by(RequestLog.ts)
            if since is not None:
                query = query.where(RequestLog.ts >= since)
            rows = (await session.execute(query)).scalars().all()
        for start in range(0, len(rows), 500):
            batch = rows[start:start + 500]
            async with SessionLocal() as session, session.begin():
                ids = [r.id for r in batch]
                await session.execute(delete(RequestImpact).where(RequestImpact.request_id.in_(ids)))
                for row in batch:
                    facts = self.facts_from_row(row, slugs.get(row.app_id or "", ""))
                    placed = prof.place(facts.model, facts.protocol, facts.tool)
                    grid = await grid_mod.factor(placed.zone, row.ts, prof, self.hourly) if placed.zone else None
                    impact = impacts.compute(facts, placed, prof, grid)
                    if impact is None:
                        continue
                    session.add(to_row(row.id, row.ts, impact))
                    counts[impact.method] = counts.get(impact.method, 0) + 1
        details = {"requests": sum(counts.values()), "by_method": counts, "since": since.isoformat() if since else None,
                   "ecologits": impacts.ecologits_version(), "profile": prof.path}
        async with SessionLocal() as session, session.begin():
            await audit(session, actor, "sustainability.recompute", "request_impacts", details)
        log.info("recomputed %d request impacts", details["requests"])
        return details


async def _tool_slug(session, app_id: str | None) -> str:
    if not app_id:
        return ""
    app = (await session.execute(select(Application).where(Application.id == app_id))).scalar_one_or_none()
    return app.slug if app else ""


sustainability = SustainabilityService()
