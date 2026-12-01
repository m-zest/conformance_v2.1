"""Model registry: which model serves each difficulty class, read from a per-installation file.

The router predicts a difficulty class (light, medium, heavy) with calibrated probabilities. The
registry turns a class into a model: the cheapest available model allowed for that class. `serves` says
which classes a model may take: one class means that class and every lighter one (a model trusted with
heavy work may also take light work); a list names the classes exactly. The installation decides this.
Models, capabilities and prices are configuration, so another organisation's
models plug in without code changes (deploy/registry/).

Prices are optional. A missing price is taken from the LiteLLM configuration when that has one,
labelled with its source. When some eligible model has no price at all, the declared `order` decides
(lower first), so a registry works before prices are known.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

CLASSES = ("light", "medium", "heavy")
RANK = {c: i for i, c in enumerate(CLASSES)}


class RegistryError(ValueError):
    """The registry file does not describe a usable set of models."""


@dataclass(frozen=True)
class ModelEntry:
    alias: str                       # LiteLLM model group
    name: str
    provider: str
    serves: str                      # highest difficulty class this model is trusted with
    classes: tuple[str, ...] = ()    # the classes it may take; from `serves` (a class or a list)
    input_per_mtok: float | None = None
    output_per_mtok: float | None = None
    price_source: str = ""
    context_tokens: int | None = None
    available: bool = True
    order: int = 100
    note: str = ""

    @property
    def allowed(self) -> tuple[str, ...]:
        return self.classes or tuple(c for c in CLASSES if RANK[c] <= RANK[self.serves])

    @property
    def priced(self) -> bool:
        return self.input_per_mtok is not None and self.output_per_mtok is not None

    def cost(self, input_tokens: int, output_tokens: int) -> float | None:
        if not self.priced:
            return None
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / 1_000_000  # type: ignore[operator]

    def public(self) -> dict[str, Any]:
        return {"alias": self.alias, "name": self.name, "provider": self.provider, "serves": self.serves, "classes": list(self.allowed),
                "input_per_mtok": self.input_per_mtok, "output_per_mtok": self.output_per_mtok,
                "price_source": self.price_source, "context_tokens": self.context_tokens,
                "available": self.available, "order": self.order, "note": self.note}


@dataclass(frozen=True)
class Choice:
    model: ModelEntry
    rule: str                        # price | order
    candidates: tuple[str, ...]


@dataclass(frozen=True)
class Registry:
    name: str
    models: tuple[ModelEntry, ...]
    reference_tokens: tuple[int, int] = (1500, 500)   # input, output: for comparing prices
    path: str = ""
    currency: str = "USD"                             # of every price in the file

    def eligible(self, difficulty: str) -> list[ModelEntry]:
        if difficulty not in RANK:
            raise RegistryError(f"unknown difficulty class {difficulty!r}")
        return [m for m in self.models if m.available and difficulty in m.allowed]

    def choose(self, difficulty: str) -> Choice:
        """The model for a predicted difficulty class."""
        models = self.eligible(difficulty)
        if not models:
            raise RegistryError(f"no available model serves {difficulty}")
        names = tuple(m.alias for m in models)
        if all(m.priced for m in models):
            inp, out = self.reference_tokens
            best = min(models, key=lambda m: (m.cost(inp, out), m.order, m.alias))
            return Choice(best, "price", names)
        return Choice(min(models, key=lambda m: (m.order, m.alias)), "order", names)

    def with_prices(self, prices: Mapping[str, tuple[float, float, str]]) -> Registry:
        """Fill missing prices from another source, for example the LiteLLM configuration."""
        filled = []
        for m in self.models:
            if not m.priced and m.alias in prices:
                inp, out, source = prices[m.alias]
                m = replace(m, input_per_mtok=inp, output_per_mtok=out, price_source=source)
            filled.append(m)
        return replace(self, models=tuple(filled))

    def missing_aliases(self, known: set[str]) -> list[str]:
        return [m.alias for m in self.models if m.available and m.alias not in known]

    def public(self) -> dict[str, Any]:
        return {"name": self.name, "path": self.path, "classes": list(CLASSES), "currency": self.currency,
                "models": [m.public() for m in self.models],
                "routes": {c: self.choose(c).model.alias for c in CLASSES}}


def _number(value: Any, field: str, where: str) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise RegistryError(f"{where}: {field} must be a number or empty") from exc
    if number < 0:
        raise RegistryError(f"{where}: {field} must not be negative")
    return number


def parse(raw: Any, path: str = "") -> Registry:
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise RegistryError(f"{path or 'registry'}: a registry is a mapping with version: 1")
    entries: list[ModelEntry] = []
    seen: set[str] = set()
    for i, item in enumerate(raw.get("models") or []):
        where = f"{path or 'registry'}: model {i + 1}"
        if not isinstance(item, dict) or not item.get("alias"):
            raise RegistryError(f"{where}: needs an alias (the LiteLLM model group)")
        alias = str(item["alias"])
        if alias in seen:
            raise RegistryError(f"{where}: alias {alias} appears twice")
        seen.add(alias)
        raw_serves = item.get("serves", "")
        listed = [str(x) for x in raw_serves] if isinstance(raw_serves, list) else [str(raw_serves)]
        if not listed or any(x not in RANK for x in listed):
            raise RegistryError(f"{where} ({alias}): serves must be one of {', '.join(CLASSES)}, or a list of them")
        serves = max(listed, key=lambda x: RANK[x])
        classes = tuple(c for c in CLASSES if c in listed) if isinstance(raw_serves, list) else tuple(
            c for c in CLASSES if RANK[c] <= RANK[serves])
        entries.append(ModelEntry(
            alias=alias, name=str(item.get("name") or alias), provider=str(item.get("provider") or ""),
            serves=serves, classes=classes, input_per_mtok=_number(item.get("input_per_mtok"), "input_per_mtok", where),
            output_per_mtok=_number(item.get("output_per_mtok"), "output_per_mtok", where),
            price_source=str(item.get("price_source") or ""),
            context_tokens=int(item["context_tokens"]) if item.get("context_tokens") else None,
            available=bool(item.get("available", True)), order=int(item.get("order", 100)),
            note=str(item.get("note") or "")))
    tokens = raw.get("reference_tokens") or {}
    registry = Registry(name=str(raw.get("name") or Path(path).stem or "registry"), models=tuple(entries),
                        reference_tokens=(int(tokens.get("input", 1500)), int(tokens.get("output", 500))),
                        path=path, currency=str(raw.get("currency") or "USD"))
    for difficulty in CLASSES:
        if not registry.eligible(difficulty):
            raise RegistryError(f"{path or 'registry'}: no available model serves {difficulty}")
    return registry


def load(path: str | Path) -> Registry:
    file = Path(path)
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RegistryError(f"cannot read the model registry {file}: {exc}") from exc
    return parse(raw, str(file))


def litellm_prices(tiers: Any) -> dict[str, tuple[float, float, str]]:
    """Prices of the LiteLLM model groups (a TierSet), for Registry.with_prices."""
    out: dict[str, tuple[float, float, str]] = {}
    for alias, group in tiers.groups.items():
        source = f"LiteLLM configuration ({group.price_source or 'model_info'})"
        out[alias] = (group.input_per_mtok, group.output_per_mtok, source)
    return out
