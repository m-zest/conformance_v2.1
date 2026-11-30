"""Sustainability API: energy and location-based CO2e of recorded AI traffic, with methods and sources."""
from __future__ import annotations

import csv
import io
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_session
from ..models import Admin, Application, CopilotUsageDaily, RequestImpact, RequestLog, UseCase, User
from ..security import admin_only, analyst_or_admin, any_role
from ..sustainability import METHODS, reference
from ..sustainability.impacts import ecologits_version
from ..sustainability.profile import ProfileError
from ..sustainability.service import sustainability
from .common import iso, window

router = APIRouter(prefix="/api/sustainability", tags=["sustainability"])
I, R = RequestImpact, RequestLog

BASIS = ("Location-based: energy x the average emission factor of the grid where the model runs. "
         "Market-based figures (green-energy contracts, certificates) are not included.")
RANGE_FIELDS = (("energy_kwh", "energy_kwh"), ("co2e_kg", "gwp_kg"), ("co2e_usage_kg", "gwp_usage_kg"),
                ("co2e_embodied_kg", "gwp_embodied_kg"), ("water_l", "water_l"))


def _zero() -> dict[str, Any]:
    return {"requests": 0, "output_tokens": 0, "methods": dict.fromkeys(METHODS, 0),
            **{name: {"min": 0.0, "max": 0.0} for name, _ in RANGE_FIELDS}}


def _add(acc: dict[str, Any], imp: RequestImpact, output_tokens: int) -> None:
    acc["requests"] += 1
    acc["methods"][imp.method] = acc["methods"].get(imp.method, 0) + 1
    if imp.method == "not_estimable":
        return
    acc["output_tokens"] += output_tokens
    for name, column in RANGE_FIELDS:
        acc[name]["min"] += getattr(imp, f"{column}_min") or 0.0
        acc[name]["max"] += getattr(imp, f"{column}_max") or 0.0


def _per_1k(acc: dict[str, Any]) -> dict[str, float] | None:
    estimable = acc["requests"] - acc["methods"].get("not_estimable", 0)
    if not estimable:
        return None
    return {"min": acc["co2e_kg"]["min"] * 1000 / estimable, "max": acc["co2e_kg"]["max"] * 1000 / estimable}


def _status() -> dict[str, Any]:
    prof = sustainability.profile()
    if isinstance(prof, ProfileError):
        return {"enabled": settings.sustainability_enabled, "profile_error": str(prof), "problems": []}
    return {
        "enabled": settings.sustainability_enabled, "profile": prof.path, "profile_error": None,
        "country": prof.country, "country_configured": bool(prof.country),
        # The country only matters when the profile has local or on-premises deployments.
        "country_needed": any(d.get("provider") == "local" for d in prof.deployments),
        "problems": prof.problems,
        "hourly_grid": sustainability.hourly is not None, "power_sampler": sustainability.sampler is not None,
        "cpu_server_watts": prof.cpu_server_watts, "company_factors": sorted(prof.company_factors),
        "ecologits_version": ecologits_version(), "basis": BASIS,
    }


async def _rows(session: AsyncSession, start: datetime, end: datetime):
    return (await session.execute(
        select(I, R.app_id, R.user_id, R.model, R.output_tokens, R.input_tokens)
        .join(R, R.id == I.request_id).where(I.ts >= start, I.ts < end))).all()


@router.get("/status")
async def status(_: Admin = Depends(any_role)):
    return _status()


