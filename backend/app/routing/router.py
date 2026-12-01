"""The routing decision for one request.

plan() applies the hard rules first (data residency, pinning), then the classifier and the decision
rule. Until a classifier model is installed (phase 4), a request that no hard rule decides goes to
the heavy tier with reason "fallback", so quality never drops because a model is missing.
"""
from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..config import settings
from .policy import RoutingPolicy, RoutingPolicyError, parse_routing
from .tiers import Group, TierConfigError, TierSet, load_tiers

log = logging.getLogger("conformance.routing")

UPSTREAM_PATHS = {"openai.chat": "/v1/chat/completions", "openai.responses": "/v1/responses",
                  "anthropic.messages": "/v1/messages"}
REASONS = ("data_residency", "pinned", "budget", "classifier", "fallback")


class PolicyLike(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def version(self) -> int: ...
    @property
    def routing(self) -> dict[str, Any] | None: ...


class FindingLike(Protocol):
    @property
    def category(self) -> str: ...


@dataclass
class RouteDecision:
    """What the router decided for one request, and what happened to it."""

    mode: str
    tier: str | None
    alias: str
    reason: str
    tau: float
    requested_model: str
    tiers: TierSet = field(repr=False)
    detail: str = ""
    p_success: float | None = None
    route_ms: float = 0.0
    escalations: int = 0
    answered_alias: str | None = None
    answered_model: str | None = None

    @property
    def enforced(self) -> bool:
        return self.mode == "enforce"

    def upstream_url(self, protocol: str) -> str:
        return f"{settings.routing_upstream_url}{UPSTREAM_PATHS[protocol]}"

    def upstream_headers(self, protocol: str, incoming: Mapping[str, str]) -> dict[str, str]:
        headers = {"content-type": "application/json", "accept-encoding": "identity",
                   "authorization": f"Bearer {settings.routing_upstream_key}"}
        if protocol == "anthropic.messages":
            headers["anthropic-version"] = incoming.get("anthropic-version", "2023-06-01")
        if "accept" in incoming:
            headers["accept"] = incoming["accept"]
        return headers

    def observe_response(self, headers: Mapping[str, str]) -> None:
        """Record which LiteLLM group and model answered (a fallback can move a request up a tier)."""
        group = headers.get("x-litellm-model-group")
        model = headers.get("x-litellm-model-name")
        if group:
            self.answered_alias = group
        if model:
            self.answered_model = model

    def response_headers(self) -> dict[str, str]:
        out = {"x-conformance-route-mode": self.mode, "x-conformance-route-reason": self.reason,
               "x-conformance-route-tier": self.tier or "pinned"}
        if self.p_success is not None:
            out["x-conformance-route-p-success"] = f"{self.p_success:.3f}"
        return out

    def token_claims(self) -> dict[str, Any]:
        return {"route": {"mode": self.mode, "tier": self.tier, "alias": self.alias, "reason": self.reason}}

    def columns(self, input_tokens: int, output_tokens: int) -> dict[str, Any]:
        """Values for the route_* columns of the request record."""
        chosen = self.tiers.group(self.alias)
        answered = self.tiers.group(self.answered_alias) if self.answered_alias else None
        heavy = self.tiers.tier("heavy")
        baseline = heavy.cost(input_tokens, output_tokens) if heavy else None
        if self.enforced:
            priced: Group | None = answered or chosen
            cost = priced.cost(input_tokens, output_tokens) if priced else None
            saved = round(baseline - cost, 8) if baseline is not None and cost is not None else None
        else:   # shadow: what the chosen tier would have cost on the same token counts; nothing is saved
            cost = chosen.cost(input_tokens, output_tokens) if chosen else None
            saved = None
        return {"route_mode": self.mode, "route_tier": self.tier, "route_alias": self.alias,
                "route_reason": self.reason, "route_p_success": self.p_success, "route_tau": self.tau,
                "route_escalations": self.escalations, "route_requested_model": self.requested_model[:120],
                "route_answered_tier": self.tiers.tier_of(self.answered_alias) if self.answered_alias else None,
                "route_cost_usd": cost, "route_baseline_cost_usd": baseline, "route_saved_usd": saved,
                "route_ms": round(self.route_ms, 3)}


class Router:
    def __init__(self, tiers_file: str | None = None) -> None:
        self._tiers_file = tiers_file
        self._tiers: TierSet | None = None
        self._tiers_error: str | None = None
        self._policies: dict[tuple[str, int], RoutingPolicy | None] = {}

    def reset(self) -> None:
        self._tiers, self._tiers_error = None, None
        self._policies.clear()

    def tiers(self) -> TierSet:
        """The tier set, loaded once. Raises TierConfigError when the configuration is unusable."""
        if self._tiers is None:
            path = self._tiers_file or settings.routing_tiers_file
            try:
                self._tiers = load_tiers(path)
            except TierConfigError as exc:
                if self._tiers_error != str(exc):
                    log.error("routing is unavailable: %s", exc)
                    self._tiers_error = str(exc)
                raise
        return self._tiers

    def status(self) -> dict[str, Any]:
        try:
            return {"enabled": True, "ok": True, "error": None, **self.tiers().public(),
                    "classifier": None, "upstream": settings.routing_upstream_url}
        except TierConfigError as exc:
            return {"enabled": True, "ok": False, "error": str(exc), "tiers": [], "classifier": None,
                    "upstream": settings.routing_upstream_url}

    def policy(self, policy: PolicyLike) -> RoutingPolicy | None:
        key = (policy.id, policy.version)
        if key not in self._policies:
            try:
                self._policies[key] = parse_routing(policy.routing)
            except RoutingPolicyError as exc:
                log.error("routing block of policy %s is invalid, routing is off for it: %s", policy.id, exc)
                self._policies[key] = None
        return self._policies[key]

    def plan(self, *, policy: PolicyLike, protocol: str, body: Mapping[str, Any],
             findings: Sequence[FindingLike]) -> RouteDecision | None:
        """Decide the route, or None when this request is not routed. Never raises."""
        started = time.perf_counter()
        try:
            decision = self._plan(policy, protocol, body, findings)
        except TierConfigError:
            return None
        except Exception:   # routing must never break the request path
            log.exception("routing failed for policy %s, the request is forwarded without routing", policy.id)
            return None
        if decision is not None:
            decision.route_ms = (time.perf_counter() - started) * 1000
        return decision

    def _plan(self, policy: PolicyLike, protocol: str, body: Mapping[str, Any],
              findings: Sequence[FindingLike]) -> RouteDecision | None:
        rules = self.policy(policy)
        if rules is None or not rules.active or protocol not in UPSTREAM_PATHS:
            return None
        tiers = self.tiers()
        requested = str(body.get("model") or "")

        def decide(tier: str | None, alias: str, reason: str, detail: str) -> RouteDecision:
            return RouteDecision(mode=rules.mode, tier=tier, alias=alias, reason=reason, tau=rules.tau,
                                 requested_model=requested, tiers=tiers, detail=detail)

        # 1. Data residency: sensitive content stays on the local tier, and is never sent to a cloud tier.
        if rules.data_residency:
            hits = sorted({f.category for f in findings if f.category in rules.residency_categories})
            if hits:
                local = rules.tiers.get("local", "")
                if tiers.group(local) is None or tiers.tier_of(local) != "local":
                    log.error("policy %s needs the local tier for data residency, but LiteLLM has no %s; "
                              "the request is forwarded without routing", policy.id, local)
                    return None
                return decide("local", local, "data_residency", ", ".join(hits))

        # 2. Pinning: the client asked for a tier alias or an allowed model group by name.
        if rules.allow_pinning and requested:
            if requested in rules.tiers.values() and tiers.group(requested) is not None:
                return decide(tiers.tier_of(requested), requested, "pinned", f"the client asked for {requested}")
            if requested in rules.pinnable_models and tiers.group(requested) is not None:
                return decide(tiers.tier_of(requested), requested, "pinned", f"the client asked for {requested}")

        # 3. Budget and 4. classifier: phase 4. Without a classifier the heavy tier keeps quality.
        heavy = rules.tiers["heavy"]
        return decide("heavy", heavy, "fallback", "no classifier model is installed")


router = Router()
