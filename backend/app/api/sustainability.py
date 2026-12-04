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
from ..models import (
    Admin,
    Application,
    CopilotUsageDaily,
    PlatformFootprint,
    RequestImpact,
    RequestLog,
    UseCase,
    User,
)
from ..security import admin_only, analyst_or_admin, any_role
from ..sustainability import METHODS, reference
from ..sustainability import sampler as sampler_mod
from ..sustainability.impacts import ecologits_version
from ..sustainability.profile import PUE_SUGGESTED, ProfileError
from ..sustainability.service import sustainability
from .common import iso, window

router = APIRouter(prefix="/api/sustainability", tags=["sustainability"])
I, R = RequestImpact, RequestLog

BASIS = ("Location-based: energy x the average emission factor of the grid where the model runs. "
         "Market-based figures (green-energy contracts, certificates) are not included, except where the "
         "company provided a market-based factor: then they are shown next to the location-based figure.")
RANGE_FIELDS = (("energy_kwh", "energy_kwh"), ("co2e_kg", "gwp_kg"), ("co2e_usage_kg", "gwp_usage_kg"),
                ("co2e_embodied_kg", "gwp_embodied_kg"), ("water_l", "water_l"))


def _zero() -> dict[str, Any]:
    return {"requests": 0, "output_tokens": 0, "methods": dict.fromkeys(METHODS, 0), "market_requests": 0,
            "co2e_market_kg": {"min": 0.0, "max": 0.0},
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
    if imp.gwp_market_kg_max is not None:
        acc["market_requests"] += 1
        acc["co2e_market_kg"]["min"] += imp.gwp_market_kg_min or 0.0
        acc["co2e_market_kg"]["max"] += imp.gwp_market_kg_max or 0.0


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
        "problems": prof.problems, "problems_plain": [_plain(p) for p in prof.problems],
        "hourly_grid": sustainability.hourly is not None, "power_sampler": sustainability.sampler is not None,
        "cpu_server_watts": prof.cpu_server_watts, "company_factors": sorted(prof.company_factors),
        "ecologits_version": ecologits_version(), "basis": BASIS,
        "pue": prof.pue, "pue_set": prof.pue_set, "pue_suggested": PUE_SUGGESTED,
        "platform_meter": sustainability.platform_meter is not None, "platform_status": sustainability.platform_status,
        "market_factors": len(prof.market_factors),
        "embodied": None if prof.embodied is None else {
            "source": prof.embodied.source, "g_per_gpu_hour": prof.embodied.kg_per_gpu_hour * 1000,
            "g_per_cpu_server_hour": (prof.embodied.kg_per_cpu_server_hour or 0) * 1000 or None,
            "lifetime_years": prof.embodied.lifetime_years},
    }


PLAIN = (
    ("Hardware manufacturing of CPU-only servers", ("The emissions from making your CPU-only servers are not included "
                                                    "yet. An administrator can add the server maker's published figure "
                                                    "in the sustainability settings.")),
    ("No yearly grid factor for", ("There is no published electricity mix for your data-centre country, so the European "
                                   "average is used. An administrator can add your supplier's figure in the "
                                   "sustainability settings.")),
    ("PUE not set", None),
    ("The installation country is not configured", None),
)


def _plain(problem: str) -> str | None:
    for prefix, text in PLAIN:
        if problem.startswith(prefix):
            return text
    return "A sustainability setting needs attention. An administrator can see the details in Settings."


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
    prof = sustainability.profile()
    home = None if isinstance(prof, ProfileError) else prof.country
    everyday = reference.everyday((total["energy_kwh"]["min"], total["energy_kwh"]["max"]),
                                  (total["co2e_kg"]["min"], total["co2e_kg"]["max"]), home or "EU27")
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
        "everyday": everyday,
        "comparison": _comparison(rows),
        "platform": await _platform(session, start, end),
    }