@router.get("/summary")
async def summary(range: str = "30d", _: Admin = Depends(any_role), session: AsyncSession = Depends(get_session)):
    start, end, unit = window(range)
    rows = await _rows(session, start, end)
    forwarded = (await session.execute(select(R.id).where(R.ts >= start, R.ts < end, R.action != "blocked"))).all()
    total = _zero()
    series: dict[str, dict[str, Any]] = {}
    zones: dict[str, dict[str, Any]] = {}
    gaps: dict[str, int] = defaultdict(int)
    all_tokens = estimable_tokens = 0
    for imp, _app, _user, _model, out_tokens, in_tokens in rows:
        _add(total, imp, out_tokens or 0)
        all_tokens += (out_tokens or 0) + (in_tokens or 0)
        if imp.method == "not_estimable":
            gaps[imp.reason or "Unknown"] += 1
            continue
        estimable_tokens += (out_tokens or 0) + (in_tokens or 0)
        ts = imp.ts.astimezone(timezone.utc)
        key = ts.replace(minute=0, second=0, microsecond=0, **({"hour": 0} if unit == "day" else {}))
        bucket = series.setdefault(key.strftime("%Y-%m-%dT%H:%M:%SZ"), _zero())
        _add(bucket, imp, out_tokens or 0)
        zone = zones.setdefault(imp.zone or "?", {"zone": imp.zone, "requests": 0, "factors": {}})
        zone["requests"] += 1
        zone["factors"][(imp.grid_basis, imp.grid_gco2e_per_kwh, imp.grid_source, imp.grid_year)] = imp.grid_note
    step = timedelta(hours=1) if unit == "hour" else timedelta(days=1)
    cursor = start.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
    if unit == "day":
        cursor = cursor.replace(hour=0)
    trend = []
    while cursor < end:
        k = cursor.strftime("%Y-%m-%dT%H:%M:%SZ")
        b = series.get(k)
        trend.append({"t": k, "co2e_kg_min": b["co2e_kg"]["min"] if b else 0.0,
                      "co2e_kg_max": b["co2e_kg"]["max"] if b else 0.0,
                      "energy_kwh_min": b["energy_kwh"]["min"] if b else 0.0,
                      "energy_kwh_max": b["energy_kwh"]["max"] if b else 0.0})
        cursor += step
    observed = (await session.execute(select(func.sum(CopilotUsageDaily.interactions)).where(
        CopilotUsageDaily.day >= start.date(), CopilotUsageDaily.day <= end.date()))).scalar() or 0
    observed_gaps = ([{"reason": "Observed tool: GitHub Copilot usage reports give interaction counts, not tokens or "
                                 "models", "requests": int(observed), "observed": True}] if observed else [])
    names = {**{z: f.name for z, f in reference.grid_factors().items()}, "EU27": "EU-27 average", "WORLD": "World average"}
    estimable = total["requests"] - total["methods"]["not_estimable"]
    return {
        "range": range, "start": iso(start), "end": iso(end), "unit": unit, "status": _status(),
        "totals": {**total, "co2e_per_1k_requests": _per_1k(total)},
        "coverage": {"requests_forwarded": len(forwarded), "requests_with_figures": estimable,
                     "requests_not_estimable": total["methods"]["not_estimable"],
                     "requests_not_assessed": max(len(forwarded) - total["requests"], 0),
                     "requests_pct": round(100 * estimable / len(forwarded), 1) if forwarded else None,
                     "tokens_pct": round(100 * estimable_tokens / all_tokens, 1) if all_tokens else None},
        "series": trend,
        "zones": sorted(({"zone": z["zone"], "name": names.get(z["zone"] or "", z["zone"]), "requests": z["requests"],
                          "factors": [{"basis": b, "gco2e_per_kwh": v, "source": s, "year": y, "note": n}
                                      for (b, v, s, y), n in z["factors"].items()]}
                         for z in zones.values()), key=lambda z: -z["requests"]),
        "gaps": sorted([*({"reason": k, "requests": v, "observed": False} for k, v in gaps.items()), *observed_gaps],
                       key=lambda g: -g["requests"]),
    }


