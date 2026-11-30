"""Measured energy for local GPU models, from the power sampler (power-sampler/ in the repository).

The sampler reads GPU board power through NVIDIA NVML several times a second and serves the readings for a
time window. The energy of a request is the integral of power over its duration. When requests overlap on
the GPU, each slice of time is shared between the requests running in it in proportion to their output
tokens. Requests are measured after a short delay, so that overlapping requests that end later are known.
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


class PowerSampler:
    def __init__(self, url: str, client: httpx.AsyncClient | None = None) -> None:
        self.url = url.rstrip("/")
        self.client = client

    async def samples(self, start: datetime, end: datetime) -> tuple[list[tuple[float, float]], str] | None:
        client = self.client or httpx.AsyncClient(timeout=10)
        try:
            resp = await client.get(f"{self.url}/samples", params={"start": start.timestamp(), "end": end.timestamp()})
            if resp.status_code != 200:
                log.warning("power sampler returned HTTP %s", resp.status_code)
                return None
            data = resp.json()
            points = sorted((float(t), float(w)) for t, w in data.get("samples", []))
            return points, str(data.get("device") or "GPU")
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("power sampler request failed: %s", exc)
            return None
        finally:
            if self.client is None:
                await client.aclose()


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
