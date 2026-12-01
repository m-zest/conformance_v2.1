"""Routing: off by default, shadow records only, enforce rewrites the model and forwards to LiteLLM.

A fake LiteLLM sits in front of the in-process simulator: it checks the compliance token against the
routed body (the simulator does that), then adds the x-litellm-* headers LiteLLM sends.
"""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import jwt
import pytest
import pytest_asyncio
from sqlalchemy import select

from app import ledger
from app.config import settings
from app.db import SessionLocal
from app.gateway.proxy import gateway
from app.models import ApiKey, Application, Policy, RequestLog
from app.policy import policies
from app.pricing import estimate_cost
from app.security import hash_key
from app.signing import TOKEN_HEADER, body_hash
from conftest import TEST_KEY, settle, user_headers

ROOT = Path(__file__).resolve().parents[2]
SIM_TIERS = ROOT / "deploy" / "litellm" / "config.simulator.yaml"
LIVE_TIERS = ROOT / "deploy" / "litellm" / "config.yaml"
BEDROCK_TIERS = ROOT / "deploy" / "litellm" / "config.bedrock.yaml"
IBAN = "DE89 3704 0044 0532 0130 00"


class FakeLiteLLM:
    """Relays every upstream call to the simulator; calls to the litellm host also get LiteLLM's headers."""

    def __init__(self, upstream: httpx.AsyncClient) -> None:
        self.upstream = upstream
        self.calls: list[tuple[httpx.Request, bytes]] = []
        self.answer_group: str | None = None   # simulate a LiteLLM fallback to another group

    async def handler(self, request: httpx.Request) -> httpx.Response:
        body = await request.aread()
        self.calls.append((request, body))
        headers = {k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}
        resp = await self.upstream.request(request.method, request.url.path, content=body, headers=headers,
                                           params=request.url.params)
        out = {k: v for k, v in resp.headers.items() if k.lower() not in ("content-length", "content-encoding")}
        if request.url.host == "litellm":
            group = self.answer_group or json.loads(body)["model"]
            out.update({"x-litellm-model-group": group, "x-litellm-model-name": f"openai/sim-{group}",
                        "x-litellm-model-api-base": "http://tier-simulator:9000/v1"})
        return httpx.Response(resp.status_code, headers=out, content=resp.content)

    @property
    def last(self) -> tuple[httpx.Request, bytes]:
        return self.calls[-1]


async def _policy_id() -> str:
    async with SessionLocal() as s:
        key = (await s.execute(select(ApiKey).where(ApiKey.key_hash == hash_key(TEST_KEY)))).scalar_one()
        app_row = (await s.execute(select(Application).where(Application.id == key.app_id))).scalar_one()
        if app_row.policy_id:
            return app_row.policy_id
        return (await s.execute(select(Policy).where(Policy.is_default.is_(True)))).scalars().first().id


async def _store_routing(policy_id: str, block) -> None:
    from app.routing.router import router
    async with SessionLocal() as s:
        policy = (await s.execute(select(Policy).where(Policy.id == policy_id))).scalar_one()
        policy.routing = block
        await s.commit()
    policies.invalidate()
    router.reset()


@pytest_asyncio.fixture
async def fake(stack):
    relay = FakeLiteLLM(stack["upstream"])
    original = gateway.client
    gateway.client = httpx.AsyncClient(transport=httpx.MockTransport(relay.handler))
    yield relay
    await gateway.client.aclose()
    gateway.client = original


@pytest_asyncio.fixture
async def routing_on(fake, monkeypatch):
    from app.routing.router import router
    monkeypatch.setattr(settings, "routing_enabled", True)
    monkeypatch.setattr(settings, "routing_upstream_url", "http://litellm:4000")
    monkeypatch.setattr(settings, "routing_upstream_key", "sk-routing-test")
    monkeypatch.setattr(settings, "routing_tiers_file", str(SIM_TIERS))
    router.reset()
    policy_id = await _policy_id()

    async def use(**block):
        await _store_routing(policy_id, block or None)

    yield SimpleNamespace(fake=fake, use=use, policy_id=policy_id)
    await _store_routing(policy_id, None)


async def _row(request_id: str) -> RequestLog:
    await settle()
    async with SessionLocal() as s:
        return (await s.execute(select(RequestLog).where(RequestLog.id == request_id))).scalar_one()


