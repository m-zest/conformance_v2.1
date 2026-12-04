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
        raise TypeError(f"{name} must be a mapping")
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


@lru_cache(maxsize=1)
def equivalents() -> dict[str, Any]:
    """Cited conversion factors for everyday comparisons (data/equivalents.yaml)."""
    return _read("equivalents.yaml")


def everyday(energy_kwh: tuple[float, float], co2e_kg: tuple[float, float], zone: str | None) -> dict[str, Any]:
    """Energy as days of one person's electricity demand, CO2e as km driven in a petrol car, with the factors."""
    data = equivalents()
    table = data["electricity_per_person"]["kwh_per_year"]
    area = zone if zone in table else "EU27"
    person = table[area]
    per_day = float(person["kwh"]) / 365
    car = data["car"]
    return {
        "person_days": {"min": energy_kwh[0] / per_day, "max": energy_kwh[1] / per_day,
                        "kwh_per_day": per_day, "area": area,
                        "area_name": {"EU27": "the EU", "WORLD": "the world"}.get(area, person["name"]), "year": person["year"],
                        "fallback": area != zone,
                        "label": data["electricity_per_person"]["label"],
                        "source": data["electricity_per_person"]["source"],
                        "source_url": data["electricity_per_person"]["source_url"]},
        "car_km": {"min": co2e_kg[0] * 1000 / float(car["gco2e_per_km"]), "max": co2e_kg[1] * 1000 / float(car["gco2e_per_km"]),
                   "gco2e_per_km": float(car["gco2e_per_km"]), "year": car["year"], "label": car["label"],
                   "note": car["note"], "source": car["source"], "source_url": car["source_url"]},
        "retrieved": str(data.get("retrieved")),
    }
