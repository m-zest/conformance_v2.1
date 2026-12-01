"""The routing block of a policy: defaults, parsing and validation.

Stored as JSON in policies.routing. A missing block, or mode "off", means the policy does not route.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .tiers import TIER_NAMES, TierSet

MODES = ("off", "shadow", "enforce")
DEFAULT_TIERS: dict[str, str] = {name: f"tier-{name}" for name in TIER_NAMES}
# Findings in these categories keep the request on the local tier when data_residency is on.
DEFAULT_RESIDENCY_CATEGORIES = ("secret.credential", "pii.financial", "pii.identity", "pii.health", "confidential")
MAX_ESCALATIONS = 3


class RoutingPolicyError(ValueError):
    """The routing block is not valid."""


@dataclass(frozen=True)
class RoutingPolicy:
    mode: str = "off"
    tau: float = 0.85
    allow_pinning: bool = False
    pinnable_models: tuple[str, ...] = ()
    data_residency: bool = False   # optional rule, off unless a policy turns it on
    residency_categories: tuple[str, ...] = DEFAULT_RESIDENCY_CATEGORIES
    cascade: bool = False
    max_escalations: int = 2
    monthly_budget_usd: float | None = None
    tiers: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_TIERS))

    @property
    def active(self) -> bool:
        return self.mode != "off"

    def to_dict(self) -> dict[str, Any]:
        return {"mode": self.mode, "tau": self.tau, "allow_pinning": self.allow_pinning,
                "pinnable_models": list(self.pinnable_models), "data_residency": self.data_residency,
                "residency_categories": list(self.residency_categories), "cascade": self.cascade,
                "max_escalations": self.max_escalations, "monthly_budget_usd": self.monthly_budget_usd,
                "tiers": dict(self.tiers)}


def _bool(block: Mapping[str, Any], key: str, default: bool) -> bool:
    value = block.get(key, default)
    if not isinstance(value, bool):
        raise RoutingPolicyError(f"{key} must be true or false")
    return value


def _strings(block: Mapping[str, Any], key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = block.get(key, list(default))
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise RoutingPolicyError(f"{key} must be a list of names")
    return tuple(dict.fromkeys(v.strip() for v in value))


# Class names before the rename to OTP's light/medium/heavy (December 2026). Stored policies that still
# use them are read with the new names, so an upgrade does not break routing.
_LEGACY_TIERS = {"small": "light", "large": "heavy"}
_LEGACY_GROUPS = {"tier-small": "tier-light", "tier-large": "tier-heavy"}


def _upgrade_legacy(block: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(block)
    tiers = out.get("tiers")
    if isinstance(tiers, Mapping):
        out["tiers"] = {_LEGACY_TIERS.get(k, k): _LEGACY_GROUPS.get(v, v) if isinstance(v, str) else v
                        for k, v in tiers.items()}
    pins = out.get("pinnable_models")
    if isinstance(pins, list):
        out["pinnable_models"] = [_LEGACY_GROUPS.get(v, v) if isinstance(v, str) else v for v in pins]
    return out


def parse_routing(block: Any) -> RoutingPolicy:
    """Parse a stored or submitted routing block. None means routing off."""
    if block is None:
        return RoutingPolicy()
    if not isinstance(block, Mapping):
        raise RoutingPolicyError("the routing block must be an object")
    block = _upgrade_legacy(block)
    unknown = set(block) - set(RoutingPolicy().to_dict())
    if unknown:
        raise RoutingPolicyError(f"unknown routing setting: {', '.join(sorted(unknown))}")
    mode = block.get("mode", "off")
    if mode not in MODES:
        raise RoutingPolicyError("mode must be off, shadow or enforce")
    tau = block.get("tau", 0.85)
    if isinstance(tau, bool) or not isinstance(tau, (int, float)) or not 0.0 < float(tau) <= 1.0:
        raise RoutingPolicyError("tau must be a number above 0 and at most 1")
    escalations = block.get("max_escalations", 2)
    if isinstance(escalations, bool) or not isinstance(escalations, int) or not 0 <= escalations <= MAX_ESCALATIONS:
        raise RoutingPolicyError(f"max_escalations must be a whole number from 0 to {MAX_ESCALATIONS}")
    budget = block.get("monthly_budget_usd")
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget < 0):
        raise RoutingPolicyError("monthly_budget_usd must be empty or a number of USD, zero or more")
    tiers_value = block.get("tiers", DEFAULT_TIERS)
    if not isinstance(tiers_value, Mapping) or set(tiers_value) - set(TIER_NAMES) or not all(
            isinstance(v, str) and v for v in tiers_value.values()):
        raise RoutingPolicyError(f"tiers maps {', '.join(TIER_NAMES)} to LiteLLM model groups")
    return RoutingPolicy(
        mode=mode, tau=float(tau), allow_pinning=_bool(block, "allow_pinning", False),
        pinnable_models=_strings(block, "pinnable_models", ()),
        data_residency=_bool(block, "data_residency", False),
        residency_categories=_strings(block, "residency_categories", DEFAULT_RESIDENCY_CATEGORIES),
        cascade=_bool(block, "cascade", False), max_escalations=escalations,
        monthly_budget_usd=None if budget is None else float(budget),
        tiers={**DEFAULT_TIERS, **dict(tiers_value)})


def validate_against(policy: RoutingPolicy, tiers: TierSet, categories: set[str] | None = None) -> None:
    """Check that the block fits the tiers LiteLLM serves. Raises RoutingPolicyError."""
    for name, alias in policy.tiers.items():
        group = tiers.group(alias)
        if name == "local" and group is None:
            if policy.active and policy.data_residency:
                raise RoutingPolicyError(f"data residency needs a local tier, and LiteLLM has no group {alias}")
            continue
        if group is None:
            raise RoutingPolicyError(f"LiteLLM has no model group {alias} for the {name} tier")
        if group.tier != name:
            raise RoutingPolicyError(f"{alias} is configured in LiteLLM as the {group.tier or 'untiered'} group, "
                                     f"not the {name} tier")
    for model in policy.pinnable_models:
        if tiers.group(model) is None:
            raise RoutingPolicyError(f"pinnable model {model} is not a LiteLLM model group")
    if categories is not None:
        unknown = set(policy.residency_categories) - categories
        if unknown:
            raise RoutingPolicyError(f"unknown residency category: {', '.join(sorted(unknown))}")
