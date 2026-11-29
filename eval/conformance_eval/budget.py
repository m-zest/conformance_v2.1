"""Spending control: an estimate before a run, and a hard cap during it."""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass, field

from .config import EvalConfig
from .prices import GroupPrice
from .prompts import messages
from .tasks import Task

SYSTEM_OVERHEAD_TOKENS = 60


def input_tokens(task: Task) -> int:
    """A deliberately high guess: about 3.5 characters per token for code and prose."""
    return int(sum(len(m["content"]) for m in messages(task)) / 3.5) + SYSTEM_OVERHEAD_TOKENS


def call_estimate(config: EvalConfig, task: Task, group: str, price: GroupPrice | None) -> float:
    if price is None:
        return 0.0
    return price.cost(input_tokens(task), config.output_tokens(group))


@dataclass
class Estimate:
    calls: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    cached: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    usd: dict[str, float] = field(default_factory=lambda: defaultdict(float))

    @property
    def total(self) -> float:
        return sum(self.usd.values())

    def lines(self, prices: dict[str, GroupPrice], cap: float) -> list[str]:
        rows = [f"  {'group':24s} {'new calls':>9s} {'cached':>7s} {'estimate':>10s}  price confirmed"]
        for group in sorted(set(self.calls) | set(self.cached)):
            price = prices.get(group)
            rows.append(
                f"  {group:24s} {self.calls[group]:9d} {self.cached[group]:7d} {self.usd[group]:10.2f}  "
                f"{'yes' if price and price.price_confirmed else 'no'}"
            )
        rows.append(f"  {'total':24s} {sum(self.calls.values()):9d} {sum(self.cached.values()):7d} {self.total:10.2f}")
        rows.append(f"  Cap (EVAL_MAX_USD): {cap:.2f} USD. The run stops calling models when the spend would pass it.")
        if self.total > cap:
            rows.append("  The estimate is above the cap: the run will stop before every task is answered.")
        return rows


class Budget:
    """Thread-safe: spent (finished calls, actual cost) plus reserved (calls in flight, estimated)."""

    def __init__(self, cap: float) -> None:
        self.cap = cap
        self.spent = 0.0
        self.reserved = 0.0
        self.refused = 0
        self._lock = threading.Lock()

    def reserve(self, estimate: float) -> bool:
        with self._lock:
            if self.spent + self.reserved + estimate > self.cap:
                self.refused += 1
                return False
            self.reserved += estimate
            return True

    def settle(self, estimate: float, actual: float) -> None:
        with self._lock:
            self.reserved -= estimate
            self.spent += actual

    @property
    def stopped(self) -> bool:
        return self.refused > 0
