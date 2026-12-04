"""Sustainability v2: CodeCarbon CPU/RAM shares, PUE, local hardware manufacturing, market-based CO2e and
the platform's own footprint. Readings come from stand-ins; CodeCarbon itself is tested in power-sampler/."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from test_sustainability import make_profile, run

from app.sustainability import grid as grid_mod
from app.sustainability import platform, reference
from app.sustainability.impacts import Measurement
from app.sustainability.profile import ProfileError
from app.sustainability.sampler import (
    Interval,
    PowerSampler,
    busy_seconds,
    parse_reading,
    window_shares,
)
from app.sustainability.service import SustainabilityService

T0 = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
EMB_PER_GPU_HOUR = (5700 / 8 + 273) / (3 * 365 * 24)


def iv(rid: str, start: float, end: float, tokens: int) -> Interval:
    return Interval(rid, T0 + timedelta(seconds=start), T0 + timedelta(seconds=end), tokens)


# ---- splitting CodeCarbon windows and machine time ----------------------------------------------------------

def test_window_shares_split_by_time_overlap_times_tokens_and_skip_idle() -> None:
    t = T0.timestamp()
    a, b = iv("a", 0, 2, 100), iv("b", 1, 2, 300)
    shares = window_shares([(t, t + 1, 10.0), (t + 1, t + 2, 10.0), (t + 2, t + 3, 10.0)], [a, b])
    # second 1: only a runs -> 10 J; second 2: both run, 100:300 -> 2.5 and 7.5; second 3: idle, nobody
    assert shares["a"] == pytest.approx(12.5) and shares["b"] == pytest.approx(7.5)
    assert sum(shares.values()) == pytest.approx(20.0)


def test_busy_seconds_split_the_same_way() -> None:
    t = T0.timestamp()
    seconds = busy_seconds(t, t + 2, [iv("a", 0, 2, 100), iv("b", 1, 2, 300)])
    assert seconds["a"] == pytest.approx(1.25) and seconds["b"] == pytest.approx(0.75)


def test_measurement_for_combines_gpu_cpu_and_ram() -> None:
    t = T0.timestamp()
    reading = parse_reading({
        "device": "Test GPU + Test GPU", "gpu_count": 2,
        "samples": [[t + k * 0.5, 200.0] for k in range(5)],                 # 200 W for 2 s
        "cpu_ram": [[t, t + 1, 0.00001, 0.000002], [t + 1, t + 2, 0.00001, 0.000002]],
        "cpu_method": "estimated", "cpu_detail": "Test CPU: estimated by CodeCarbon", "ram_detail": "estimated by CodeCarbon",
    })
    m = SustainabilityService.measurement_for("a", reading, [iv("a", 0, 2, 50)])
    assert m.gpu_kwh == pytest.approx(400 / 3_600_000)                         # 200 W x 2 s
    assert m.cpu_kwh == pytest.approx(0.00002) and m.ram_kwh == pytest.approx(0.000004)
    assert m.gpu_hours == pytest.approx(2 * 2 / 3600) and m.server_hours == pytest.approx(2 / 3600)
    assert m.cpu_method == "estimated" and m.it_kwh == pytest.approx(400 / 3_600_000 + 0.000024)


# ---- per-request figures ---------------------------------------------------------------------------------

def test_measured_gpu_with_codecarbon_estimates_keeps_component_labels_and_applies_pue() -> None:
    p = make_profile(installation={"country": "NLD", "pue": 1.4})
    m = Measurement(gpu_kwh=0.002, cpu_kwh=0.0005, ram_kwh=0.0001, gpu_detail="NVML, test GPU", cpu_method="estimated",
                    cpu_detail="Test CPU: estimated by CodeCarbon 3.3.2", ram_detail="estimated by CodeCarbon",
                    gpu_hours=0.01)
    r = run("qwen2.5-coder:1.5b", profile=p, measurement=m)
    assert r.method == "measured"                                               # the GPU, the main part, was read
    assert (r.gpu_energy_method, r.cpu_energy_method, r.ram_energy_method) == ("measured", "estimated", "estimated")
    assert "CPU estimated" in r.method_detail and "RAM estimated" in r.method_detail
    assert r.pue == 1.4 and r.energy_kwh_max == pytest.approx(0.0026 * 1.4) and "pue-not-set" not in r.warnings
    grid = reference.grid_factors()["NLD"].gco2e_per_kwh / 1000
    assert r.gwp_kg_max == pytest.approx(0.0026 * 1.4 * grid + 0.01 * EMB_PER_GPU_HOUR)


@pytest.mark.parametrize(("cpu_method", "method"), [("measured", "measured"), ("estimated", "estimated")])
def test_cpu_only_server_read_by_codecarbon(cpu_method: str, method: str) -> None:
    p = make_profile(installation={"country": "NLD", "pue": 1.2,
                                   "embodied": {"cpu_server_kgco2e": 1000, "cpu_source": "vendor PCF"}})
    m = Measurement(cpu_kwh=0.001, ram_kwh=0.0002, cpu_method=cpu_method, cpu_detail="Test CPU", ram_detail="RAM",
                    server_hours=0.5)
    r = run("anything", tool="batch", profile=p, measurement=m)
    assert r.method == method and r.cpu_energy_method == cpu_method and r.gpu_energy_method is None
    assert r.energy_kwh_max == pytest.approx(0.0012 * 1.2)
    assert r.gwp_embodied_kg_max == pytest.approx(0.5 * 1000 / (3 * 365 * 24)) and "server-seconds" in r.embodied_method


def test_cpu_only_estimate_gets_pue_and_says_when_manufacturing_is_missing() -> None:
    p = make_profile(installation={"country": "NLD", "cpu_server_watts": 360, "pue": 1.5})
    r = run("anything", tool="batch", profile=p, latency_s=10.0)
    assert r.energy_kwh_max == pytest.approx(360 * 10 / 3_600_000 * 1.5) and r.cpu_energy_method == "estimated"
    assert "embodied-not-included" in r.warnings and r.gwp_embodied_kg_max is None


def test_cloud_estimates_keep_ecologits_pue_and_manufacturing() -> None:
    p = make_profile(installation={"country": "NLD", "pue": 1.5})
    with_pue, without = run("gpt-4.1", profile=p), run("gpt-4.1")
    assert with_pue.energy_kwh_max == without.energy_kwh_max and with_pue.pue is None
    assert with_pue.gwp_embodied_kg_max > 0 and with_pue.embodied_method.startswith("Estimated by EcoLogits")


def test_market_based_factor_only_when_provided() -> None:
    plain = run("anthropic.claude-sonnet-4-6", "anthropic.messages")
    assert plain.gwp_market_kg_max is None and plain.market_gco2e_per_kwh is None
    p = make_profile(grid={"hourly": "off", "company_factors": {}, "market_factors": [
        {"provider": "aws_bedrock", "region": "eu-central-1", "gco2e_per_kwh": 20, "source": "AWS PPA 2025", "year": 2025}]})
    r = run("anthropic.claude-sonnet-4-6", "anthropic.messages", profile=p)
    assert r.market_gco2e_per_kwh == 20 and r.market_source == "AWS PPA 2025"
    assert r.gwp_market_kg_max == pytest.approx(r.energy_kwh_max * 0.020 + r.gwp_embodied_kg_max)
    assert r.gwp_kg_max == plain.gwp_kg_max                                     # location-based unchanged
    other = run("gpt-4.1", profile=p)
    assert other.gwp_market_kg_max is None                                      # a different provider


# ---- profile ------------------------------------------------------------------------------------------

def test_pue_is_validated_and_a_missing_pue_is_a_visible_warning() -> None:
    assert any(m.startswith("PUE not set") for m in make_profile().problems)
    assert not any(m.startswith("PUE not set") for m in make_profile(installation={"pue": 1.3}).problems)
    with pytest.raises(ProfileError, match="pue"):
        make_profile(installation={"pue": 0.9})


def test_embodied_defaults_are_ecologits_and_overrides_need_a_source() -> None:
    emb = make_profile().embodied
    assert emb.kg_per_gpu_hour == pytest.approx(EMB_PER_GPU_HOUR) and emb.source.startswith("EcoLogits")
    with pytest.raises(ProfileError, match="source"):
        make_profile(installation={"embodied": {"gpu_kgco2e": 300}})
    custom = make_profile(installation={"embodied": {"gpu_kgco2e": 300, "source": "vendor"}}).embodied
    assert custom.gpu_kgco2e == 300 and custom.source == "vendor"


def test_market_factors_need_a_source() -> None:
    with pytest.raises(ProfileError, match="source"):
        make_profile(grid={"hourly": "off", "market_factors": [{"provider": "local", "gco2e_per_kwh": 0}]})


# ---- the platform's own footprint ----------------------------------------------------------------------

def test_platform_totals_and_row() -> None:
    t = T0.timestamp()
    reading = parse_reading({"samples": [], "cpu_ram": [[t, t + 1, 0.001, 0.0002], [t + 1, t + 2, 0.001, 0.0002],
                                                        [t + 400, t + 401, 9.0, 9.0]],
                             "cpu_method": "estimated", "cpu_detail": "CPU est", "ram_detail": "RAM est"})
    totals = platform.totals(reading, t, t + 300)
    assert totals.cpu_kwh == pytest.approx(0.002) and totals.ram_kwh == pytest.approx(0.0004) and totals.gpu_kwh == 0
    p = make_profile(installation={"country": "NLD", "pue": 1.25})
    row = platform.to_row(totals, T0, T0 + timedelta(seconds=300), p, "NLD", grid_mod.yearly("NLD"), None)
    assert row.energy_kwh == pytest.approx(0.0024 * 1.25) and row.cpu_method == "estimated"
    assert row.co2e_kg == pytest.approx(row.energy_kwh * row.grid_gco2e_per_kwh / 1000) and row.co2e_market_kg is None
    assert platform.totals(parse_reading({"samples": [], "cpu_ram": []}), t, t + 300) is None


async def test_platform_footprint_is_stored_apart_from_requests(client, monkeypatch):
    from app.db import SessionLocal
    from app.models import PlatformFootprint, RequestImpact
    from app.sustainability import profile as profile_mod
    from app.sustainability.service import sustainability

    p = make_profile(installation={"country": "NLD", "pue": 1.2, "platform_meter_url": "http://meter"})
    monkeypatch.setattr(profile_mod, "active", lambda: p)
    now = datetime.now(UTC)

    def handler(request: httpx.Request) -> httpx.Response:
        start, end = float(request.url.params["start"]), float(request.url.params["end"])
        windows = [[s, s + 1, 0.00002, 0.000005] for s in range(int(start) + 1, int(end) - 1)]
        return httpx.Response(200, json={"samples": [], "gpu_count": 0, "cpu_ram": windows, "cpu_method": "estimated",
                                         "cpu_detail": "Host CPU: estimated by CodeCarbon", "ram_detail": "RAM"})

    monkeypatch.setattr(sustainability, "platform_meter",
                        PowerSampler("http://meter", httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    async with SessionLocal() as session:
        before = len((await session.execute(select(RequestImpact))).scalars().all())
    row = await sustainability.record_platform(now)
    assert row is not None and row.energy_kwh > 0 and row.zone == "NLD" and row.pue == 1.2
    async with SessionLocal() as session:
        stored = (await session.execute(select(PlatformFootprint))).scalars().all()
        after = len((await session.execute(select(RequestImpact))).scalars().all())
    assert stored and after == before                                           # never mixed into requests


# ---- API ------------------------------------------------------------------------------------------------

def _f(value: str) -> float:
    return float(value) if value not in ("", None) else 0.0


async def test_export_rows_recalculate_from_their_own_columns(admin):
    import csv as csv_mod
    import io

    from conftest import settle

    await settle()
    text = (await admin.get("/api/sustainability/export", params={"format": "csv", "range": "90d"})).text
    rows = [r for r in csv_mod.DictReader(io.StringIO(text)) if r["method"] != "not_estimable"]
    assert rows
    for r in rows:
        for end in ("min", "max"):
            usage = _f(r[f"energy_kwh_{end}"]) * _f(r["grid_gco2e_per_kwh"]) / 1000
            assert _f(r[f"co2e_usage_kg_{end}"]) == pytest.approx(usage, rel=1e-9, abs=1e-15)
            assert _f(r[f"co2e_kg_{end}"]) == pytest.approx(usage + _f(r[f"co2e_embodied_kg_{end}"]), rel=1e-9, abs=1e-15)
        if r["pue"]:
            parts = sum(_f(r[f"energy_{n}_kwh"]) for n in ("gpu", "cpu", "ram"))
            assert _f(r["energy_kwh_max"]) == pytest.approx(parts * _f(r["pue"]))
    for column in ("energy_gpu_kwh", "cpu_energy_method", "pue", "embodied_method", "market_gco2e_per_kwh",
                   "co2e_market_kg_max"):
        assert column in rows[0]


async def test_summary_has_cited_everyday_comparisons_a_model_comparison_and_the_platform_line(admin):
    data = (await admin.get("/api/sustainability/summary", params={"range": "90d"})).json()
    every = data["everyday"]
    t = data["totals"]
    assert every["car_km"]["max"] == pytest.approx(t["co2e_kg"]["max"] * 1000 / every["car_km"]["gco2e_per_km"])
    assert every["person_days"]["max"] == pytest.approx(t["energy_kwh"]["max"] / every["person_days"]["kwh_per_day"])
    assert every["car_km"]["source_url"].startswith("https://ourworldindata.org/")
    assert every["person_days"]["source"].startswith("Ember")
    assert data["comparison"] and all(("comparable" in m) and m["co2e_per_1k_requests"] for m in data["comparison"])
    assert all(m["not_comparable_because"] for m in data["comparison"] if not m["comparable"])
    assert "configured" in data["platform"]
    assert data["status"]["pue_suggested"] == "1.1 to 1.6"


async def test_examples_are_real_stored_requests_that_add_up(admin, client):
    from conftest import settle, user_headers

    resp = await client.post("/v1/chat/completions", headers=user_headers(),
                             json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Summarise IFRS 9."}]})
    assert resp.status_code == 200
    await settle()
    resp = await admin.get("/api/sustainability/examples")
    data = resp.json()
    cloud = data["cloud"]
    assert cloud is not None, data
    assert cloud is not None and cloud["request_id"] and cloud["method"] == "estimated"
    steps = {s["label"]: s for s in cloud["steps"]}
    total, usage, emb = steps["Total"]["value"], steps["CO2e from electricity"]["value"], \
        steps["Manufacturing of the hardware"]["value"]
    assert total["max"] == pytest.approx(usage["max"] + (emb["max"] or 0))
    grid = steps["How clean the electricity is"]["value"]
    assert usage["max"] == pytest.approx(steps["Energy used"]["value"]["max"] * grid / 1000)


async def test_sources_lists_every_source(admin):
    data = (await admin.get("/api/sustainability/sources")).json()
    assert data["ecologits_version"] and data["grid"]["years"] and data["equivalents"]["car"]["gco2e_per_km"] > 0
    assert "power_sampler" in data and "platform_meter" in data


async def test_local_example_shows_components_pue_and_manufacturing(admin, client, monkeypatch):
    from conftest import settle, user_headers

    from app.sustainability import profile as profile_mod
    from app.sustainability.sampler import MeasuredQueue
    from app.sustainability.service import sustainability

    local = make_profile(installation={"country": "NLD", "pue": 1.3, "power_sampler_url": "http://sampler"})
    monkeypatch.setattr(profile_mod, "active", lambda: local)

    def handler(request: httpx.Request) -> httpx.Response:
        start, end = float(request.url.params["start"]), float(request.url.params["end"])
        points = [[start + k * 0.1, 150.0] for k in range(int((end - start) * 10) + 1)]
        windows = [[start + k, start + k + 1, 0.00001, 0.000002] for k in range(int(end - start))]
        return httpx.Response(200, json={"device": "Test GPU", "gpu_count": 1, "samples": points, "cpu_ram": windows,
                                         "cpu_method": "estimated", "cpu_detail": "Test CPU: estimated by CodeCarbon",
                                         "ram_detail": "estimated by CodeCarbon"})

    monkeypatch.setattr(sustainability, "sampler", PowerSampler("http://sampler",
                                                                httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    monkeypatch.setattr(sustainability, "queue", MeasuredQueue(delay=timedelta(seconds=0)))
    resp = await client.post("/v1/chat/completions", headers=user_headers(),
                             json={"model": "qwen2.5-coder:1.5b", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    await settle()
    assert await sustainability.measure_due(datetime.now(UTC) + timedelta(seconds=1)) == 1
    local_example = (await admin.get("/api/sustainability/examples")).json()["local"]
    labels = [s["label"] for s in local_example["steps"]]
    assert local_example["method"] == "measured"
    assert {"GPU energy", "CPU energy", "RAM energy", "Data-centre overhead", "Manufacturing of the hardware"} <= set(labels)
    steps = {s["label"]: s for s in local_example["steps"]}
    assert steps["Data-centre overhead"]["value"]["max"] == pytest.approx(steps["Energy of the hardware"]["value"] * 1.3)
    assert "CodeCarbon" in steps["CPU energy"]["text"] or steps["CPU energy"]["text"] == "CPU: estimated"