# What makes two models' figures comparable: the same parts of the footprint are included.
def _not_comparable(imp: RequestImpact) -> str | None:
    warns = set(imp.warnings or [])
    if imp.method == "company_provided":
        return "Company-provided energy: hardware manufacturing is not included"
    if not imp.gwp_embodied_kg_max:
        return "Hardware manufacturing is not included"
    if "pue-not-set" in warns:
        return "Data-centre overhead (PUE) is not set for your own servers"
    if "cpu-ram-not-included" in warns:
        return "Only the GPU was read; CPU and memory are missing"
    return None


def _comparison(rows) -> list[dict[str, Any]]:
    """CO2e per 1,000 requests for each model, and whether its figures can be compared with the others'."""
    models: dict[str, dict[str, Any]] = {}
    for imp, _app, _user, model, out_tokens, _in in rows:
        if imp.method == "not_estimable":
            continue
        m = models.setdefault(model or "?", {**_zero(), "local": False, "reasons": defaultdict(int)})
        _add(m, imp, out_tokens or 0)
        m["local"] = m["local"] or imp.provider == "local"
        reason = _not_comparable(imp)
        if reason:
            m["reasons"][reason] += 1
    out = []
    for name, m in models.items():
        reasons = sorted(m["reasons"], key=lambda r: -m["reasons"][r])
        methods = {k: v for k, v in m["methods"].items() if v}
        out.append({"model": name, "kind": "own servers" if m["local"] else "cloud", "requests": m["requests"],
                    "co2e_per_1k_requests": _per_1k(m), "methods": methods, "comparable": not reasons,
                    "not_comparable_because": reasons[0] if reasons else None})
    out.sort(key=lambda x: (not x["comparable"], (x["co2e_per_1k_requests"] or {"max": 0})["max"]))
    return out