@router.get("/breakdown")
async def breakdown(by: str = Query("tool", pattern="^(tool|team|model|use_case)$"), range: str = "30d",
                    _: Admin = Depends(any_role), session: AsyncSession = Depends(get_session)):
    start, end, _unit = window(range)
    rows = await _rows(session, start, end)
    apps = {a.id: a for a in (await session.execute(select(Application))).scalars()}
    users = {u.id: u for u in (await session.execute(select(User))).scalars()}
    cases: dict[str, list[UseCase]] = defaultdict(list)
    for uc in (await session.execute(select(UseCase).where(UseCase.app_id.is_not(None)))).scalars():
        cases[uc.app_id].append(uc)
    groups: dict[str, dict[str, Any]] = {}
    labels: dict[str, str] = {}
    links: dict[str, dict[str, Any]] = {}
    for imp, app_id, user_id, model, out_tokens, _in in rows:
        if by == "tool":
            key, label = app_id or "-", apps[app_id].name if app_id in apps else "Unknown tool"
        elif by == "team":
            team = users[user_id].team if user_id in users else None
            key, label = team or "-", team or "No team"
        elif by == "model":
            key, label = model or "-", model or "Unknown model"
        else:
            linked = sorted(cases.get(app_id or "", []), key=lambda u: u.ref)
            key = ",".join(u.ref for u in linked) or "-"
            label = "; ".join(f"{u.ref} {u.name}" for u in linked) or "No use case linked to the tool"
            links[key] = {"use_cases": [{"id": u.id, "ref": u.ref, "name": u.name} for u in linked], "app_id": app_id}
        labels[key] = label
        if by == "tool":
            links[key] = {"app_id": app_id}
        elif by == "team":
            links[key] = {"team": key if key != "-" else None}
        elif by == "model":
            links[key] = {"model": model}
        _add(groups.setdefault(key, _zero()), imp, out_tokens or 0)
    items = []
    for key, acc in groups.items():
        per_mtok = None
        if acc["output_tokens"]:
            per_mtok = {"min": acc["co2e_kg"]["min"] * 1e6 / acc["output_tokens"],
                        "max": acc["co2e_kg"]["max"] * 1e6 / acc["output_tokens"]}
        items.append({"key": key, "label": labels[key], "link": {**links.get(key, {}), "impact_method": "any"}, **acc, "co2e_per_1k_requests": _per_1k(acc),
                      "co2e_per_million_output_tokens": per_mtok})
    items.sort(key=lambda x: (-x["co2e_kg"]["max"], -x["requests"]))
    return {"by": by, "range": range, "items": items}


EXPORT_COLUMNS = (
    "request_id", "ts", "tool", "team", "model", "use_cases", "deployment", "provider", "zone", "zone_basis",
    "zone_note", "method", "method_detail", "reason", "input_tokens", "output_tokens", "tokens_estimated",
    "energy_kwh_min", "energy_kwh_max", "co2e_kg_min", "co2e_kg_max", "co2e_usage_kg_min", "co2e_usage_kg_max",
    "co2e_embodied_kg_min", "co2e_embodied_kg_max", "water_l_min", "water_l_max", "grid_basis",
    "grid_gco2e_per_kwh", "grid_source", "grid_year", "grid_time", "ecologits_version", "model_key",
    "size_source", "warnings", "co2e_basis",
)