def _chat(text: str, model: str = "simulator-small", **extra) -> bytes:
    return json.dumps({"model": model, "messages": [{"role": "user", "content": text}], **extra}).encode()


def _post(client, path: str, raw: bytes, headers: dict):
    return client.post(path, content=raw, headers={**headers, "content-type": "application/json"})


def _claims(request: httpx.Request) -> dict:
    return jwt.decode(request.headers[TOKEN_HEADER], options={"verify_signature": False})


# ---------------------------------------------------------------- off by default

def test_routing_package_is_not_loaded_when_off():
    env = {**os.environ, "ROUTING_ENABLED": "", "PYTHONPATH": os.pathsep.join([str(ROOT), str(ROOT / "backend")])}
    code = ("import sys, app.main, app.gateway.proxy, app.recorder, app.ledger, app.telemetry, app.api.admin; "
            "assert not [m for m in sys.modules if m.startswith('app.routing')], 'routing was imported'; "
            "assert not [r for r in app.main.app.routes if getattr(r, 'path', '').startswith('/api/routing')]")
    result = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT / "backend", capture_output=True,
                            text=True, timeout=120)
    assert result.returncode == 0, result.stderr[-2000:]


async def test_off_forwards_the_same_bytes_even_with_a_stored_block(client, fake):
    policy_id = await _policy_id()
    await _store_routing(policy_id, {"mode": "enforce", "allow_pinning": True})
    try:
        raw = _chat("Explain the difference between a list and a tuple.", model="tier-light")
        resp = await _post(client, "/v1/chat/completions", raw, user_headers("off.user@meridian.example"))
        assert resp.status_code == 200
        assert not [h for h in resp.headers if h.startswith("x-conformance-route")]
        request, body = fake.last
        assert request.url.host == "simulator" and request.url.path == "/v1/chat/completions"
        assert body == raw
        claims = _claims(request)
        assert claims["bh"] == body_hash(raw) and "route" not in claims
        row = await _row(resp.headers["x-conformance-request-id"])
        assert row.route_mode is None and row.route_tier is None and row.route_cost_usd is None
        assert "route" not in ledger.request_payload(row)
    finally:
        await _store_routing(policy_id, None)


async def test_policy_api_refuses_a_routing_block_when_off(admin):
    policy = (await admin.get("/api/policies")).json()["items"][0]
    assert "routing" not in policy
    body = {k: policy[k] for k in ("name", "description", "mode", "rules", "custom_terms")}
    resp = await admin.put(f"/api/policies/{policy['id']}", json={**body, "routing": {"mode": "shadow"}})
    assert resp.status_code == 400 and "not enabled" in resp.json()["detail"]
    resp = await admin.put(f"/api/policies/{policy['id']}", json={**body, "routing": None})
    assert resp.status_code == 200


# ---------------------------------------------------------------- policy API with routing on

async def test_policy_api_validates_and_keeps_the_routing_block(admin, routing_on):
    listed = (await admin.get("/api/policies")).json()["items"]
    policy = next(p for p in listed if p["id"] == routing_on.policy_id)
    assert policy["routing"] is None
    body = {k: policy[k] for k in ("name", "description", "mode", "rules", "custom_terms")}
    url = f"/api/policies/{policy['id']}"
    for bad, message in (({"mode": "always"}, "mode"), ({"tau": 1.5}, "tau"), ({"colour": "teal"}, "unknown"),
                         ({"tiers": {"light": "tier-nano"}}, "no model group"),
                         ({"tiers": {"light": "tier-medium"}}, "not the light tier"),
                         ({"pinnable_models": ["gpt-unknown"]}, "pinnable"),
                         ({"residency_categories": ["pii.weather"]}, "category")):
        resp = await admin.put(url, json={**body, "routing": bad})
        assert resp.status_code == 400 and message in resp.json()["detail"], (bad, resp.text)
    resp = await admin.put(url, json={**body, "routing": {"mode": "shadow", "tau": 0.9}})
    assert resp.status_code == 200
    stored = resp.json()["routing"]
    assert stored["mode"] == "shadow" and stored["tau"] == 0.9 and stored["tiers"]["heavy"] == "tier-heavy"
    resp = await admin.put(url, json=body)   # an update without the block keeps it
    assert resp.json()["routing"] == stored
    audit = (await admin.get("/api/audit/admin-log", params={"limit": 5})).json()
    entries = audit.get("items", audit) if isinstance(audit, dict) else audit
    assert any((e.get("details") or {}).get("routing") for e in entries)
    resp = await admin.put(url, json={**body, "routing": None})
    assert resp.status_code == 200 and resp.json()["routing"] is None


