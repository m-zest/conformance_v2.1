"""Baseline routing strategies, compared on the same tasks. The learned router joins in phase 4."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from . import metrics
from .labels import NONE_LABEL, Cell
from .tasks import Task

STEPS = ("light", "medium", "heavy")
HARD_MARKERS = re.compile(
    r"\b(race|concurren|thread|deadlock|async|lock|algorithm|optimi[sz]|performance|"
    r"security|inject|cryptograph|migration|refactor|párhuzam|holtpont|biztonság|"
    r"versenyhelyzet|szál)\w*",
    re.I,
)
EASY_MARKERS = re.compile(r"\b(rename|format|typo|docstring|comment|mask|átnevez|formáz|elírás)\w*", re.I)


@dataclass
class Choice:
    """A strategy's decision for one task: a mix of groups with weights (1.0 for a single group)."""

    weights: dict[str, float]


Strategy = Callable[[Task], Choice]


def fixed(group: str) -> Strategy:
    return lambda task: Choice({group: 1.0})


def oracle(cells: dict[str, dict[str, Cell]], ladder: dict[str, str]) -> Strategy:
    """Perfect knowledge: the cheapest ladder step with the best pass rate on this task."""

    def choose(task: Task) -> Choice:
        rates = [(cells[task.uid][ladder[s]].pass_rate, -i, s) for i, s in enumerate(STEPS)]
        best = max(rates)
        return Choice({ladder[best[2]]: 1.0})

    return choose


def tier_mix(labels: dict[str, str]) -> dict[str, float]:
    counts = Counter("heavy" if label == NONE_LABEL else label for label in labels.values())
    total = sum(counts.values()) or 1
    return {s: counts.get(s, 0) / total for s in STEPS}


def random_mix(mix: dict[str, float], ladder: dict[str, str]) -> Strategy:
    """Random routing with a given tier mix, scored by its expectation (no sampling noise)."""
    return lambda task: Choice({ladder[s]: w for s, w in mix.items() if w > 0})


def length_rule(cut_small: int, cut_large: int, ladder: dict[str, str]) -> Strategy:
    def choose(task: Task) -> Choice:
        size = len(task.prompt)
        step = "light" if size < cut_small else "heavy" if size >= cut_large else "medium"
        return Choice({ladder[step]: 1.0})

    return choose


def tune_length_rule(train: list[Task], labels: dict[str, str], ladder: dict[str, str]) -> tuple[int, int, float]:
    """Thresholds that best reproduce the oracle labels on the training tasks."""
    if not train:
        return 0, 10**9, 0.0
    sizes = sorted({len(t.prompt) for t in train})
    candidates = sorted({metrics.percentile(sizes, q / 20) for q in range(21)})
    truth = ["heavy" if labels[t.uid] == NONE_LABEL else labels[t.uid] for t in train]
    best = (0, 10**9, -1.0)
    for low in candidates:
        for high in candidates:
            if high < low:
                continue
            predicted = [
                "light" if len(t.prompt) < low else "heavy" if len(t.prompt) >= high else "medium" for t in train
            ]
            score = metrics.accuracy(truth, predicted)
            if score > best[2]:
                best = (int(low), int(high), score)
    return best


def keyword_rule(ladder: dict[str, str]) -> Strategy:
    def choose(task: Task) -> Choice:
        if HARD_MARKERS.search(task.prompt) or task.difficulty == "hard":
            return Choice({ladder["heavy"]: 1.0})
        if EASY_MARKERS.search(task.prompt) and len(task.prompt) < 1200:
            return Choice({ladder["light"]: 1.0})
        return Choice({ladder["medium"]: 1.0})

    return choose


def choice_step(choice: Choice, ladder: dict[str, str]) -> str | None:
    if len(choice.weights) != 1:
        return None
    group = next(iter(choice.weights))
    return next((s for s in STEPS if ladder[s] == group), None)


def evaluate(
    name: str,
    strategy: Strategy,
    tasks: list[Task],
    cells: dict[str, dict[str, Cell]],
    labels: dict[str, str],
    ladder: dict[str, str],
    seed: int,
    kind: str,
) -> dict[str, object]:
    passes, secure, costs, latencies, outputs = [], [], [], [], []
    predicted, truth = [], []
    for task in tasks:
        choice = strategy(task)
        p = s = c = o = 0.0
        for group, weight in choice.weights.items():
            cell = cells[task.uid][group]
            p += weight * cell.pass_rate
            s += weight * cell.secure_rate
            c += weight * cell.cost
            o += weight * (sum(cell.output_tokens) / len(cell.output_tokens) if cell.output_tokens else 0)
            latencies += cell.latencies if weight == max(choice.weights.values()) else []
        passes.append(p)
        secure.append(s)
        costs.append(c)
        outputs.append(o)
        step = choice_step(choice, ladder)
        if step is not None:
            predicted.append(step)
            truth.append("heavy" if labels[task.uid] == NONE_LABEL else labels[task.uid])
    result: dict[str, object] = {
        "name": name,
        "kind": kind,
        "tasks": len(tasks),
        "pass_at_1": metrics.summary(passes, seed),
        "secure_pass_at_1": metrics.summary(secure, seed),
        "cost_per_task": metrics.summary(costs, seed),
        "output_tokens_per_task": sum(outputs) / len(outputs) if outputs else 0,
        "latency_ms_p50": metrics.percentile(latencies, 0.5),
        "latency_ms_p95": metrics.percentile(latencies, 0.95),
        "per_task": {"pass": passes, "cost": costs},
    }
    if predicted and len(predicted) == len(tasks):
        result["routing"] = {
            "accuracy": metrics.accuracy(truth, predicted),
            "macro_f1": metrics.macro_f1(truth, predicted, STEPS),
            "confusion": metrics.confusion(truth, predicted, STEPS),
            "mix": dict(Counter(predicted)),
        }
    return result
