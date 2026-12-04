"""The footprint of the governance platform itself: the energy of the machine that runs Conformance.

The platform meter (the power-sampler image, running on the Conformance host) reads CPU and RAM energy with
CodeCarbon, and GPU power with NVML if the host has a GPU. Every few minutes the gateway stores one period:
the energy of the whole host in that period, times the installation's PUE, times the grid factor of the
installation country. These rows are shown as a separate line and never added to request figures.

If models run on the same host, the period includes their work too; the console says so.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Any

from ..models import PlatformFootprint
from .grid import GridFactor
from .profile import Profile
from .sampler import Reading

PERIOD_SECONDS = 300


@dataclass(frozen=True)
class Totals:
    cpu_kwh: float
    ram_kwh: float
    gpu_kwh: float
    cpu_method: str
    cpu_detail: str
    ram_detail: str

    @property
    def it_kwh(self) -> float:
        return self.cpu_kwh + self.ram_kwh + self.gpu_kwh


def totals(reading: Reading, start: float, end: float) -> Totals | None:
    """Energy of the host between start and end: CodeCarbon windows that end in the period, and GPU power
    integrated over the period. None when the meter has nothing for the period."""
    windows = [w for w in reading.cpu_ram if start < w[1] <= end]
    gpu_j = 0.0
    for (t0, watts), (t1, _) in pairwise(p for p in reading.gpu if start <= p[0] <= end):
        gpu_j += watts * max(t1 - t0, 0.0)
    if not windows and gpu_j == 0:
        return None
    return Totals(cpu_kwh=sum(w[2] for w in windows), ram_kwh=sum(w[3] for w in windows), gpu_kwh=gpu_j / 3_600_000,
                  cpu_method=reading.cpu_method or "estimated", cpu_detail=reading.cpu_detail or "",
                  ram_detail=reading.ram_detail or "")


def to_row(t: Totals, start: datetime, end: datetime, profile: Profile, zone: str, grid: GridFactor,
           market: dict[str, Any] | None) -> PlatformFootprint:
    energy = t.it_kwh * profile.pue
    row = PlatformFootprint(period_start=start, period_end=end, cpu_kwh=t.cpu_kwh, ram_kwh=t.ram_kwh, gpu_kwh=t.gpu_kwh,
                            pue=profile.pue, energy_kwh=energy, cpu_method=t.cpu_method, cpu_detail=t.cpu_detail[:255],
                            ram_detail=t.ram_detail[:255], zone=zone, grid_gco2e_per_kwh=grid.gco2e_per_kwh,
                            grid_source=grid.source, grid_year=grid.year, co2e_kg=energy * grid.kg_per_kwh)
    if market is not None:
        row.market_gco2e_per_kwh = float(market["gco2e_per_kwh"])
        row.market_source = str(market["source"])
        row.co2e_market_kg = energy * row.market_gco2e_per_kwh / 1000
    return row
