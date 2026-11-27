"""OpenTelemetry export of AI interactions to OpenLIT or any OTLP backend.

Every interaction the gateway handles, and every interaction a connector
observes, becomes one span that follows the OpenTelemetry GenAI semantic
conventions (gen_ai.*), so OpenLIT shows it with model, tokens, cost and
latency. The governance decision travels with it as conformance.* attributes.

Privacy: prompts and responses are exported only in the same redacted form
that Conformance stores (OTEL_EXPORT_CONTENT=redacted), or not at all (none).
Users are exported as an internal pseudonymous ID unless OTEL_EXPORT_USER=email.

Trace context: when the calling application sends a W3C traceparent header
(for example because it is instrumented with the OpenLIT SDK), the gateway span
becomes a child of the application's trace, so OpenLIT shows the policy
decision inside the application's own trace. The gateway also forwards a
traceparent header to the model provider.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import TYPE_CHECKING

from .config import settings

if TYPE_CHECKING:  # pragma: no cover
    from .recorder import Record

log = logging.getLogger("conformance.telemetry")


BACKLOG_LIMIT = 50_000
RETRY_SECONDS = 15


class _Stats:
    def __init__(self) -> None:
        self.exported = 0
        self.failed = 0          # spans dropped for good (backlog full)
        self.last_error = ""
        self.lock = threading.Lock()


class Telemetry:
    def __init__(self) -> None:
        self.enabled = bool(settings.otel_endpoint)
        self.stats = _Stats()
        self._providers: dict[str, object] = {}
        self._backlogs: list = []
        self._lock = threading.Lock()
        self._propagator = None
        if self.enabled:
            try:
                from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

                self._propagator = TraceContextTextMapPropagator()
            except Exception as exc:  # library missing
                self.enabled = False
                self.stats.last_error = f"OpenTelemetry libraries are not installed: {exc}"
                log.warning(self.stats.last_error)

    # ------------------------------------------------------------------ providers

    def _exporter(self):
        """An OTLP exporter that keeps undelivered spans and retries them.

        The OpenTelemetry exporter retries for a few seconds and then drops the batch. Spans that
        could not be delivered (OpenLIT still starting, a short outage) are kept in a bounded
        backlog and re-sent by a background thread, so nothing is lost while the backend is down.
        """
        from collections import deque

        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import SpanExportResult

        stats = self.stats
        base = OTLPSpanExporter(endpoint=settings.otel_endpoint.rstrip("/") + "/v1/traces",
                                headers=settings.otel_headers or None, timeout=5)
        backlog: deque = deque()
        send_lock = threading.Lock()

        def send(spans) -> bool:
            try:
                ok = base.export(spans) == SpanExportResult.SUCCESS
                error = "" if ok else "the OTLP endpoint rejected the spans"
            except Exception as exc:
                ok, error = False, f"{type(exc).__name__}: {exc}"[:300]
            with stats.lock:
                was_down = bool(stats.last_error)
                if ok:
                    stats.exported += len(spans)
                    stats.last_error = ""
                else:
                    stats.last_error = error or stats.last_error
            if ok and was_down:
                log.info("OTLP endpoint %s is reachable again; delivering queued traces", settings.otel_endpoint)
            elif not ok and not was_down:
                log.warning("OTLP endpoint %s is unreachable (%s); traces are queued and retried every %ss",
                            settings.otel_endpoint, error, RETRY_SECONDS)
            return ok

        def keep(spans) -> None:
            with stats.lock:
                backlog.extend(spans)
                overflow = len(backlog) - BACKLOG_LIMIT
                for _ in range(max(0, overflow)):
                    backlog.popleft()
                if overflow > 0:
                    stats.failed += overflow

        def drain() -> None:
            with send_lock:
                while True:
                    with stats.lock:
                        batch = [backlog.popleft() for _ in range(min(512, len(backlog)))]
                    if not batch:
                        return
                    if not send(batch):
                        with stats.lock:
                            backlog.extendleft(reversed(batch))
                        return

        def retry_loop() -> None:
            import time
            while True:
                time.sleep(RETRY_SECONDS)
                if backlog:
                    drain()

        threading.Thread(target=retry_loop, name="otel-retry", daemon=True).start()
        self._backlogs.append(backlog)

        class RetryingExporter:
            def export(self, spans):
                if backlog:
                    drain()
                if backlog or not send(spans):
                    keep(spans)
                return SpanExportResult.SUCCESS   # kept for retry, never dropped by the processor

            def shutdown(self):
                if backlog:
                    drain()
                base.shutdown()

            def force_flush(self, timeout_millis: int = 30000):
                return True

        return RetryingExporter()

    def _tracer(self, service: str):
        """One tracer provider per tool, so OpenLIT lists every tool as its own application."""
        with self._lock:
            provider = self._providers.get(service)
            if provider is None:
                from opentelemetry.sdk.resources import Resource
                from opentelemetry.sdk.trace import TracerProvider
                from opentelemetry.sdk.trace.export import BatchSpanProcessor

                resource = Resource.create({
                    "service.name": service,
                    "service.namespace": "conformance",
                    "deployment.environment": settings.otel_environment,
                    "telemetry.distro.name": "conformance-gateway",
                })
                provider = TracerProvider(resource=resource)
                provider.add_span_processor(BatchSpanProcessor(self._exporter(), max_queue_size=8192,
                                                               schedule_delay_millis=2000))
                self._providers[service] = provider
        return provider.get_tracer("conformance.gateway")

    # ------------------------------------------------------------------ spans

    def start(self, record: "Record", service: str, traceparent: str | None) -> dict:
        """Open the span when the request arrives. Returns headers to forward upstream."""
        if not self.enabled:
            return {}
        from opentelemetry import trace

        parent = None
        if traceparent:
            parent = self._propagator.extract({"traceparent": traceparent})
        span = self._tracer(service).start_span(f"chat {record.model or 'unknown'}", kind=trace.SpanKind.CLIENT,
                                                context=parent)
        record.span = span
        record.trace_id = format(span.get_span_context().trace_id, "032x")
        record.span_id = format(span.get_span_context().span_id, "016x")
        carrier: dict[str, str] = {}
        self._propagator.inject(carrier, context=trace.set_span_in_context(span))
        return carrier

    def finish(self, record: "Record", row, service: str) -> None:
        """Complete the span with the outcome once the interaction is recorded. Never raises."""
        if not self.enabled:
            return
        try:
            self._finish(record, row, service)
        except Exception as exc:
            with self.stats.lock:
                self.stats.failed += 1
                self.stats.last_error = f"{type(exc).__name__}: {exc}"[:300]
            log.warning("could not build span for %s: %s", record.id, exc)

    def _finish(self, record: "Record", row, service: str) -> None:
        from opentelemetry import trace
        from opentelemetry.trace import Status, StatusCode

        start_ns = int(record.ts.timestamp() * 1e9)
        span = record.span
        if span is None:   # connector imports and demo data: span created after the fact
            span = self._tracer(service).start_span(f"chat {record.model or 'unknown'}", kind=trace.SpanKind.CLIENT,
                                                    start_time=start_ns)
            record.trace_id = format(span.get_span_context().trace_id, "032x")
            record.span_id = format(span.get_span_context().span_id, "016x")
        row.trace_id, row.span_id = record.trace_id, record.span_id

        provider = record.provider or ("microsoft" if record.source == "m365_copilot" else "unknown")
        attrs = {
            "gen_ai.operation.name": "chat",
            "gen_ai.system": provider,
            "gen_ai.provider.name": provider,
            "gen_ai.request.model": record.model or "unknown",
            "gen_ai.response.model": row.model or record.model or "unknown",
            "gen_ai.usage.input_tokens": int(row.input_tokens or 0),
            "gen_ai.usage.output_tokens": int(row.output_tokens or 0),
            "gen_ai.usage.total_tokens": int((row.input_tokens or 0) + (row.output_tokens or 0)),
            "gen_ai.usage.cost": float(row.cost_usd or 0.0),
            "gen_ai.request.is_stream": bool(record.stream),
            "conformance.request_id": record.id,
            "conformance.source": record.source,
            "conformance.tool": record.app_name,
            "conformance.action": row.action,
            "conformance.policy": record.policy.name,
            "conformance.policy_mode": record.policy.mode,
            "conformance.findings": int(row.finding_count),
            "conformance.findings_new": int(row.new_finding_count),
            "conformance.severity": int(row.severity),
            "conformance.overhead_ms": float(row.overhead_ms or 0.0),
            "conformance.url": f"{settings.dashboard_url}/activity?id={record.id}",
        }
        if row.would_action:
            attrs["conformance.would_action"] = row.would_action
        if getattr(row, "route_mode", None):   # routed requests only; the routing package is loaded then
            from .routing.telemetry import span_attributes
            attrs.update(span_attributes(row))
        if row.categories:
            attrs["conformance.categories"] = row.categories.split(",")
        if record.host_app:
            attrs["conformance.host_app"] = record.host_app
        if row.upstream_status:
            attrs["http.response.status_code"] = int(row.upstream_status)
        if settings.otel_export_user == "email" and record.user_label:
            attrs["gen_ai.user.name"] = record.user_label
        elif settings.otel_export_user == "id" and record.user_id:
            attrs["gen_ai.user.name"] = record.user_id
        if settings.otel_export_content == "redacted":
            if row.prompt_text:
                attrs["gen_ai.input.messages"] = json.dumps(
                    [{"role": "user", "parts": [{"type": "text", "content": row.prompt_text}]}], ensure_ascii=False)
            if row.response_text:
                attrs["gen_ai.output.messages"] = json.dumps(
                    [{"role": "assistant", "parts": [{"type": "text", "content": row.response_text}]}],
                    ensure_ascii=False)
        span.set_attributes(attrs)
        if row.action == "blocked":
            span.add_event("conformance.blocked", {"conformance.reason": row.categories or "policy"})
        if row.action == "error" or (row.upstream_status and row.upstream_status >= 400):
            span.set_status(Status(StatusCode.ERROR, row.error or f"upstream returned HTTP {row.upstream_status}"))
        else:
            span.set_status(Status(StatusCode.OK))
        end_ns = start_ns + int(max(row.latency_ms or 0.0, 0.1) * 1e6) if record.span is None else None
        span.end(end_time=end_ns)

    @staticmethod
    def trace_url(trace_id: str | None, span_id: str | None) -> str | None:
        """Deep link to the trace in OpenLIT, when OPENLIT_URL is configured."""
        if not (settings.openlit_url and trace_id and span_id):
            return None
        return f"{settings.openlit_url}/telemetry/traces/{span_id}?traceId={trace_id}"

    def status(self) -> dict:
        backlog = sum(len(b) for b in getattr(self, "_backlogs", []))
        with self.stats.lock:
            return {"enabled": self.enabled, "endpoint": settings.otel_endpoint, "exported": self.stats.exported,
                    "failed": self.stats.failed, "queued": backlog, "last_error": self.stats.last_error,
                    "content": settings.otel_export_content, "user": settings.otel_export_user,
                    "openlit_url": settings.openlit_url}

    def shutdown(self) -> None:
        for provider in list(self._providers.values()):
            try:
                provider.shutdown()
            except Exception:
                pass


telemetry = Telemetry()
