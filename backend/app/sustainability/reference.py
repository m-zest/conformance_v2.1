"""The data bundled with Conformance: yearly grid factors, cloud regions and open-weight model sizes."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DATA = Path(__file__).resolve().parent / "data"
EU_AVERAGE = "EU27"
WORLD = "WORLD"


@dataclass(frozen=True)
class YearlyFactor:
    zone: str
    gco2e_per_kwh: float
    year: int
    name: str
    source: str
    source_url: str


@dataclass(frozen=True)
class OpenModel:
    id: str
    match: tuple[str, ...]
    total: float
    active: float
    source: str
    source_text: str


def _read(name: str) -> dict[str, Any]:
    data = yaml.safe_load((DATA / name).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{name} must be a mapping")
    return data


@lru_cache(maxsize=1)
def grid_factors() -> dict[str, YearlyFactor]:
    data = _read("grid_factors.yaml")
    return {
        zone: YearlyFactor(zone=zone, gco2e_per_kwh=float(v["gco2e_per_kwh"]), year=int(v["year"]),
                           name=str(v.get("name", zone)), source=str(data["source"]),
                           source_url=str(data["source_url"]))
        for zone, v in (data.get("factors") or {}).items()
    }


@lru_cache(maxsize=1)
def regions() -> dict[str, dict[str, Any]]:
    return _read("regions.yaml")


def open_model_entry(raw: dict[str, Any]) -> OpenModel:
    for key in ("id", "match", "total", "active", "source"):
        if not raw.get(key):
            raise ValueError(f"model entry {raw.get('id', '?')} needs {key}")
    if not str(raw["source"]).startswith("https://"):
        raise ValueError(f"model entry {raw['id']}: source must be an https link")
    total, active = float(raw["total"]), float(raw["active"])
    if not 0 < active <= total:
        raise ValueError(f"model entry {raw['id']}: active parameters must be between 0 and the total")
    return OpenModel(id=str(raw["id"]), match=tuple(str(m).lower() for m in raw["match"]), total=total,
                     active=active, source=str(raw["source"]), source_text=str(raw.get("source_text", "")))


@lru_cache(maxsize=1)
def open_models() -> tuple[OpenModel, ...]:
    return tuple(open_model_entry(m) for m in _read("models.yaml").get("models") or [])
