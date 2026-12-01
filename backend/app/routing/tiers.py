"""Model tiers, read from the LiteLLM configuration.

The LiteLLM configuration is the single source of truth for which model serves a tier and what it
costs. A model group is a tier when its model_info carries conformance_tier. Other groups (for
example evaluation comparisons) are kept as plain groups, so they can be priced and pinned.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

TIER_NAMES = ("light", "medium", "heavy", "local")
QUALITY_TIERS = ("light", "medium", "heavy")
ROLES = ("quality", "residency")
_MILLION = 1_000_000


class TierConfigError(ValueError):
    """The LiteLLM configuration does not describe a usable set of tiers."""


@dataclass(frozen=True)
class Group:
    """One LiteLLM model group, with its price in USD per million tokens."""

    alias: str
    model: str
    input_per_mtok: float
    output_per_mtok: float
    tier: str | None = None
    role: str | None = None
    price_source: str = ""
    price_confirmed: bool = False

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return round((input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / _MILLION, 8)

    def public(self) -> dict[str, Any]:
        return {"alias": self.alias, "model": self.model, "tier": self.tier, "role": self.role,
                "input_per_mtok": self.input_per_mtok, "output_per_mtok": self.output_per_mtok,
                "price_source": self.price_source, "price_confirmed": self.price_confirmed}


@dataclass(frozen=True)
class TierSet:
    groups: Mapping[str, Group]
    source: str = ""
    digest: str = ""

    @property
    def tiers(self) -> dict[str, Group]:
        return {g.tier: g for g in self.groups.values() if g.tier is not None}

    def tier(self, name: str) -> Group | None:
        return self.tiers.get(name)

    def group(self, alias: str) -> Group | None:
        return self.groups.get(alias)

    def tier_of(self, alias: str) -> str | None:
        group = self.groups.get(alias)
        return group.tier if group else None

    def public(self) -> dict[str, Any]:
        order = {name: i for i, name in enumerate(TIER_NAMES)}
        tiers = sorted(self.tiers.values(), key=lambda g: order[g.tier or ""])
        return {"source": self.source, "digest": self.digest, "tiers": [g.public() for g in tiers],
                "other_groups": [g.public() for g in self.groups.values() if g.tier is None]}


def _price(info: Mapping[str, Any], key: str, alias: str) -> float:
    value = info.get(key, 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise TierConfigError(f"{alias}: {key} must be a number of USD per token, zero or more")
    return float(value) * _MILLION


def parse_tiers(doc: Any, *, source: str = "", digest: str = "") -> TierSet:
    if not isinstance(doc, Mapping) or not isinstance(doc.get("model_list"), list):
        raise TierConfigError("the LiteLLM configuration has no model_list")
    groups: dict[str, Group] = {}
    for entry in doc["model_list"]:
        if not isinstance(entry, Mapping):
            raise TierConfigError("every model_list entry must be a mapping")
        alias = entry.get("model_name")
        params = {} if entry.get("litellm_params") is None else entry["litellm_params"]
        info = {} if entry.get("model_info") is None else entry["model_info"]
        if not isinstance(alias, str) or not alias:
            raise TierConfigError("every model_list entry needs a model_name")
        if not isinstance(params, Mapping) or not isinstance(info, Mapping):
            raise TierConfigError(f"{alias}: litellm_params and model_info must be mappings")
        tier = info.get("conformance_tier")
        if tier is not None and tier not in TIER_NAMES:
            raise TierConfigError(f"{alias}: conformance_tier must be one of {', '.join(TIER_NAMES)}")
        role = info.get("conformance_role", ("residency" if tier == "local" else "quality") if tier else None)
        if tier is not None and role not in ROLES:
            raise TierConfigError(f"{alias}: conformance_role must be quality or residency")
        if (tier == "local") != (role == "residency"):
            raise TierConfigError(f"{alias}: the local tier, and only the local tier, has the residency role")
        group = Group(alias=alias, model=str(params.get("model") or ""),
                      input_per_mtok=_price(info, "input_cost_per_token", alias),
                      output_per_mtok=_price(info, "output_cost_per_token", alias),
                      tier=tier, role=role, price_source=str(info.get("conformance_price_source") or ""),
                      price_confirmed=info.get("conformance_price_confirmed") is True)
        known = groups.get(alias)
        if known is not None:   # several deployments behind one group: they must agree on tier and price
            if (known.tier, known.input_per_mtok, known.output_per_mtok) != (
                    group.tier, group.input_per_mtok, group.output_per_mtok):
                raise TierConfigError(f"{alias}: deployments of one group must share tier and price")
            continue
        groups[alias] = group
    seen: dict[str, str] = {}
    for group in groups.values():
        if group.tier is None:
            continue
        if group.tier in seen:
            raise TierConfigError(f"tier {group.tier} is served by both {seen[group.tier]} and {group.alias}")
        seen[group.tier] = group.alias
    missing = [name for name in QUALITY_TIERS if name not in seen]
    if missing:
        raise TierConfigError(f"the LiteLLM configuration has no {', '.join(missing)} tier")
    return TierSet(groups=groups, source=source, digest=digest)


def load_tiers(path: str | Path) -> TierSet:
    file = Path(path)
    try:
        raw = file.read_bytes()
    except OSError as exc:
        raise TierConfigError(f"cannot read {file}: {exc.strerror or exc}") from exc
    try:
        doc = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        raise TierConfigError(f"{file} is not valid YAML: {exc}") from exc
    return parse_tiers(doc, source=str(file), digest=hashlib.sha256(raw).hexdigest())
