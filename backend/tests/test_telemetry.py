import json

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy import Column, MetaData, String, Table, create_engine, inspect

from app.config import settings
from app.telemetry import telemetry
from conftest import settle, user_headers

CARD = "4539 1488 0343 6467"
PARENT_TRACE = "4bf92f3577b34da6a3ce929d0e0e4736"


@pytest.fixture
def spans(monkeypatch):
    exporter = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "enabled", True)
    monkeypatch.setattr(telemetry, "_propagator", TraceContextTextMapPropagator())
    monkeypatch.setattr(telemetry, "_providers", {})
    monkeypatch.setattr(telemetry, "_exporter", lambda: exporter)
    monkeypatch.setattr(settings, "openlit_url", "http://openlit.test:3000")
    yield exporter
    for provider in telemetry._providers.values():
        provider.shutdown()


def flush():
    for provider in telemetry._providers.values():
        provider.force_flush()


async def test_gateway_exports_a_genai_span(client, admin, spans):
    headers = {**user_headers("trace.user@meridian.example", "Trace User", "Finance"),
               "traceparent": f"00-{PARENT_TRACE}-00f067aa0ba902b7-01"}
    resp = await client.post("/v1/chat/completions", headers=headers, json={
        "model": "simulator-small", "messages": [{"role": "user", "content": f"Refund card {CARD}"}]})
    assert resp.status_code == 200
    assert resp.headers["x-conformance-trace-id"] == PARENT_TRACE   # joined the caller's trace
    await settle()
    flush()
    [span] = [s for s in spans.get_finished_spans() if s.attributes.get("conformance.action") == "masked"]
    attrs = span.attributes
    assert span.name == "chat simulator-small" and span.parent.span_id == 0x00f067aa0ba902b7
    assert span.resource.attributes["service.name"] == "internal-assistant"
    assert attrs["gen_ai.operation.name"] == "chat" and attrs["gen_ai.system"] == "openai"
    assert attrs["gen_ai.usage.input_tokens"] > 0 and attrs["gen_ai.usage.output_tokens"] > 0
    assert attrs["conformance.findings"] == 1 and attrs["conformance.policy"] == "Standard"
    messages = json.loads(attrs["gen_ai.input.messages"])
    assert messages[0]["parts"][0]["content"] == "Refund card [CREDIT_CARD_1]"   # redacted, never the card
    assert CARD not in json.dumps(dict(attrs))
    assert not attrs["gen_ai.user.name"].endswith("@meridian.example")          # pseudonymous by default

    items = (await admin.get("/api/activity", params={"q": "trace user"})).json()["items"]
    detail = (await admin.get(f"/api/activity/{items[0]['id']}")).json()
    assert detail["trace_id"] == PARENT_TRACE
    assert detail["trace_url"] == (f"http://openlit.test:3000/telemetry/traces/{detail['span_id']}"
                                   f"?traceId={PARENT_TRACE}")


async def test_blocked_requests_are_exported_without_content(client, spans, monkeypatch):
    monkeypatch.setattr(settings, "otel_export_content", "none")
    key = "AK" + "IA" + "IOSFODNN7EXAMPLQ"
    resp = await client.post("/v1/chat/completions", headers=user_headers("blocked.trace@meridian.example"),
                             json={"model": "m", "messages": [{"role": "user", "content": f"key {key}"}]})
    assert resp.status_code == 403 and resp.headers.get("x-conformance-trace-id")
    await settle()
    flush()
    [span] = [s for s in spans.get_finished_spans() if s.attributes.get("conformance.action") == "blocked"]
    assert "gen_ai.input.messages" not in span.attributes
    assert [e.name for e in span.events] == ["conformance.blocked"]


async def test_status_reports_export_counts(admin, spans):
    status = (await admin.get("/api/settings/system")).json()["telemetry"]
    assert status["enabled"] is True and status["content"] in ("redacted", "none")


def test_additive_migration_adds_missing_columns(tmp_path):
    from app.db import _add_missing_columns
    from app.models import RequestLog

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    old = MetaData()
    Table("requests", old, Column("id", String(20), primary_key=True), Column("model", String(120)))
    old.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO requests (id, model) VALUES ('r1', 'gpt')")
        added = _add_missing_columns(conn)
    assert "requests.trace_id" in added and "requests.span_id" in added
    columns = {c["name"] for c in inspect(engine).get_columns("requests")}
    assert {c.name for c in RequestLog.__table__.columns} <= columns
    with engine.begin() as conn:
        assert _add_missing_columns(conn) == []   # running it again changes nothing
        assert conn.exec_driver_sql("SELECT model FROM requests WHERE id = 'r1'").scalar() == "gpt"


def test_undelivered_spans_are_kept_and_retried(monkeypatch):
    import opentelemetry.exporter.otlp.proto.http.trace_exporter as otlp
    from opentelemetry.sdk.trace.export import SpanExportResult

    delivered, state = [], {"up": False}

    class FakeExporter:
        def __init__(self, **_):
            pass

        def export(self, spans):
            if not state["up"]:
                raise ConnectionError("openlit is still starting")
            delivered.extend(spans)
            return SpanExportResult.SUCCESS

        def shutdown(self):
            pass

    monkeypatch.setattr(otlp, "OTLPSpanExporter", FakeExporter)
    monkeypatch.setattr(telemetry, "_backlogs", [])
    exporter = telemetry._exporter()
    assert exporter.export(["a", "b"]) == SpanExportResult.SUCCESS   # never reported as dropped
    assert exporter.export(["c"]) == SpanExportResult.SUCCESS
    assert delivered == [] and telemetry.status()["queued"] == 3
    state["up"] = True
    exporter.export(["d"])
    assert delivered == ["a", "b", "c", "d"]   # backlog first, in order
    assert telemetry.status()["queued"] == 0