async def test_routing_status_lists_tiers_and_prices(admin, routing_on):
    from app.main import app
    from app.routing.api import router as routing_api
    if not any(getattr(r, "path", "") == "/api/routing/status" for r in app.routes):
        app.include_router(routing_api)
    status = (await admin.get("/api/routing/status")).json()
    assert status["ok"] and [t["tier"] for t in status["tiers"]] == ["light", "medium", "heavy", "local"]
    heavy = next(t for t in status["tiers"] if t["tier"] == "heavy")
    assert heavy["input_per_mtok"] == pytest.approx(3.3) and heavy["output_per_mtok"] == pytest.approx(16.5)
    assert "cand-sonnet-4-6-high" in [g["alias"] for g in status["other_groups"]]


# ---------------------------------------------------------------- shadow

async def test_shadow_records_the_decision_and_forwards_unchanged(client, routing_on):
    await routing_on.use(mode="shadow")
    raw = _chat("Write a function that merges two sorted lists.")
    resp = await _post(client, "/v1/chat/completions", raw, user_headers("shadow.user@meridian.example"))
    assert resp.status_code == 200
    assert resp.headers["x-conformance-route-mode"] == "shadow"
    assert resp.headers["x-conformance-route-tier"] == "heavy"
    assert resp.headers["x-conformance-route-reason"] == "fallback"
    request, body = routing_on.fake.last
    assert request.url.host == "simulator" and body == raw
    assert request.headers["authorization"] == f"Bearer {settings.openai_api_key}"
    assert _claims(request)["route"] == {"mode": "shadow", "tier": "heavy", "alias": "tier-heavy",
                                         "reason": "fallback"}
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.route_mode == "shadow" and row.route_tier == "heavy" and row.route_reason == "fallback"
    assert row.model == "simulator-small" and row.route_requested_model == "simulator-small"
    assert row.cost_usd == estimate_cost("simulator-small", row.input_tokens, row.output_tokens)
    expected = (row.input_tokens * 3.3 + row.output_tokens * 16.5) / 1_000_000
    assert row.route_cost_usd == pytest.approx(expected) and row.route_baseline_cost_usd == pytest.approx(expected)
    assert row.route_saved_usd is None and row.route_ms is not None and row.route_tau == 0.85
    assert ledger.request_payload(row)["route"]["mode"] == "shadow"


# ---------------------------------------------------------------- enforce

async def test_enforce_rewrites_the_model_and_forwards_to_litellm(client, admin, routing_on):
    await routing_on.use(mode="enforce")
    resp = await _post(client, "/v1/chat/completions", _chat("Refactor this module to use asyncio."),
                       user_headers("enforce.user@meridian.example"))
    assert resp.status_code == 200 and resp.headers["x-conformance-route-tier"] == "heavy"
    assert not [h for h in resp.headers if h.startswith("x-litellm-")]
    request, body = routing_on.fake.last
    assert str(request.url) == "http://litellm:4000/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer sk-routing-test"
    assert json.loads(body)["model"] == "tier-heavy"
    claims = _claims(request)
    assert claims["bh"] == body_hash(body) and claims["route"]["alias"] == "tier-heavy"
    assert resp.json()["model"] == "tier-heavy"   # the simulator checked the token against this body
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.model == "openai/sim-tier-heavy" and row.route_answered_tier == "heavy"
    assert row.cost_usd == row.route_cost_usd == row.route_baseline_cost_usd and row.route_saved_usd == 0
    assert row.prompt_sha256 == hashlib.sha256(body).hexdigest()
    assert (await admin.get("/api/audit/verify")).json()["valid"]


