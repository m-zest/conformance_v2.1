"""Sustainability: profiles, placement, every calculation path, storage, API and telemetry."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.sustainability import profile as profile_mod
from app.sustainability import reference
from app.sustainability.profile import ProfileError, normalise_model, validate

ROOT = Path(__file__).resolve().parents[2]


def make_profile(**overrides) -> profile_mod.Profile:
    raw = {
        "version": 1,
        "installation": {"country": None},
        "grid": {"hourly": "off", "company_factors": {}},
        "deployments": [
            {"name": "Bedrock", "match": {"models": ["bedrock/*", "eu.*", "anthropic.*", "qwen.*"]},
             "provider": "aws_bedrock", "region": "eu-central-1"},
            {"name": "Azure regional", "match": {"models": ["gpt-4.1*"]}, "provider": "azure",
             "region": "swedencentral", "deployment_type": "regional"},
            {"name": "Azure EU", "match": {"models": ["gpt-5*"]}, "provider": "azure", "region": "swedencentral",
             "deployment_type": "data_zone_eu"},
            {"name": "Azure global", "match": {"tools": ["global-app"]}, "provider": "azure",
             "deployment_type": "global"},
            {"name": "Local GPU", "match": {"models": ["*:*b"]}, "provider": "local", "hardware": "gpu"},
            {"name": "Local CPU", "match": {"tools": ["batch"]}, "provider": "local", "hardware": "cpu"},
            {"name": "Measured", "match": {"models": ["internal-*"]}, "provider": "local",
             "company_energy": {"wh_per_1k_output_tokens": 2.0, "source": "own benchmark"}},
            {"name": "Anthropic API", "match": {"protocol": "anthropic"}, "provider": "anthropic"},
            {"name": "OpenAI API", "match": {"protocol": "openai"}, "provider": "openai"},
        ],
    }
    for key, value in overrides.items():
        section, _, field = key.partition("__")
        if field:
            raw[section][field] = value
        else:
            raw[section] = value
    return validate(raw, "test")


def test_bundled_factors_have_source_and_year_for_every_country() -> None:
    factors = reference.grid_factors()
    europe = ["AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN", "FRA", "DEU", "GRC", "HUN", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT", "NLD", "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE", "ISL", "NOR", "GBR", "CHE"]
    for zone in [*europe, "EU27", "WORLD"]:
        f = factors[zone]
        assert f.gco2e_per_kwh > 0 and f.year >= 2024 and f.source and f.source_url.startswith("https://")
    assert "LIE" not in factors   # not in the source: falls back to the EU-27 average, labelled


def test_open_models_need_a_source_link() -> None:
    assert all(m.source.startswith("https://") for m in reference.open_models())
    with pytest.raises(ValueError):
        reference.open_model_entry({"id": "x", "match": ["x"], "total": 7, "active": 7})
    with pytest.raises(ValueError):
        reference.open_model_entry({"id": "x", "match": ["x"], "total": 7, "active": 9, "source": "https://a"})


@pytest.mark.parametrize("name,expected", [
    ("eu.anthropic.claude-haiku-4-5-20251001-v1:0", ("claude-haiku-4-5-20251001", "eu")),
    ("bedrock/qwen.qwen3-coder-30b-a3b-v1:0", ("qwen3-coder-30b-a3b", None)),
    ("openai.gpt-oss-120b-1:0", ("gpt-oss-120b-1", None)),
    ("ollama_chat/qwen2.5-coder:1.5b", ("qwen2.5-coder:1.5b", None)),
    ("gpt-4o", ("gpt-4o", None)),
])
def test_normalise_model(name, expected) -> None:
    assert normalise_model(name) == expected


@pytest.mark.parametrize("model,protocol,tool,zone,basis", [
    ("anthropic.claude-sonnet-4-6", "anthropic.messages", "", "DEU", "region"),
    ("eu.anthropic.claude-sonnet-4-6", "openai.chat", "", "EU27", "inference_profile"),
    ("gpt-4.1-mini", "openai.chat", "", "SWE", "region"),
    ("gpt-5-mini", "openai.chat", "", "EU27", "deployment_type"),
    ("gpt-4o", "openai.chat", "global-app", "WORLD", "deployment_type"),
    ("claude-sonnet-4-6", "anthropic.messages", "", "USA", "provider_default"),
    ("gpt-4o", "openai.chat", "", "USA", "provider_default"),
])
def test_placement(model, protocol, tool, zone, basis) -> None:
    placed = make_profile().place(model, protocol, tool)
    assert (placed.zone, placed.zone_basis) == (zone, basis)
    assert placed.zone_note


def test_local_model_uses_the_installation_country_or_warns() -> None:
    unset = make_profile().place("qwen2.5-coder:1.5b", "openai.chat")
    assert unset.zone == "EU27" and unset.zone_basis == "installation_not_set"
    assert "country-not-configured" in unset.warnings
    assert any("country is not configured" in p for p in make_profile().problems)
    placed = make_profile(installation={"country": "nld"}).place("qwen2.5-coder:1.5b", "openai.chat")
    assert (placed.zone, placed.zone_basis, placed.hardware) == ("NLD", "installation", "gpu")
    assert make_profile().place("whatever", "", "batch").hardware == "cpu"


def test_no_matching_deployment_is_unknown() -> None:
    placed = make_profile(deployments=[]).place("gpt-4o", "openai.chat")
    assert placed.zone is None and placed.zone_basis == "unknown"


@pytest.mark.parametrize("change,message", [
    ({"installation": {"country": "Germany"}}, "alpha-3"),
    ({"deployments": [{"provider": "nowhere"}]}, "unknown provider"),
    ({"deployments": [{"provider": "azure", "deployment_type": "anywhere"}]}, "deployment_type"),
    ({"deployments": [{"provider": "local", "hardware": "tpu"}]}, "hardware"),
    ({"grid": {"company_factors": {"DEU": {"gco2e_per_kwh": 300}}}}, "source"),
    ({"version": 2}, "version"),
])
def test_invalid_profiles_are_refused(change, message) -> None:
    with pytest.raises(ProfileError, match=message):
        make_profile(**change)


def test_unknown_region_is_reported() -> None:
    p = make_profile(deployments=[{"name": "x", "provider": "aws_bedrock", "region": "mars-1"}])
    assert any("mars-1" in problem for problem in p.problems)
    assert p.place("anything").zone is None


@pytest.mark.parametrize("name", ["default.yaml", "example-azure-onprem.yaml"])
def test_shipped_profiles_load(name) -> None:
    p = profile_mod.load(ROOT / "profiles" / name)
    assert p.deployments
    raw = yaml.safe_load((ROOT / "profiles" / name).read_text())
    assert raw["version"] == 1


# ---- calculation paths ------------------------------------------------------------------------------------

from datetime import UTC, datetime, timedelta

import httpx

from app.sustainability import grid as grid_mod
from app.sustainability import impacts
from app.sustainability.impacts import Measurement, RequestFacts
from app.sustainability.sampler import Interval, MeasuredQueue, PowerSampler, energy_shares


def facts(model: str, protocol: str = "openai.chat", tool: str = "assistant", **kw) -> RequestFacts:
    base = {"request_id": "r1", "model": model, "protocol": protocol, "tool": tool, "source": "gateway",
            "action": "allowed", "output_tokens": 500, "input_tokens": 1000, "latency_s": 8.0}
    base.update(kw)
    return RequestFacts(**base)


def run(model: str, protocol: str = "openai.chat", tool: str = "assistant", profile=None, measurement=None, **kw):
    p = profile or make_profile()
    placed = p.place(model, protocol, tool)
    g = grid_mod.yearly(placed.zone) if placed.zone else None
    return impacts.compute(facts(model, protocol, tool, **kw), placed, p, g, measurement)


def test_estimated_with_ecologits_is_a_range_and_zone_changes_co2_not_energy() -> None:
    de = run("anthropic.claude-sonnet-4-6", "anthropic.messages")
    eu = run("eu.anthropic.claude-sonnet-4-6", "anthropic.messages")
    assert de.method == "estimated" and de.method_detail.startswith("EcoLogits ")
    assert de.model_key == "anthropic/claude-sonnet-4-6" and "model-arch-not-released" in de.warnings
    assert 0 < de.energy_kwh_min < de.energy_kwh_max < 0.01
    assert de.gwp_kg_min <= de.gwp_kg_max and de.gwp_kg_min > 0
    assert (de.energy_kwh_min, de.energy_kwh_max) == (eu.energy_kwh_min, eu.energy_kwh_max)
    assert de.grid_gco2e_per_kwh == reference.grid_factors()["DEU"].gco2e_per_kwh and de.grid_year == 2025
    assert eu.grid_gco2e_per_kwh == reference.grid_factors()["EU27"].gco2e_per_kwh
    expected_usage = de.energy_kwh_max * de.grid_gco2e_per_kwh / 1000
    assert de.gwp_usage_kg_max == pytest.approx(expected_usage)
    assert de.gwp_kg_max == pytest.approx(de.gwp_usage_kg_max + de.gwp_embodied_kg_max)
    assert de.water_l_max > 0 and de.ecologits_version


def test_estimated_from_published_size_links_the_model_card() -> None:
    r = run("bedrock/qwen.qwen3-coder-30b-a3b-v1:0")
    assert r.method == "estimated" and "model card" in r.method_detail
    assert r.size_source == "https://huggingface.co/Qwen/Qwen3-Coder-30B-A3B-Instruct"
    big = run("bedrock/qwen.qwen3-235b-a22b-2507-v1:0")
    assert big.energy_kwh_max > r.energy_kwh_max   # 22B active parameters against 3.3B


def test_company_provided_energy() -> None:
    r = run("internal-summariser", output_tokens=2000)
    assert r.method == "company_provided" and "own benchmark" in r.method_detail
    assert r.energy_kwh_min == r.energy_kwh_max == pytest.approx(2.0 * 2000 / 1000 / 1000)
    assert "embodied-not-included" in r.warnings


def test_company_provided_grid_factor() -> None:
    p = make_profile(grid={"hourly": "off", "company_factors": {"DEU": {"gco2e_per_kwh": 120, "source": "supplier",
                                                                          "year": 2025}}})
    placed = p.place("anthropic.claude-sonnet-4-6")
    import asyncio
    g = asyncio.run(grid_mod.factor(placed.zone, datetime.now(UTC), p, None))
    assert (g.basis, g.gco2e_per_kwh, g.source) == ("company_provided", 120, "supplier")


def test_measured_local_gpu() -> None:
    p = make_profile(installation={"country": "NLD"})
    r = run("qwen2.5-coder:1.5b", profile=p,
            measurement=Measurement(gpu_kwh=0.002, gpu_detail="NVML, test GPU", gpu_hours=0.01))
    assert r.method == "measured" and r.energy_kwh_min == r.energy_kwh_max == 0.002
    assert r.gpu_energy_method == "measured" and r.cpu_energy_method is None and "cpu-ram-not-included" in r.warnings
    assert r.pue == 1.0 and "pue-not-set" in r.warnings
    usage = 0.002 * reference.grid_factors()["NLD"].gco2e_per_kwh / 1000
    embodied = 0.01 * (5700 / 8 + 273) / (3 * 365 * 24)    # EcoLogits' hardware model per GPU-hour
    assert r.gwp_embodied_kg_max == pytest.approx(embodied) and "GPU-seconds" in r.embodied_method
    assert r.gwp_kg_max == pytest.approx(usage + embodied)


def test_local_gpu_without_a_reading_is_estimated_and_labelled() -> None:
    r = run("qwen2.5-coder:1.5b")
    assert r.method == "estimated" and "local-estimated-without-power-reading" in r.warnings
    assert "country-not-configured" in r.warnings and r.zone == "EU27"


def test_cpu_only_local_inference() -> None:
    p = make_profile(installation={"country": "NLD", "cpu_server_watts": 360})
    r = run("anything", tool="batch", profile=p, latency_s=10.0)
    assert r.method == "estimated" and "360 W" in r.method_detail
    assert r.energy_kwh_max == pytest.approx(360 * 10 / 3_600_000)
    missing = run("anything", tool="batch")
    assert missing.method == "not_estimable" and "cpu_server_watts" in missing.reason


@pytest.mark.parametrize("kw,reason", [
    ({"model": "mystery-model-9"}, "not in EcoLogits"),
    ({"model": "gpt-4o", "source": "m365"}, "Observed tool"),
    ({"model": "gpt-4o", "output_tokens": 0}, "No output tokens"),
])
def test_not_estimable(kw, reason) -> None:
    model = kw.pop("model")
    r = run(model, **kw)
    assert r.method == "not_estimable" and reason in r.reason
    assert r.energy_kwh_min is None and r.gwp_kg_min is None


def test_blocked_request_has_no_impact_row() -> None:
    assert run("gpt-4o", action="blocked") is None


def test_unplaced_request_is_not_estimable() -> None:
    r = run("gpt-4o", profile=make_profile(deployments=[]))
    assert r.method == "not_estimable" and "No deployment" in r.reason


@pytest.mark.parametrize("model,tool,zone", [("gpt-4.1-mini", "", "SWE"), ("gpt-5-mini", "", "EU27"),
                                             ("gpt-4o", "global-app", "WORLD")])
def test_azure_deployment_types_use_their_factor(model, tool, zone) -> None:
    r = run(model, tool=tool)
    assert r.zone == zone and r.grid_gco2e_per_kwh == reference.grid_factors()[zone].gco2e_per_kwh


def test_missing_yearly_factor_falls_back_to_eu_average_labelled() -> None:
    g = grid_mod.yearly("LIE")
    assert g.gco2e_per_kwh == reference.grid_factors()["EU27"].gco2e_per_kwh and "No yearly factor" in g.note


async def test_hourly_grid_and_fallback() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.params["zone"] == "DE":
            return httpx.Response(200, json={"zone": "DE", "carbonIntensity": 287})
        return httpx.Response(500)

    hourly = grid_mod.HourlyGrid("test-key", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    p = make_profile(grid={"hourly": "auto", "company_factors": {}})
    when = datetime.now(UTC) - timedelta(days=1)
    g = await grid_mod.factor("DEU", when, p, hourly)
    assert (g.basis, g.gco2e_per_kwh) == ("hourly", 287) and g.time
    await grid_mod.factor("DEU", when, p, hourly)
    assert len(calls) == 1                                   # cached per zone and hour
    assert calls[0].headers["auth-token"] == "test-key"
    fallback = await grid_mod.factor("SWE", when, p, hourly)
    assert fallback.basis == "yearly" and "hourly value unavailable" in fallback.note
    eu = await grid_mod.factor("EU27", when, p, hourly)
    assert eu.basis == "yearly"                               # averages are never looked up hourly


def test_energy_shares_split_overlaps_by_tokens() -> None:
    t = datetime(2026, 1, 1, tzinfo=UTC)
    samples = [(t.timestamp() + k * 0.1, 200.0) for k in range(101)]
    a = Interval("a", t, t + timedelta(seconds=10), 100)
    b = Interval("b", t + timedelta(seconds=5), t + timedelta(seconds=10), 300)
    assert energy_shares(samples, [a]) == {"a": pytest.approx(2000)}
    shares = energy_shares(samples, [a, b])
    assert shares["a"] == pytest.approx(1250) and shares["b"] == pytest.approx(750)
    idle = Interval("c", t + timedelta(seconds=20), t + timedelta(seconds=21), 10)
    assert energy_shares(samples, [idle])["c"] == 0


def test_measured_queue_waits_for_overlaps() -> None:
    q = MeasuredQueue(delay=timedelta(seconds=60))
    t = datetime(2026, 1, 1, tzinfo=UTC)
    first = Interval("a", t, t + timedelta(seconds=5), 10)
    q.add(first)
    assert q.due(t + timedelta(seconds=30)) == []
    q.add(Interval("b", t + timedelta(seconds=2), t + timedelta(seconds=40), 10))
    assert q.due(t + timedelta(seconds=70)) == [first]
    assert {i.request_id for i in q.overlapping(first)} == {"a", "b"}


async def test_power_sampler_client() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/samples"
        return httpx.Response(200, json={"device": "Test GPU", "samples": [[2.0, 100], [1.0, 90]]})

    sampler = PowerSampler("http://sampler/", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    reading = await sampler.reading(datetime.now(UTC), datetime.now(UTC))
    assert reading.gpu == [(1.0, 90.0), (2.0, 100.0)] and reading.device == "Test GPU" and reading.gpu_count == 1
    assert not reading.has_cpu_ram


# ---- storage, telemetry, recompute, measurement ---------------------------------------------------------

from conftest import settle, user_headers
from sqlalchemy import select


async def _impact(request_id: str):
    from app.db import SessionLocal
    from app.models import RequestImpact

    async with SessionLocal() as session:
        return (await session.execute(select(RequestImpact).where(RequestImpact.request_id == request_id))
                ).scalar_one_or_none()


async def _last_request_id(model: str) -> str:
    from app.db import SessionLocal
    from app.models import RequestLog

    async with SessionLocal() as session:
        return (await session.execute(select(RequestLog.id).where(RequestLog.model == model)
                                      .order_by(RequestLog.ts.desc()).limit(1))).scalar_one()


async def test_gateway_request_gets_an_impact_row_and_span_attributes(client, monkeypatch):
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    from app.telemetry import telemetry

    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "enabled", True)
    monkeypatch.setattr(telemetry, "_propagator", TraceContextTextMapPropagator())
    monkeypatch.setattr(telemetry, "_providers", {})
    monkeypatch.setattr(telemetry, "_exporter", lambda: exporter)
    resp = await client.post("/v1/chat/completions", headers=user_headers("eco.user@meridian.example", "Eco User"),
                             json={"model": "gpt-4o", "messages": [{"role": "user", "content": "Summarise IFRS 9."}]})
    assert resp.status_code == 200
    await settle()
    for provider in telemetry._providers.values():
        provider.force_flush()
    row = await _impact(await _last_request_id("gpt-4o"))
    assert row is not None and row.method == "estimated" and row.zone == "USA"
    assert row.zone_basis == "provider_default" and row.grid_year == 2025 and row.ecologits_version
    assert 0 < row.gwp_kg_min <= row.gwp_kg_max
    [span] = [s for s in exporter.get_finished_spans() if s.attributes.get("gen_ai.request.model") == "gpt-4o"]
    attrs = span.attributes
    assert attrs["conformance.impact_method"] == "estimated" and attrs["conformance.co2e_basis"] == "location-based"
    assert attrs["conformance.co2e_kg_min"] == pytest.approx(row.gwp_kg_min)
    assert attrs["conformance.energy_kwh_max"] == pytest.approx(row.energy_kwh_max)
    assert attrs["conformance.grid_source"].startswith("Ember")
    for provider in telemetry._providers.values():
        provider.shutdown()


async def test_unknown_model_is_stored_as_not_estimable(client):
    resp = await client.post("/v1/chat/completions", headers=user_headers(),
                             json={"model": "simulator-small", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    await settle()
    row = await _impact(await _last_request_id("simulator-small"))
    assert row.method == "not_estimable" and "not in EcoLogits" in row.reason and row.gwp_kg_min is None


async def test_recompute_is_audited(client):
    from app.db import SessionLocal
    from app.models import AuditLog
    from app.sustainability.service import sustainability

    details = await sustainability.recompute(actor="test-runner")
    assert details["requests"] > 0 and details["ecologits"]
    async with SessionLocal() as session:
        entry = (await session.execute(select(AuditLog).where(AuditLog.action == "sustainability.recompute")
                                       .order_by(AuditLog.ts.desc()))).scalars().first()
    assert entry.actor == "test-runner" and entry.details["requests"] == details["requests"]
    again = await sustainability.recompute(actor="test-runner")
    assert again["by_method"] == details["by_method"]   # idempotent


async def test_measured_replaces_the_estimate(client, monkeypatch):
    from app.sustainability import profile as profile_mod
    from app.sustainability.service import sustainability

    local = make_profile(installation={"country": "NLD", "power_sampler_url": "http://sampler"})
    monkeypatch.setattr(profile_mod, "active", lambda: local)

    def handler(request: httpx.Request) -> httpx.Response:
        start, end = float(request.url.params["start"]), float(request.url.params["end"])
        points = [[start + k * 0.1, 150.0] for k in range(int((end - start) * 10) + 1)]
        return httpx.Response(200, json={"device": "Test GPU", "samples": points})

    monkeypatch.setattr(sustainability, "sampler", PowerSampler("http://sampler",
                                                                httpx.AsyncClient(transport=httpx.MockTransport(handler))))
    monkeypatch.setattr(sustainability, "queue", MeasuredQueue(delay=timedelta(seconds=0)))
    resp = await client.post("/v1/chat/completions", headers=user_headers(),
                             json={"model": "qwen2.5-coder:1.5b", "messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 200
    await settle()
    rid = await _last_request_id("qwen2.5-coder:1.5b")
    first = await _impact(rid)
    assert first.method == "estimated" and "measurement-pending" in first.warnings
    assert await sustainability.measure_due(datetime.now(UTC) + timedelta(seconds=1)) == 1
    row = await _impact(rid)
    assert row.method == "measured" and "Test GPU" in row.method_detail and row.energy_kwh_min > 0
    assert row.zone == "NLD" and row.gwp_embodied_kg_min > 0
    assert row.gwp_kg_min == pytest.approx(row.energy_kwh_min * row.grid_gco2e_per_kwh / 1000 + row.gwp_embodied_kg_min)


# ---- API ---------------------------------------------------------------------------------------------------

async def _all_impacts():
    from app.db import SessionLocal
    from app.models import RequestImpact

    async with SessionLocal() as session:
        return (await session.execute(select(RequestImpact))).scalars().all()


async def test_summary_totals_equal_the_stored_rows(admin):
    await settle()
    data = (await admin.get("/api/sustainability/summary", params={"range": "90d"})).json()
    rows = await _all_impacts()
    estimable = [r for r in rows if r.method != "not_estimable"]
    assert data["totals"]["requests"] == len(rows)
    assert data["totals"]["co2e_kg"]["max"] == pytest.approx(sum(r.gwp_kg_max for r in estimable))
    assert data["totals"]["energy_kwh"]["min"] == pytest.approx(sum(r.energy_kwh_min for r in estimable))
    assert sum(data["totals"]["methods"].values()) == len(rows)
    assert data["coverage"]["requests_with_figures"] == len(estimable)
    assert data["status"]["basis"].startswith("Location-based") and "not included" in data["status"]["basis"]
    assert sum(g["requests"] for g in data["gaps"] if not g["observed"]) == data["totals"]["methods"]["not_estimable"]
    assert sum(p["co2e_kg_max"] for p in data["series"]) == pytest.approx(data["totals"]["co2e_kg"]["max"])
    assert all(f["source"] and f["year"] for z in data["zones"] for f in z["factors"] if f["basis"] == "yearly")


@pytest.mark.parametrize("by", ["tool", "team", "model", "use_case"])
async def test_breakdowns_add_up(admin, by):
    total = (await admin.get("/api/sustainability/summary", params={"range": "90d"})).json()["totals"]
    data = (await admin.get("/api/sustainability/breakdown", params={"by": by, "range": "90d"})).json()
    assert sum(i["requests"] for i in data["items"]) == total["requests"]
    assert sum(i["co2e_kg"]["max"] for i in data["items"]) == pytest.approx(total["co2e_kg"]["max"])
    assert all(i["label"] for i in data["items"])


async def test_export_is_traceable(admin):
    csv_resp = await admin.get("/api/sustainability/export", params={"format": "csv", "range": "90d"})
    assert csv_resp.status_code == 200 and "attachment" in csv_resp.headers["content-disposition"]
    import csv as csv_mod
    import io

    rows = list(csv_mod.DictReader(io.StringIO(csv_resp.text)))
    estimated = [r for r in rows if r["method"] == "estimated"]
    assert estimated and all(r["ecologits_version"] and r["grid_source"] and r["grid_year"] and r["zone"]
                             and r["co2e_basis"] == "location-based" for r in estimated)
    sized = [r for r in rows if r["size_source"]]
    assert all(r["size_source"].startswith("https://") for r in sized)
    assert all(r["reason"] for r in rows if r["method"] == "not_estimable")
    data = (await admin.get("/api/sustainability/export", params={"format": "json", "range": "90d"})).json()
    assert len(data["requests"]) == len(rows) and data["basis"].startswith("Location-based")


async def test_method_page_lists_sources(admin):
    data = (await admin.get("/api/sustainability/method")).json()
    assert data["grid_factors"]["source_url"].startswith("https://") and len(data["grid_factors"]["items"]) >= 33
    assert all(m["source"].startswith("https://") for m in data["open_models"])
    assert data["provider_defaults"]["openai"]["location"] == "USA" and data["deployments"]


async def test_status_warns_when_country_is_not_set(admin):
    data = (await admin.get("/api/sustainability/status")).json()
    assert data["country_configured"] is False and data["country_needed"] is True   # default profile has local models
    assert any("country is not configured" in p for p in data["problems"])


async def test_recompute_endpoint_is_admin_only_and_audited(admin):
    resp = await admin.post("/api/sustainability/recompute")
    assert resp.status_code == 200 and resp.json()["requests"] > 0
    entries = (await admin.get("/api/audit/admin-log")).json()
    assert any(e["action"] == "sustainability.recompute" and e["actor"] == "admin@meridian.example" for e in entries)


async def test_activity_detail_includes_the_impact(admin):
    rid = await _last_request_id("gpt-4o")
    detail = (await admin.get(f"/api/activity/{rid}")).json()
    assert detail["impact"]["method"] == "estimated" and detail["impact"]["co2e_basis"] == "location-based"


async def test_breakdown_rows_link_to_the_requests_behind_them(admin):
    for by, param in (("model", "model"), ("tool", "app_id")):
        data = (await admin.get("/api/sustainability/breakdown", params={"by": by, "range": "90d"})).json()
        item = next(i for i in data["items"] if i["link"].get(param))
        listed = (await admin.get("/api/activity", params={"range": "90d", param: item["link"][param],
                                                           "impact_method": item["link"]["impact_method"]})).json()
        assert listed["total"] == item["requests"]


async def test_activity_filters_by_figure_method_and_zone(admin):
    summary = (await admin.get("/api/sustainability/summary", params={"range": "90d"})).json()
    gaps = (await admin.get("/api/activity", params={"range": "90d", "impact_method": "not_estimable"})).json()
    assert gaps["total"] == summary["totals"]["methods"]["not_estimable"]
    zone = summary["zones"][0]
    listed = (await admin.get("/api/activity", params={"range": "90d", "zone": zone["zone"]})).json()
    assert listed["total"] == zone["requests"]




def test_a_broken_installation_switches_figures_off_instead_of_failing(monkeypatch, tmp_path):
    monkeypatch.setattr(reference, "DATA", tmp_path / "missing")
    reference.grid_factors.cache_clear()
    profile_mod.active.cache_clear()
    try:
        result = profile_mod.active()
        assert isinstance(result, ProfileError) and "FileNotFoundError" in str(result)
    finally:
        reference.grid_factors.cache_clear()
        profile_mod.active.cache_clear()


def test_other_provider_uses_the_country_set_in_the_profile() -> None:
    p = make_profile(deployments=[
        {"name": "Groq", "match": {"models": ["openai/gpt-oss*"]}, "provider": "other", "country": "WORLD"},
        {"name": "Hosted EU", "match": {"models": ["eu-model"]}, "provider": "other", "country": "fin"},
        {"name": "Unset", "match": {"models": ["mystery"]}, "provider": "other"},
    ])
    groq = p.place("openai/gpt-oss-20b")
    assert (groq.zone, groq.zone_basis) == ("WORLD", "configured") and "world average" in groq.zone_note
    assert p.place("eu-model").zone == "FIN"
    assert p.place("mystery").zone is None and any("needs a country" in x for x in p.problems)
    r = run("openai/gpt-oss-20b", profile=p)
    assert r.method == "estimated" and r.size_source == "https://huggingface.co/openai/gpt-oss-20b"
    assert r.grid_gco2e_per_kwh == reference.grid_factors()["WORLD"].gco2e_per_kwh
    with pytest.raises(ProfileError, match="country"):
        make_profile(deployments=[{"name": "x", "provider": "other", "country": "Narnia"}])
