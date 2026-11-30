"""Grid emission factors: company-provided, hourly (Electricity Maps) or yearly (bundled), in that order.

All factors are location-based: the average intensity of the grid where the model runs. Market-based
figures (green-energy contracts, certificates) are not used.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from . import reference
from .profile import Profile
from .reference import EU_AVERAGE, WORLD

log = logging.getLogger("conformance.sustainability")

ELECTRICITYMAPS_URL = "https://api.electricitymap.org/v3/carbon-intensity/past"

# ISO 3166-1 alpha-3 to the alpha-2 zone codes Electricity Maps uses. Countries split into several grid
# zones there (for example Sweden, Norway, Denmark, Italy) can be mapped in the profile:
# grid: {electricitymaps_zones: {SWE: SE-SE3}}.
ALPHA2 = {
    "AUT": "AT", "BEL": "BE", "BGR": "BG", "HRV": "HR", "CYP": "CY", "CZE": "CZ", "DNK": "DK", "EST": "EE",
    "FIN": "FI", "FRA": "FR", "DEU": "DE", "GRC": "GR", "HUN": "HU", "IRL": "IE", "ITA": "IT", "LVA": "LV",
    "LTU": "LT", "LUX": "LU", "MLT": "MT", "NLD": "NL", "POL": "PL", "PRT": "PT", "ROU": "RO", "SVK": "SK",
    "SVN": "SI", "ESP": "ES", "SWE": "SE", "ISL": "IS", "LIE": "LI", "NOR": "NO", "GBR": "GB", "CHE": "CH",
    "USA": "US", "CAN": "CA", "JPN": "JP", "KOR": "KR", "IND": "IN", "AUS": "AU", "BRA": "BR", "SGP": "SG",
}


@dataclass(frozen=True)
class GridFactor:
    zone: str
    gco2e_per_kwh: float
    basis: str            # company_provided | hourly | yearly
    source: str
    year: int | None
    note: str
    time: str | None = None   # hour of an hourly factor (ISO 8601)

    @property
    def kg_per_kwh(self) -> float:
        return self.gco2e_per_kwh / 1000.0


def yearly(zone: str) -> GridFactor:
    """The bundled yearly factor; a zone without one gets the EU-27 average, labelled."""
    factors = reference.grid_factors()
    f = factors.get(zone)
    if f is not None:
        names = {EU_AVERAGE: "EU-27 average", WORLD: "World average"}
        return GridFactor(zone=zone, gco2e_per_kwh=f.gco2e_per_kwh, basis="yearly", source=f.source, year=f.year,
                          note=f"{names.get(zone, f.name)}, yearly average {f.year}")
    eu = factors[EU_AVERAGE]
    return GridFactor(zone=zone, gco2e_per_kwh=eu.gco2e_per_kwh, basis="yearly", source=eu.source, year=eu.year,
                      note=f"No yearly factor for {zone}: EU-27 average {eu.year} used")


class HourlyGrid:
    """Hourly carbon intensity from Electricity Maps, cached per zone and hour. Optional."""

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None, zones: dict[str, str] | None = None):
        self.api_key = api_key
        self.client = client
        self.zones = {**ALPHA2, **(zones or {})}
        self.cache: dict[tuple[str, str], float | None] = {}

    async def intensity(self, zone: str, when: datetime) -> tuple[float, str] | None:
        code = self.zones.get(zone)
        if not code:
            return None
        hour = when.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        if hour > datetime.now(UTC) - timedelta(minutes=5):
            hour -= timedelta(hours=1)   # the current hour is not final yet
        key = (code, hour.isoformat())
        if key not in self.cache:
            self.cache[key] = await self._fetch(code, hour)
        value = self.cache[key]
        return (value, hour.isoformat()) if value is not None else None

    async def _fetch(self, code: str, hour: datetime) -> float | None:
        client = self.client or httpx.AsyncClient(timeout=10)
        try:
            resp = await client.get(ELECTRICITYMAPS_URL, params={"zone": code, "datetime": hour.isoformat()},
                                    headers={"auth-token": self.api_key})
            if resp.status_code != 200:
                log.warning("Electricity Maps returned HTTP %s for %s", resp.status_code, code)
                return None
            value = resp.json().get("carbonIntensity")
            return float(value) if value is not None else None
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Electricity Maps request failed for %s: %s", code, exc)
            return None
        finally:
            if self.client is None:
                await client.aclose()


async def factor(zone: str, when: datetime, profile: Profile, hourly: HourlyGrid | None) -> GridFactor:
    company = profile.company_factors.get(zone)
    if company:
        return GridFactor(zone=zone, gco2e_per_kwh=company["gco2e_per_kwh"], basis="company_provided",
                          source=company["source"], year=company.get("year"),
                          note=f"Company-provided factor for {zone}")
    if hourly is not None and profile.hourly != "off" and zone not in (EU_AVERAGE, WORLD):
        found = await hourly.intensity(zone, when)
        if found is not None:
            value, hour = found
            return GridFactor(zone=zone, gco2e_per_kwh=value, basis="hourly",
                              source="Electricity Maps, lifecycle carbon intensity", year=None,
                              note=f"{zone}, hourly value for {hour}", time=hour)
        base = yearly(zone)
        return GridFactor(**{**base.__dict__, "note": base.note + " (hourly value unavailable)"})
    return yearly(zone)