async def test_pinned_tier_alias_saves_against_the_large_baseline(client, routing_on):
    await routing_on.use(mode="enforce", allow_pinning=True)
    resp = await _post(client, "/v1/chat/completions", _chat("Rename the variable x to count.", model="tier-light"),
                       user_headers("pin.user@meridian.example"))
    assert resp.headers["x-conformance-route-tier"] == "light"
    assert resp.headers["x-conformance-route-reason"] == "pinned"
    assert json.loads(routing_on.fake.last[1])["model"] == "tier-light"
    row = await _row(resp.headers["x-conformance-request-id"])
    light = (row.input_tokens * 0.15 + row.output_tokens * 0.6) / 1_000_000
    heavy = (row.input_tokens * 3.3 + row.output_tokens * 16.5) / 1_000_000
    assert row.route_cost_usd == pytest.approx(light) and row.route_baseline_cost_usd == pytest.approx(heavy)
    assert row.route_saved_usd == pytest.approx(heavy - light) and row.route_saved_usd > 0


async def test_pinning_needs_the_policy_to_allow_it(client, routing_on):
    await routing_on.use(mode="enforce")
    resp = await _post(client, "/v1/chat/completions", _chat("Rename x.", model="tier-light"),
                       user_headers("nopin.user@meridian.example"))
    assert resp.headers["x-conformance-route-tier"] == "heavy"


async def test_pinnable_model_group_outside_the_tiers(client, routing_on):
    await routing_on.use(mode="enforce", allow_pinning=True, pinnable_models=["cand-gpt-oss-120b"])
    resp = await _post(client, "/v1/chat/completions", _chat("Explain this.", model="cand-gpt-oss-120b"),
                       user_headers("pin2.user@meridian.example"))
    assert resp.headers["x-conformance-route-tier"] == "pinned"
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.route_tier is None and row.route_alias == "cand-gpt-oss-120b"
    assert row.route_cost_usd == pytest.approx((row.input_tokens * 0.15 + row.output_tokens * 0.6) / 1_000_000)


async def test_data_residency_is_off_unless_the_policy_turns_it_on():
    from app.routing.policy import parse_routing
    assert parse_routing({"mode": "enforce"}).data_residency is False
    assert parse_routing({"mode": "enforce", "data_residency": True}).data_residency is True


async def test_sensitive_request_stays_on_the_local_tier(client, routing_on):
    await routing_on.use(mode="enforce", allow_pinning=True, data_residency=True)
    raw = _chat(f"Why is the transfer to {IBAN} rejected by our validation code?", model="tier-light")
    resp = await _post(client, "/v1/chat/completions", raw, user_headers("residency.user@meridian.example"))
    assert resp.headers["x-conformance-action"] == "masked"
    assert resp.headers["x-conformance-route-tier"] == "local"
    assert resp.headers["x-conformance-route-reason"] == "data_residency"
    body = json.loads(routing_on.fake.last[1])
    assert body["model"] == "tier-local" and "DE89" not in body["messages"][0]["content"]
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.route_tier == "local" and row.route_cost_usd == 0 and row.route_saved_usd > 0


async def test_residency_can_be_switched_off(client, routing_on):
    await routing_on.use(mode="enforce", data_residency=False)
    resp = await _post(client, "/v1/chat/completions", _chat(f"Check {IBAN}"), user_headers("res2@meridian.example"))
    assert resp.headers["x-conformance-route-tier"] == "heavy"


async def test_litellm_fallback_is_recorded_and_priced(client, routing_on):
    await routing_on.use(mode="enforce", allow_pinning=True)
    routing_on.fake.answer_group = "tier-medium"
    resp = await _post(client, "/v1/chat/completions", _chat("Add a docstring.", model="tier-light"),
                       user_headers("fallback.user@meridian.example"))
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.route_tier == "light" and row.route_answered_tier == "medium"
    assert row.route_cost_usd == pytest.approx((row.input_tokens * 0.15 + row.output_tokens * 0.6) / 1_000_000)


async def test_enforced_streaming_chat(client, routing_on):
    await routing_on.use(mode="enforce")
    raw = _chat("Explain recursion.", stream=True, stream_options={"include_usage": True})
    resp = await _post(client, "/v1/chat/completions", raw, user_headers("stream.user@meridian.example"))
    assert resp.status_code == 200 and "data: [DONE]" in resp.text
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.stream and row.model == "openai/sim-tier-heavy" and row.output_tokens > 0


