"""From graded answers to per-task statistics and ground-truth labels."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from statistics import mean

from .runner import Outcome
from .tasks import Task

NONE_LABEL = "none"


@dataclass
class Cell:
    """One task and one candidate group, over its samples."""

    samples: int = 0
    valid: int = 0
    passes: int = 0
    secure_passes: int = 0
    costs: list[float] = field(default_factory=list)
    input_tokens: list[int] = field(default_factory=list)
    output_tokens: list[int] = field(default_factory=list)
    reasoning_tokens: list[int] = field(default_factory=list)
    latencies: list[float] = field(default_factory=list)
    error_types: list[str] = field(default_factory=list)

    @property
    def measured(self) -> bool:
        return self.valid > 0

    @property
    def pass_rate(self) -> float:
        return self.passes / self.valid if self.valid else 0.0

    @property
    def secure_rate(self) -> float:
        return self.secure_passes / self.valid if self.valid else 0.0

    @property
    def cost(self) -> float:
        return mean(self.costs) if self.costs else 0.0


def table(outcomes: list[Outcome]) -> dict[str, dict[str, Cell]]:
    """uid -> group -> Cell."""
    cells: dict[str, dict[str, Cell]] = defaultdict(lambda: defaultdict(Cell))
    for o in outcomes:
        cell = cells[o.task.uid][o.group]
        cell.samples += 1
        if not o.valid or o.response is None:
            continue
        cell.valid += 1
        cell.passes += int(o.passed)
        cell.secure_passes += int(o.secure_passed)
        cell.costs.append(o.cost)
        cell.input_tokens.append(int(o.response.get("input_tokens") or 0))
        cell.output_tokens.append(int(o.response.get("output_tokens") or 0))
        cell.reasoning_tokens.append(int(o.response.get("reasoning_tokens") or 0))
        cell.latencies.append(float(o.response.get("latency_ms") or 0.0))
        if not o.passed and o.grade:
            cell.error_types.append(str(o.grade.get("error_type") or "unknown"))
    return {uid: dict(groups) for uid, groups in cells.items()}


def label(cells: dict[str, Cell], ladder: dict[str, str], threshold: float) -> str:
    """The cheapest ladder step that passes the task on at least `threshold` of its samples."""
    for step in ("light", "medium", "heavy"):
        cell = cells.get(ladder[step])
        if cell is not None and cell.measured and cell.pass_rate >= threshold:
            return step
    return NONE_LABEL


def complete(tasks: list[Task], cells: dict[str, dict[str, Cell]], groups: list[str]) -> list[Task]:
    """Tasks measured on every given group, the only ones strategies are compared on."""
    return [t for t in tasks if all(cells.get(t.uid, {}).get(g, Cell()).measured for g in groups)]