@router.get("/export")
async def export(format: str = Query("csv", pattern="^(csv|json)$"), range: str = "30d",
                 _: Admin = Depends(analyst_or_admin), session: AsyncSession = Depends(get_session)):
    start, end, _unit = window(range)
    rows = await _rows(session, start, end)
    apps = {a.id: a for a in (await session.execute(select(Application))).scalars()}
    users = {u.id: u for u in (await session.execute(select(User))).scalars()}
    cases: dict[str, list[str]] = defaultdict(list)
    for uc in (await session.execute(select(UseCase).where(UseCase.app_id.is_not(None)))).scalars():
        cases[uc.app_id].append(uc.ref)
    records = []
    for imp, app_id, user_id, model, out_tokens, in_tokens in sorted(rows, key=lambda r: r[0].ts):
        records.append({
            "request_id": imp.request_id, "ts": iso(imp.ts), "tool": apps[app_id].slug if app_id in apps else "",
            "team": users[user_id].team if user_id in users else "", "model": model,
            "use_cases": ";".join(sorted(cases.get(app_id or "", []))), "deployment": imp.deployment,
            "provider": imp.provider, "zone": imp.zone, "zone_basis": imp.zone_basis, "zone_note": imp.zone_note,
            "method": imp.method, "method_detail": imp.method_detail, "reason": imp.reason,
            "input_tokens": in_tokens, "output_tokens": out_tokens, "tokens_estimated": imp.tokens_estimated,
            "energy_kwh_min": imp.energy_kwh_min, "energy_kwh_max": imp.energy_kwh_max,
            "co2e_kg_min": imp.gwp_kg_min, "co2e_kg_max": imp.gwp_kg_max,
            "co2e_usage_kg_min": imp.gwp_usage_kg_min, "co2e_usage_kg_max": imp.gwp_usage_kg_max,
            "co2e_embodied_kg_min": imp.gwp_embodied_kg_min, "co2e_embodied_kg_max": imp.gwp_embodied_kg_max,
            "water_l_min": imp.water_l_min, "water_l_max": imp.water_l_max, "grid_basis": imp.grid_basis,
            "grid_gco2e_per_kwh": imp.grid_gco2e_per_kwh, "grid_source": imp.grid_source, "grid_year": imp.grid_year,
            "grid_time": imp.grid_time, "ecologits_version": imp.ecologits_version, "model_key": imp.model_key,
            "size_source": imp.size_source, "warnings": ";".join(imp.warnings or []), "co2e_basis": "location-based",
        })
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    if format == "json":
        body = json.dumps({"basis": BASIS, "range": range, "start": iso(start), "end": iso(end),
                           "status": _status(), "requests": records}, indent=1, default=str)
        return Response(body, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="ai-impacts-{stamp}.json"'})
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_COLUMNS)
    writer.writeheader()
    writer.writerows(records)
    return Response(buffer.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="ai-impacts-{stamp}.csv"'})


@router.get("/method")
async def method(_: Admin = Depends(any_role)):
    prof = sustainability.profile()
    factors = reference.grid_factors()
    first = next(iter(factors.values()))
    deployments = []
    if not isinstance(prof, ProfileError):
        for dep in prof.deployments:
            deployments.append({"name": dep.get("name"), "match": dep.get("match") or {}, "provider": dep["provider"],
                                "region": dep.get("region"), "deployment_type": dep.get("deployment_type"),
                                "hardware": dep.get("hardware"),
                                "company_energy": dep.get("company_energy")})
    from ecologits.tracers.utils import PROVIDER_CONFIG_MAP

    return {
        "status": _status(), "basis": BASIS,
        "grid_factors": {"source": first.source, "source_url": first.source_url,
                         "items": [{"zone": f.zone, "name": f.name, "gco2e_per_kwh": f.gco2e_per_kwh, "year": f.year}
                                   for f in factors.values()]},
        "company_factors": [] if isinstance(prof, ProfileError) else
        [{"zone": z, **v} for z, v in sorted(prof.company_factors.items())],
        "open_models": [{"id": m.id, "total_b": m.total, "active_b": m.active, "source": m.source,
                         "source_text": m.source_text}
                        for m in ([] if isinstance(prof, ProfileError) else prof.models)],
        "provider_defaults": {name: {"location": c.datacenter_location, "pue": str(c.datacenter_pue)}
                              for name, c in PROVIDER_CONFIG_MAP.items() if name != "huggingface_hub"},
        "deployments": deployments,
    }


@router.post("/recompute")
async def recompute(actor: Admin = Depends(admin_only)):
    try:
        return await sustainability.recompute(actor=actor.email)
    except ProfileError as exc:
        raise HTTPException(400, str(exc)) from exc


async def impact_for_request(session: AsyncSession, request_id: str) -> dict[str, Any] | None:
    imp = (await session.execute(select(I).where(I.request_id == request_id))).scalar_one_or_none()
    if imp is None:
        return None
    return {c: getattr(imp, c) for c in I.__table__.columns.keys() if c != "request_id"} | {
        "ts": iso(imp.ts), "computed_at": iso(imp.computed_at), "co2e_basis": "location-based"}