async def test_enforced_anthropic_messages(client, routing_on):
    await routing_on.use(mode="enforce")
    raw = json.dumps({"model": "claude-sonnet-5-5", "max_tokens": 200,
                      "messages": [{"role": "user", "content": "Fix the null check in this handler."}]}).encode()
    headers = {"x-api-key": TEST_KEY, "anthropic-version": "2023-06-01", "anthropic-beta": "some-beta",
               "x-end-user": "anthropic.user@meridian.example"}
    resp = await _post(client, "/v1/messages", raw, headers)
    assert resp.status_code == 200 and resp.json()["type"] == "message"
    request, body = routing_on.fake.last
    assert str(request.url) == "http://litellm:4000/v1/messages" and json.loads(body)["model"] == "tier-heavy"
    assert request.headers["anthropic-version"] == "2023-06-01" and "anthropic-beta" not in request.headers
    assert request.headers["authorization"] == "Bearer sk-routing-test" and "x-api-key" not in request.headers
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.route_requested_model == "claude-sonnet-5-5" and row.protocol == "anthropic.messages"


async def test_enforced_responses_api(client, routing_on):
    await routing_on.use(mode="enforce")
    raw = json.dumps({"model": "gpt-x", "input": "Write a unit test for parse_date."}).encode()
    resp = await _post(client, "/v1/responses", raw, user_headers("responses.user@meridian.example"))
    assert resp.status_code == 200
    assert str(routing_on.fake.last[0].url) == "http://litellm:4000/v1/responses"


