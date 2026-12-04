"""Measured energy for local models, from the power sampler (power-sampler/ in the repository).

The sampler reads GPU board power through NVIDIA NVML several times a second, and CPU and RAM energy through
CodeCarbon once a second, and serves the readings for a time window. The energy of a request is the energy
of the time it ran. When requests overlap, each slice of time is shared between the requests running in it
in proportion to their output tokens (time overlap x tokens); time with no request running is idle and is
not attributed. GPU power and CodeCarbon's CPU/RAM windows are split the same way. Requests are measured
after a short delay, so that overlapping requests that end later are known.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import httpx

log = logging.getLogger("conformance.sustainability")


@dataclass(frozen=True)
class Interval:
    request_id: str
    start: datetime
    end: datetime
    output_tokens: int


def energy_shares(samples: list[tuple[float, float]], intervals: list[Interval]) -> dict[str, float]:
    """Joules per request. samples: (unix time, watts) sorted by time; each reading holds until the next.

    For each slice between two readings, the energy of the part of the slice in which a request ran is
    split between the requests running in it, weighted by time overlap x output tokens. Time with no
    request running is idle power and is not attributed to anyone.
    """
    shares = {i.request_id: 0.0 for i in intervals}
    spans = [(i.request_id, i.start.timestamp(), i.end.timestamp(), max(i.output_tokens, 1)) for i in intervals]
    for (t0, watts), (t1, _) in pairwise(samples):
        dt = t1 - t0
        if dt <= 0:
            continue
        overlaps = [(rid, min(t1, e) - max(t0, s), tokens) for rid, s, e, tokens in spans]
        overlaps = [(rid, o, tokens) for rid, o, tokens in overlaps if o > 0]
        if not overlaps:
            continue
        busy = max(o for _, o, _ in overlaps)            # part of the slice with work on the GPU
        weights = {rid: o * tokens for rid, o, tokens in overlaps}
        total = sum(weights.values())
        for rid, weight in weights.items():
            shares[rid] += watts * busy * weight / total
    return shares


def window_shares(windows: list[tuple[float, float, float]], intervals: list[Interval]) -> dict[str, float]:
    """Joules per request from energy windows (start, end, joules), split like energy_shares."""
    shares = {i.request_id: 0.0 for i in intervals}
    spans = [(i.request_id, i.start.timestamp(), i.end.timestamp(), max(i.output_tokens, 1)) for i in intervals]
    for t0, t1, joules in windows:
        dt = t1 - t0
        if dt <= 0:
            continue
        overlaps = [(rid, min(t1, e) - max(t0, s), tokens) for rid, s, e, tokens in spans]
        overlaps = [(rid, o, tokens) for rid, o, tokens in overlaps if o > 0]
        if not overlaps:
            continue
        busy = max(o for _, o, _ in overlaps)
        weights = {rid: o * tokens for rid, o, tokens in overlaps}
        total = sum(weights.values())
        for rid, weight in weights.items():
            shares[rid] += joules * (busy / dt) * weight / total
    return shares


def busy_seconds(start: float, end: float, intervals: list[Interval]) -> dict[str, float]:
    """Seconds of machine time per request between start and end, split like the energy: the time used
    to spread hardware manufacturing over the requests that used the hardware."""
    if end <= start:
        return {i.request_id: 0.0 for i in intervals}
    # Slice exactly where requests start and end, so that every slice has a constant set of requests.
    cuts = sorted({start, end, *(t for i in intervals for t in (i.start.timestamp(), i.end.timestamp())
                                 if start < t < end)})
    return window_shares([(a, b, b - a) for a, b in pairwise(cuts)], intervals)


@dataclass(frozen=True)
class Reading:
    """What the sampler returned for a time window."""

    gpu: list[tuple[float, float]]           # (unix time, watts), all GPUs summed
    device: str
    gpu_count: int
    cpu_ram: list[tuple[float, float, float, float]]   # (start, end, cpu kWh, ram kWh)
    cpu_method: str | None
    cpu_detail: str | None
    ram_detail: str | None

    @property
    def has_gpu(self) -> bool:
        return bool(self.gpu)

    @property
    def has_cpu_ram(self) -> bool:
        return bool(self.cpu_ram)


def parse_reading(data: dict) -> Reading:
    points = sorted((float(t), float(w)) for t, w in data.get("samples") or [])
    windows = sorted((float(a), float(b), float(c), float(r)) for a, b, c, r in data.get("cpu_ram") or [])
    count = data.get("gpu_count")
    return Reading(gpu=points, device=str(data.get("device") or "GPU"),
                   gpu_count=int(count) if count is not None else (1 if points else 0),
                   cpu_ram=windows, cpu_method=data.get("cpu_method"), cpu_detail=data.get("cpu_detail"),
                   ram_detail=data.get("ram_detail"))


class PowerSampler:
    def __init__(self, url: str, client: httpx.AsyncClient | None = None) -> None:
        self.url = url.rstrip("/")
        self.client = client

    async def reading(self, start: datetime, end: datetime) -> Reading | None:
        client = self.client or httpx.AsyncClient(timeout=10)
        try:
            resp = await client.get(f"{self.url}/samples", params={"start": start.timestamp(), "end": end.timestamp()})
            if resp.status_code != 200:
                log.warning("power sampler returned HTTP %s", resp.status_code)
                return None
            return parse_reading(resp.json())
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            log.warning("power sampler request failed: %s", exc)
            return None
        finally:
            if self.client is None:
                await client.aclose()


async def health(url: str, client: httpx.AsyncClient | None = None) -> dict | None:
    """The sampler's /healthz: what it can read and how (shown on the methodology page)."""
    own = client or httpx.AsyncClient(timeout=5)
    try:
        resp = await own.get(f"{url.rstrip('/')}/healthz")
        return resp.json() if resp.headers.get("content-type", "").startswith("application/json") else None
    except (httpx.HTTPError, ValueError):
        return None
    finally:
        if client is None:
            await own.aclose()


class MeasuredQueue:
    """Local GPU requests waiting to be measured, and the recent intervals used to share overlaps."""

    def __init__(self, delay: timedelta = timedelta(seconds=60), keep: timedelta = timedelta(minutes=15)) -> None:
        self.delay = delay
        self.keep = keep
        self.recent: list[Interval] = []
        self.pending: list[Interval] = []

    def add(self, interval: Interval) -> None:
        self.recent.append(interval)
        self.pending.append(interval)

    def due(self, now: datetime | None = None) -> list[Interval]:
        now = now or datetime.now(UTC)
        ready = [i for i in self.pending if i.end + self.delay <= now]
        self.pending = [i for i in self.pending if i not in ready]
        self.recent = [i for i in self.recent if i.end + self.keep > now]
        return ready

    def overlapping(self, interval: Interval) -> list[Interval]:
        return [i for i in self.recent if i.start < interval.end and i.end > interval.start]
