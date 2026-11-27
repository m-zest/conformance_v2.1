"""The governed request path: identify, scan, decide, sign, forward, record."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections import defaultdict

import anyio
import httpx
from fastapi import Request
from fastapi.responses import Response, StreamingResponse

from ..config import settings
from ..detection.engine import Redactor, engine
from ..detection.model import entity_label
from ..policy import apply_policy, policies
from ..recorder import Record, latest_turn, recorder
from ..signing import TOKEN_HEADER, signer
from ..telemetry import telemetry
from .adapters import ADAPTERS, Adapter
from .identity import AuthError, directory

log = logging.getLogger("conformance.gateway")

_DROP_HEADERS = {"content-length", "transfer-encoding", "connection", "content-encoding", "keep-alive", "server",
                 "date"}


def _reason_text(reasons: list[str]) -> str:
    return ", ".join(entity_label(r) for r in reasons[:4]) or "restricted content"


def _plan_route(policy, adapter: Adapter, body: dict, findings: list):
    """Routing decision for this request, or None. Called only when routing is enabled."""
    from ..routing.router import router   # not imported at all while ROUTING_ENABLED is false
    return router.plan(policy=policy, protocol=adapter.protocol, body=body, findings=findings)


class Gateway:
    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(settings.upstream_timeout, connect=10.0),
                limits=httpx.Limits(max_connections=200, max_keepalive_connections=50))
        return self._client

    @client.setter
    def client(self, value: httpx.AsyncClient) -> None:
        self._client = value

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def handle(self, request: Request, protocol: str) -> Response:
        started = time.perf_counter()
        adapter = ADAPTERS[protocol]
        try:
            caller = await directory.identify(request)
        except AuthError as exc:
            return adapter.error(exc.status, "authentication_error", str(exc))

        raw = await request.body()
        if len(raw) > settings.max_body_bytes:
            return adapter.error(413, "invalid_request_error", "Request body is larger than the gateway accepts.")
        try:
            body = json.loads(raw)
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return adapter.error(400, "invalid_request_error", "Request body must be a JSON object.")

        user = await directory.resolve_user(caller, request, adapter.user_hint(body))
        policy = await policies.for_app(caller.app.id)
        segments = adapter.segments(body)
        detected, truncated = await engine.scan_segments(segments, policy.custom_terms)

        guard_task = None
        if engine.guard.enabled and policy.rules.get("content_safety") != "allow":
            last_index, last_user = next(((i, s.text) for i, s in reversed(list(enumerate(segments)))
                                          if s.role == "user" and s.text.strip()), (0, ""))
            if last_user and engine.guard.inline:
                for f in await engine.guard.classify(last_user):
                    f.segment = last_index
                    detected.append(f)
            elif last_user:
                guard_task = asyncio.create_task(engine.guard.classify(last_user))

        findings, decision = apply_policy(policy, detected)
        record = Record(user_id=user.id, user_label=user.label, app_id=caller.app.id, app_name=caller.app.name,
                        policy=policy, protocol=adapter.protocol, provider=adapter.provider,
                        model=str(body.get("model") or ""), stream=bool(body.get("stream")), segments=segments,
                        findings=findings, guard_task=guard_task, app_slug=caller.app.slug)
        trace_headers = telemetry.start(record, caller.app.slug, request.headers.get("traceparent"))
        if truncated:
            record.error = "request exceeded MAX_SCAN_CHARS, older content was not scanned"
        if decision.would != "allow" and decision.enforced == "allow":
            record.would_action = decision.would
        # Chat clients resend the whole conversation. These two headers count only the latest turn,
        # so a client can tell the user what was found in the message they just sent.
        latest = {i for i, _ in latest_turn(segments)}
        info = {"x-conformance-request-id": record.id, "x-conformance-findings": str(len(findings)),
                "x-conformance-findings-latest": str(sum(1 for f in findings if f.segment in latest)),
                "x-conformance-masked-latest": str(sum(1 for f in findings if f.segment in latest and f.action == "mask")),
                "x-conformance-policy-mode": policy.mode}
        if record.trace_id:
            info["x-conformance-trace-id"] = record.trace_id

        if decision.enforced == "block":
            record.action = "blocked"
            record.forwarded_sha256 = hashlib.sha256(raw).hexdigest()
            record.overhead_ms = record.latency_ms = (time.perf_counter() - started) * 1000
            recorder.submit(record)
            message = (f"This request was blocked by the AI usage policy \"{policy.name}\" because it contains "
                       f"{_reason_text(decision.reasons)}. Remove that content and try again. "
                       f"Reference: {record.id}")
            return adapter.error(403, "policy_violation", message, {**info, "x-conformance-action": "blocked"})

        payload = raw
        if decision.enforced == "mask":
            redactor = Redactor()
            by_segment = defaultdict(list)
            for f in findings:
                if f.action == "mask":
                    by_segment[f.segment].append(f)
            for index, items in by_segment.items():
                seg = segments[index]
                if seg.setter is not None:
                    seg.setter(redactor.apply(seg.text, items))
            payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
            record.action = "masked"
        info["x-conformance-action"] = record.action

        # Routing (docs/ROUTING.md): after masking, so it never sees a removed value. Off by default.
        route = _plan_route(policy, adapter, body, findings) if settings.routing_enabled and policy.routing else None
        url = None
        if route is not None:
            record.route = route
            info.update(route.response_headers())
        if route is not None and route.enforced:
            body["model"] = route.alias
            payload = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
            headers = route.upstream_headers(adapter.protocol, request.headers)
            url = route.upstream_url(adapter.protocol)
        else:
            headers = adapter.upstream_headers(request)
        headers.update(trace_headers)
        if settings.signing_enabled:
            headers[TOKEN_HEADER] = signer.issue(
                request_id=record.id, subject=user.id, app=caller.app.slug, policy_id=policy.id,
                policy_version=policy.version, mode=policy.mode, decision=record.action, body=payload,
                extra=route.token_claims() if route is not None else None)
            record.token_jti = record.id
        record.forwarded_sha256 = hashlib.sha256(payload).hexdigest()
        record.overhead_ms = (time.perf_counter() - started) * 1000
        return await self._forward(request, adapter, record, payload, headers, info, started, url)

    async def _forward(self, request: Request, adapter: Adapter, record: Record, payload: bytes, headers: dict,
                       info: dict, started: float, url: str | None = None) -> Response:
        upstream_started = time.perf_counter()
        routed = record.route is not None and record.route.enforced
        try:
            upstream_request = self.client.build_request("POST", url or adapter.upstream_url(), content=payload,
                                                         headers=headers, params=dict(request.query_params))
            resp = await self.client.send(upstream_request, stream=True)
        except httpx.HTTPError as exc:
            record.action = "error"
            record.error = f"upstream unreachable: {type(exc).__name__}"
            record.upstream_ms = (time.perf_counter() - upstream_started) * 1000
            record.latency_ms = (time.perf_counter() - started) * 1000
            recorder.submit(record)
            log.warning("upstream call failed for %s: %r", record.id, exc)
            return adapter.error(502, "api_error", "The gateway could not reach the model provider.", info)

        out_headers = {k: v for k, v in resp.headers.items() if k.lower() not in _DROP_HEADERS}
        if routed:   # LiteLLM's own headers name internal hosts and spend; the client gets the route headers
            record.route.observe_response(resp.headers)
            out_headers = {k: v for k, v in out_headers.items() if not k.lower().startswith("x-litellm-")}
        out_headers.update(info)
        record.upstream_status = resp.status_code
        streaming = (record.stream and resp.status_code == 200
                     and "text/event-stream" in resp.headers.get("content-type", ""))

        if not streaming:
            try:
                content = await resp.aread()
            finally:
                await resp.aclose()
            record.upstream_ms = (time.perf_counter() - upstream_started) * 1000
            record.latency_ms = (time.perf_counter() - started) * 1000
            if resp.status_code == 200:
                try:
                    data = json.loads(content)
                    record.response_text, record.input_tokens, record.output_tokens = adapter.parse_response(data)
                    record.model = data.get("model") or record.model
                except (ValueError, AttributeError, TypeError):
                    pass
                if routed and record.route.answered_model:
                    record.model = record.route.answered_model   # LiteLLM answers with the alias
            else:
                record.error = f"upstream returned HTTP {resp.status_code}"
            recorder.submit(record)
            return Response(content, status_code=resp.status_code, headers=out_headers)

        parser = adapter.stream_parser()

        async def relay():
            try:
                async for chunk in resp.aiter_bytes():
                    parser.feed(chunk)
                    yield chunk
            except httpx.HTTPError as exc:
                record.error = f"stream interrupted: {type(exc).__name__}"
            finally:
                with anyio.CancelScope(shield=True):
                    await resp.aclose()
                record.response_text = parser.text
                record.input_tokens, record.output_tokens = parser.input_tokens, parser.output_tokens
                record.model = parser.model or record.model
                if routed and record.route.answered_model:
                    record.model = record.route.answered_model
                record.upstream_ms = (time.perf_counter() - upstream_started) * 1000
                record.latency_ms = (time.perf_counter() - started) * 1000
                recorder.submit(record)

        return StreamingResponse(relay(), status_code=200, headers=out_headers)

    async def passthrough(self, request: Request, protocol: str, url: str) -> Response:
        """Authenticated relay for auxiliary endpoints that generate no content (model list, token counting)."""
        adapter = ADAPTERS[protocol]
        try:
            caller = await directory.identify(request)
        except AuthError as exc:
            return adapter.error(exc.status, "authentication_error", str(exc))
        raw = await request.body()
        headers = adapter.upstream_headers(request)
        if settings.signing_enabled:
            subject = caller.user.id if caller.user else caller.app.slug
            headers[TOKEN_HEADER] = signer.issue(request_id=hashlib.sha256(raw + url.encode()).hexdigest()[:20],
                                                 subject=subject, app=caller.app.slug, policy_id="none",
                                                 policy_version=0, mode="passthrough", decision="allowed", body=raw)
        try:
            resp = await self.client.request(request.method, url, content=raw or None, headers=headers,
                                             params=dict(request.query_params))
        except httpx.HTTPError:
            return adapter.error(502, "api_error", "The gateway could not reach the model provider.")
        out_headers = {k: v for k, v in resp.headers.items() if k.lower() not in _DROP_HEADERS}
        return Response(resp.content, status_code=resp.status_code, headers=out_headers)


gateway = Gateway()