async def test_blocked_requests_are_never_routed(client, routing_on):
    await routing_on.use(mode="enforce")
    calls = len(routing_on.fake.calls)
    resp = await _post(client, "/v1/chat/completions",
                       _chat("deploy with AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
                       user_headers("blocked.route@meridian.example"))
    assert resp.status_code == 403 and len(routing_on.fake.calls) == calls
    assert "x-conformance-route-tier" not in resp.headers
    assert (await _row(resp.headers["x-conformance-request-id"])).route_mode is None


async def test_litellm_unreachable_is_a_502_with_the_route_recorded(client, routing_on):
    await routing_on.use(mode="enforce")

    async def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    working = gateway.client
    gateway.client = httpx.AsyncClient(transport=httpx.MockTransport(down))
    try:
        resp = await _post(client, "/v1/chat/completions", _chat("hello"), user_headers("down.user@meridian.example"))
    finally:
        await gateway.client.aclose()
        gateway.client = working
    assert resp.status_code == 502
    row = await _row(resp.headers["x-conformance-request-id"])
    assert row.action == "error" and row.route_tier == "heavy"


async def test_a_broken_tier_file_disables_routing_without_failing_requests(client, routing_on, monkeypatch,
                                                                            tmp_path):
    from app.routing.router import router
    await routing_on.use(mode="enforce")
    monkeypatch.setattr(settings, "routing_tiers_file", str(tmp_path / "missing.yaml"))
    router.reset()
    raw = _chat("hello there")
    resp = await _post(client, "/v1/chat/completions", raw, user_headers("broken.tiers@meridian.example"))
    assert resp.status_code == 200 and "x-conformance-route-tier" not in resp.headers
    assert routing_on.fake.last[0].url.host == "simulator" and routing_on.fake.last[1] == raw
    assert not router.status()["ok"]


# ---------------------------------------------------------------- units

def test_tier_files_parse():
    from app.routing.tiers import load_tiers
    for path in (SIM_TIERS, LIVE_TIERS, BEDROCK_TIERS):
        tiers = load_tiers(path)
        assert set(tiers.tiers) == {"light", "medium", "heavy", "local"}
        assert tiers.tier("local").role == "residency" and len(tiers.digest) == 64
        candidates = [g for g in tiers.groups.values() if g.alias.startswith("cand-")]
        assert candidates and all(g.tier is None for g in candidates)
    live = load_tiers(LIVE_TIERS)
    assert live.tier("heavy").price_confirmed and not live.tier("light").price_confirmed
    assert live.tier("medium").cost(1_000_000, 1_000_000) == pytest.approx(0.60)
    bedrock = load_tiers(BEDROCK_TIERS)
    assert bedrock.tier("heavy").cost(1_000_000, 1_000_000) == pytest.approx(19.8)
    assert {g.alias for g in bedrock.groups.values()} >= {"cand-haiku-4-5", "cand-sonnet-4-6-high"}


@pytest.mark.parametrize("doc, message", [
    (None, "no model_list"),
    ({"model_list": ["x"]}, "mapping"),
    ({"model_list": [{"litellm_params": {}}]}, "model_name"),
    ({"model_list": [{"model_name": "a", "litellm_params": []}]}, "mappings"),
    ({"model_list": [{"model_name": "a", "model_info": {"conformance_tier": "huge"}}]}, "conformance_tier"),
    ({"model_list": [{"model_name": "a", "model_info": {"conformance_tier": "light", "conformance_role": "x"}}]},
     "conformance_role"),
    ({"model_list": [{"model_name": "a", "model_info": {"conformance_tier": "light",
                                                        "conformance_role": "residency"}}]}, "residency role"),
    ({"model_list": [{"model_name": "a", "model_info": {"input_cost_per_token": -1}}]}, "zero or more"),
    ({"model_list": [{"model_name": "a", "model_info": {"output_cost_per_token": True}}]}, "zero or more"),
    ({"model_list": [{"model_name": "a", "model_info": {"conformance_tier": "light"}}]}, "no medium, heavy"),
])
def test_tier_file_errors(doc, message):
    from app.routing.tiers import TierConfigError, parse_tiers
    with pytest.raises(TierConfigError, match=message):
        parse_tiers(doc)


def _tier(alias, tier, price=0.0):
    return {"model_name": alias, "litellm_params": {"model": f"x/{alias}"},
            "model_info": {"conformance_tier": tier, "input_cost_per_token": price}}


def test_tier_groups_with_several_deployments():
    from app.routing.tiers import TierConfigError, parse_tiers
    base = [_tier("s", "light"), _tier("m", "medium"), _tier("l", "heavy")]
    assert set(parse_tiers({"model_list": [*base, _tier("s", "light")]}).groups) == {"s", "m", "l"}
    with pytest.raises(TierConfigError, match="share tier and price"):
        parse_tiers({"model_list": [*base, _tier("s", "light", 1e-6)]})
    with pytest.raises(TierConfigError, match="served by both"):
        parse_tiers({"model_list": [*base, _tier("s2", "light")]})


def test_tier_file_read_errors(tmp_path):
    from app.routing.tiers import TierConfigError, load_tiers
    with pytest.raises(TierConfigError, match="cannot read"):
        load_tiers(tmp_path / "nope.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("model_list: [unclosed", encoding="utf-8")
    with pytest.raises(TierConfigError, match="not valid YAML"):
        load_tiers(bad)


def test_routing_block_defaults_and_round_trip():
    from app.routing.policy import RoutingPolicy, parse_routing
    assert parse_routing(None) == RoutingPolicy() and not RoutingPolicy().active
    block = parse_routing({"mode": "enforce", "tau": 1, "pinnable_models": ["a", "a", " b "],
                           "monthly_budget_usd": 50, "tiers": {"light": "my-light"}})
    assert block.active and block.tau == 1.0 and block.pinnable_models == ("a", "b")
    assert block.tiers["light"] == "my-light" and block.tiers["heavy"] == "tier-heavy"
    assert parse_routing(block.to_dict()) == block


@pytest.mark.parametrize("block, message", [
    ([], "must be an object"), ({"mode": "on"}, "mode"), ({"tau": 0}, "tau"), ({"tau": True}, "tau"),
    ({"max_escalations": 4}, "max_escalations"), ({"max_escalations": 1.5}, "max_escalations"),
    ({"monthly_budget_usd": -1}, "monthly_budget_usd"), ({"allow_pinning": "yes"}, "true or false"),
    ({"pinnable_models": "a"}, "list of names"), ({"pinnable_models": [""]}, "list of names"),
    ({"tiers": {"huge": "x"}}, "tiers maps"), ({"tiers": {"light": ""}}, "tiers maps"),
])
def test_routing_block_errors(block, message):
    from app.routing.policy import RoutingPolicyError, parse_routing
    with pytest.raises(RoutingPolicyError, match=message):
        parse_routing(block)


def test_routing_block_against_tiers_without_a_local_tier():
    from app.routing.policy import RoutingPolicyError, parse_routing, validate_against
    from app.routing.tiers import parse_tiers
    tiers = parse_tiers({"model_list": [_tier("tier-light", "light"), _tier("tier-medium", "medium"),
                                        _tier("tier-heavy", "heavy")]})
    validate_against(parse_routing({"mode": "off"}), tiers)
    validate_against(parse_routing({"mode": "enforce", "data_residency": False}), tiers)
    with pytest.raises(RoutingPolicyError, match="needs a local tier"):
        validate_against(parse_routing({"mode": "enforce", "data_residency": True}), tiers)


def test_router_never_raises_and_skips_what_it_cannot_route(monkeypatch, caplog):
    from app.routing.router import Router
    router = Router(str(SIM_TIERS))
    policy = SimpleNamespace(id="p1", version=1, routing={"mode": "enforce"})
    assert router.plan(policy=policy, protocol="openai.embeddings", body={}, findings=[]) is None
    broken = SimpleNamespace(id="p2", version=1, routing={"mode": "sometimes"})
    assert router.plan(policy=broken, protocol="openai.chat", body={}, findings=[]) is None
    assert "invalid" in caplog.text
    monkeypatch.setattr(router, "_plan", lambda *a: 1 / 0)
    assert router.plan(policy=policy, protocol="openai.chat", body={}, findings=[]) is None
    assert "routing failed" in caplog.text


def test_residency_without_a_local_group_is_not_routed(tmp_path, caplog):
    from app.routing.router import Router
    path = tmp_path / "tiers.yaml"
    path.write_text(json.dumps({"model_list": [_tier("tier-light", "light"), _tier("tier-medium", "medium"),
                                               _tier("tier-heavy", "heavy")]}), encoding="utf-8")
    router = Router(str(path))
    policy = SimpleNamespace(id="p3", version=1, routing={"mode": "enforce", "data_residency": True})
    finding = SimpleNamespace(category="pii.financial")
    assert router.plan(policy=policy, protocol="openai.chat", body={}, findings=[finding]) is None
    assert "needs the local tier" in caplog.text
    decision = router.plan(policy=policy, protocol="openai.chat", body={}, findings=[])
    assert decision is not None and decision.tier == "heavy"


def test_decision_helpers():
    from app.routing.router import Router
    decision = Router(str(SIM_TIERS)).plan(policy=SimpleNamespace(id="p4", version=1, routing={"mode": "shadow"}),
                                           protocol="openai.chat", body={"model": "m"}, findings=[])
    decision.p_success = 0.912
    assert decision.response_headers()["x-conformance-route-p-success"] == "0.912"
    assert decision.upstream_headers("openai.chat", {"accept": "text/event-stream"})["accept"] == "text/event-stream"
    decision.alias = "unknown-group"
    columns = decision.columns(100, 100)
    assert columns["route_cost_usd"] is None and columns["route_saved_usd"] is None


def test_span_attributes():
    from app.routing.telemetry import span_attributes
    assert span_attributes(SimpleNamespace(route_mode=None)) == {}
    row = SimpleNamespace(route_mode="enforce", route_reason="pinned", route_alias="tier-light", route_tier="light",
                          route_tau=0.85, route_escalations=0, route_ms=0.4, route_requested_model="tier-light",
                          route_answered_tier="medium", route_p_success=None, route_cost_usd=0.001,
                          route_baseline_cost_usd=0.02, route_saved_usd=0.019)
    attrs = span_attributes(row)
    assert attrs["conformance.route.tier"] == "light" and attrs["conformance.route.saved_usd"] == 0.019
    assert attrs["conformance.route.answered_tier"] == "medium" and "conformance.route.p_success" not in attrs


def test_gateway_bills_reasoning_tokens_as_output():
    from app.gateway.adapters import billed_output_tokens

    assert billed_output_tokens({"completion_tokens": 900, "completion_tokens_details": {"reasoning_tokens": 700}}) == 900
    assert billed_output_tokens({"completion_tokens": 100, "completion_tokens_details": {"reasoning_tokens": 700}}) == 700
    assert billed_output_tokens({"prompt_tokens": 5}) is None


def test_stored_policies_with_the_old_class_names_still_load():
    from app.routing.policy import parse_routing

    old = {"mode": "shadow", "tiers": {"small": "tier-small", "medium": "tier-medium", "large": "tier-large"},
           "pinnable_models": ["tier-large"]}
    policy = parse_routing(old)
    assert policy.tiers["light"] == "tier-light" and policy.tiers["heavy"] == "tier-heavy"
    assert policy.pinnable_models == ("tier-heavy",)
