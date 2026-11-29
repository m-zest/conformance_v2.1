"""Model groups and prices from the LiteLLM configuration, the same file the gateway reads."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_MILLION = 1_000_000


@dataclass(frozen=True)
class GroupPrice:
    group: str
    model: str
    input_per_mtok: float
    output_per_mtok: float
    params: dict[str, Any]
    price_confirmed: bool
    price_source: str

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok + output_tokens * self.output_per_mtok) / _MILLION


def load_groups(path: str | Path) -> tuple[dict[str, GroupPrice], str]:
    """Groups by name, and the SHA-256 of the file."""
    raw = Path(path).read_bytes()
    doc = yaml.safe_load(raw) or {}
    groups: dict[str, GroupPrice] = {}
    for entry in doc.get("model_list") or []:
        name = entry.get("model_name")
        params = dict(entry.get("litellm_params") or {})
        info = entry.get("model_info") or {}
        if not name or name in groups:
            continue
        params.pop("api_key", None)
        groups[name] = GroupPrice(
            group=name,
            model=str(params.get("model", "")),
            input_per_mtok=float(info.get("input_cost_per_token") or 0) * _MILLION,
            output_per_mtok=float(info.get("output_cost_per_token") or 0) * _MILLION,
            params={k: v for k, v in params.items() if not str(v).startswith("os.environ/")},
            price_confirmed=info.get("conformance_price_confirmed") is True,
            price_source=str(info.get("conformance_price_source") or ""),
        )
    return groups, hashlib.sha256(raw).hexdigest()