async def _platform(session: AsyncSession, start: datetime, end: datetime) -> dict[str, Any]:
    rows = (await session.execute(select(PlatformFootprint).where(PlatformFootprint.period_start >= start,
                                                                  PlatformFootprint.period_start < end))).scalars().all()
    configured = sustainability.platform_meter is not None
    if not rows:
        return {"configured": configured, "periods": 0, "status": sustainability.platform_status}
    market = [r for r in rows if r.co2e_market_kg is not None]
    first, last = min(r.period_start for r in rows), max(r.period_end for r in rows)
    return {
        "configured": configured, "periods": len(rows), "status": sustainability.platform_status,
        "from": iso(first), "to": iso(last), "hours": sum((r.period_end - r.period_start).total_seconds()
                                                          for r in rows) / 3600,
        "energy_kwh": sum(r.energy_kwh for r in rows), "co2e_kg": sum(r.co2e_kg or 0.0 for r in rows),
        "co2e_market_kg": sum(r.co2e_market_kg or 0.0 for r in market) if market else None,
        "cpu_kwh": sum(r.cpu_kwh for r in rows), "ram_kwh": sum(r.ram_kwh for r in rows),
        "gpu_kwh": sum(r.gpu_kwh for r in rows), "pue": rows[-1].pue,
        "cpu_methods": sorted({r.cpu_method for r in rows}), "cpu_detail": rows[-1].cpu_detail,
        "ram_detail": rows[-1].ram_detail, "zone": rows[-1].zone, "zone_name": _zone_name(rows[-1].zone),
        "grid_gco2e_per_kwh": rows[-1].grid_gco2e_per_kwh,
        "grid_source": rows[-1].grid_source, "grid_year": rows[-1].grid_year,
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
    "co2e_embodied_kg_min", "co2e_embodied_kg_max", "embodied_method", "water_l_min", "water_l_max",
    "energy_gpu_kwh", "energy_cpu_kwh", "energy_ram_kwh", "gpu_energy_method", "cpu_energy_method",
    "ram_energy_method", "pue", "grid_basis", "grid_gco2e_per_kwh", "grid_source", "grid_year", "grid_time",
    "market_gco2e_per_kwh", "market_source", "market_year", "co2e_market_kg_min", "co2e_market_kg_max",
    "ecologits_version", "model_key", "size_source", "warnings", "co2e_basis",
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
            "embodied_method": imp.embodied_method,
            "water_l_min": imp.water_l_min, "water_l_max": imp.water_l_max,
            "energy_gpu_kwh": imp.energy_gpu_kwh, "energy_cpu_kwh": imp.energy_cpu_kwh,
            "energy_ram_kwh": imp.energy_ram_kwh, "gpu_energy_method": imp.gpu_energy_method,
            "cpu_energy_method": imp.cpu_energy_method, "ram_energy_method": imp.ram_energy_method, "pue": imp.pue,
            "market_gco2e_per_kwh": imp.market_gco2e_per_kwh, "market_source": imp.market_source,
            "market_year": imp.market_year, "co2e_market_kg_min": imp.gwp_market_kg_min,
            "co2e_market_kg_max": imp.gwp_market_kg_max,
            "grid_basis": imp.grid_basis,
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


@router.get("/sources")
async def sources(_: Admin = Depends(any_role)):
    """Every data source behind the figures, with what it provides, how often it updates and its state here."""
    prof = sustainability.profile()
    factors = reference.grid_factors()
    years = sorted({f.year for f in factors.values()})
    sampler_health = platform_health = None
    if not isinstance(prof, ProfileError):
        if prof.power_sampler_url:
            sampler_health = await sampler_mod.health(prof.power_sampler_url)
        if prof.platform_meter_url:
            platform_health = await sampler_mod.health(prof.platform_meter_url)
    first = next(iter(factors.values()))
    eq = reference.equivalents()
    return {
        "ecologits_version": ecologits_version(),
        "grid": {"source": first.source, "source_url": first.source_url, "years": years,
                 "hourly": sustainability.hourly is not None},
        "power_sampler": {"configured": sampler_health is not None or (not isinstance(prof, ProfileError)
                                                                        and bool(prof.power_sampler_url)),
                          "health": sampler_health},
        "platform_meter": {"configured": not isinstance(prof, ProfileError) and bool(prof.platform_meter_url),
                           "health": platform_health},
        "open_models": 0 if isinstance(prof, ProfileError) else len(prof.models),
        "company": {} if isinstance(prof, ProfileError) else {
            "grid_factors": sorted(prof.company_factors), "market_factors": len(prof.market_factors),
            "energy_deployments": [d.get("name") for d in prof.deployments if d.get("company_energy")]},
        "embodied": None if isinstance(prof, ProfileError) or prof.embodied is None else prof.embodied.source,
        "equivalents": {"car": {k: eq["car"][k] for k in ("label", "gco2e_per_km", "year", "source", "source_url")},
                        "electricity": {k: eq["electricity_per_person"][k] for k in ("label", "source", "source_url")},
                        "retrieved": str(eq.get("retrieved"))},
    }


def _zone_name(zone: str | None) -> str:
    names = {**{z: f.name for z, f in reference.grid_factors().items()}, "EU27": "the EU (average)",
             "WORLD": "the world (average)"}
    return names.get(zone or "", zone or "an unknown place")


def _component_text(part: str, method: str | None, detail: str) -> str:
    if part == "gpu":
        return "Read from the graphics card's power sensor (NVML)"
    if part == "cpu" and detail.startswith("Request duration"):
        return f"Estimated: {detail}"
    if part == "cpu":
        return ("Read from the processor's energy counters by CodeCarbon" if method == "measured"
                else "Estimated by CodeCarbon from how busy the processor was and its rated power")
    return "Estimated by CodeCarbon from the installed memory"


def _step(label: str, text: str, value: Any = None, unit: str = "") -> dict[str, Any]:
    return {"label": label, "text": text, "value": value, "unit": unit}


def _rng(lo: float | None, hi: float | None) -> dict[str, float | None]:
    return {"min": lo, "max": hi}


@router.get("/examples")
async def examples(_: Admin = Depends(any_role), session: AsyncSession = Depends(get_session)):
    """One cloud and one local request from this installation, calculated step by step from stored data."""
    out: dict[str, Any] = {"cloud": None, "local": None}
    for kind in ("cloud", "local"):
        query = (select(I, R).join(R, R.id == I.request_id).where(I.method != "not_estimable",
                                                                   I.energy_kwh_max.is_not(None))
                 .order_by(I.ts.desc()).limit(1))
        query = query.where(I.provider == "local") if kind == "local" else query.where(I.provider != "local")
        if kind == "cloud":
            query = query.where(I.method == "estimated")
        found = None
        if kind == "local":   # prefer a request read from the hardware
            found = (await session.execute(query.where(I.pue.is_not(None)))).first()
        found = found or (await session.execute(query)).first()
        if found is None:
            continue
        imp, req = found
        grid = imp.grid_gco2e_per_kwh or 0.0
        where = _zone_name(imp.zone)
        steps = [_step("The request", f"{req.model}: {req.input_tokens or 0} input and {req.output_tokens or 0} output "
                                      f"tokens on {iso(imp.ts)}",
                       {"output_tokens": req.output_tokens, "input_tokens": req.input_tokens})]
        if kind == "cloud":
            steps.append(_step("Energy used", f"EcoLogits {imp.ecologits_version} estimates the energy of generating "
                                              f"{req.output_tokens} tokens with this model, including the data "
                                              "centre's overhead", _rng(imp.energy_kwh_min, imp.energy_kwh_max), "kWh"))
        else:
            parts = [(n, getattr(imp, f"energy_{n}_kwh"), getattr(imp, f"{n}_energy_method")) for n in ("gpu", "cpu", "ram")]
            parts = [(n, v, m) for n, v, m in parts if v is not None]
            it = sum(v for _, v, _ in parts)
            for n, v, m in parts:
                steps.append(_step(f"{n.upper()} energy", _component_text(n, m, imp.method_detail or ""), v, "kWh"))
            if parts:
                steps.append(_step("Energy of the hardware", " + ".join(n.upper() for n, _, _ in parts), it, "kWh"))
            if imp.pue is None:
                steps.append(_step("Energy used", f"{imp.method_detail}: estimated by EcoLogits, including its "
                                                  "data-centre overhead (no power reading for this request)",
                                   _rng(imp.energy_kwh_min, imp.energy_kwh_max), "kWh"))
            else:
                steps.append(_step("Data-centre overhead",
                                   f"x PUE {imp.pue:g}" + ("" if "pue-not-set" not in (imp.warnings or [])
                                                           else " (not set: no overhead added)"),
                                   _rng(imp.energy_kwh_min, imp.energy_kwh_max), "kWh"))
        steps.append(_step("How clean the electricity is",
                           f"{grid:g} g CO2e per kWh in {where} ({imp.grid_source}, {imp.grid_year})", grid, "g/kWh"))
        steps.append(_step("CO2e from electricity", f"energy x {grid:g} / 1000",
                           _rng(imp.gwp_usage_kg_min, imp.gwp_usage_kg_max), "kg"))
        steps.append(_step("Manufacturing of the hardware", imp.embodied_method or "Not included for this request",
                           _rng(imp.gwp_embodied_kg_min, imp.gwp_embodied_kg_max), "kg"))
        steps.append(_step("Total", "electricity + manufacturing", _rng(imp.gwp_kg_min, imp.gwp_kg_max), "kg"))
        out[kind] = {"request_id": imp.request_id, "method": imp.method, "model": req.model, "zone": imp.zone,
                     "zone_name": where,
                     "steps": steps}
    return out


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
