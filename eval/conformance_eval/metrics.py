"""Metrics: quality, cost, latency with bootstrap intervals, and classification scores."""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Sequence
from statistics import mean


def percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def bootstrap(values: Sequence[float], seed: int, rounds: int = 1000) -> tuple[float, float]:
    """95% percentile interval of the mean, resampling tasks."""
    if not values:
        return 0.0, 0.0
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(rounds))
    return means[int(0.025 * rounds)], means[min(rounds - 1, int(0.975 * rounds))]


def paired_bootstrap(a: Sequence[float], b: Sequence[float], seed: int, rounds: int = 1000) -> tuple[float, float]:
    """95% interval of mean(a) - mean(b) over the same tasks."""
    diffs = [x - y for x, y in zip(a, b, strict=True)]
    return bootstrap(diffs, seed, rounds)


def accuracy(truth: Sequence[str], predicted: Sequence[str]) -> float:
    return sum(t == p for t, p in zip(truth, predicted, strict=True)) / len(truth) if truth else 0.0


def macro_f1(truth: Sequence[str], predicted: Sequence[str], classes: Sequence[str]) -> float:
    scores = []
    for c in classes:
        tp = sum(t == c and p == c for t, p in zip(truth, predicted, strict=True))
        fp = sum(t != c and p == c for t, p in zip(truth, predicted, strict=True))
        fn = sum(t == c and p != c for t, p in zip(truth, predicted, strict=True))
        if tp + fp + fn == 0:
            continue
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        scores.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
    return mean(scores) if scores else 0.0


def confusion(truth: Sequence[str], predicted: Sequence[str], classes: Sequence[str]) -> list[list[int]]:
    index = {c: i for i, c in enumerate(classes)}
    matrix = [[0] * len(classes) for _ in classes]
    for t, p in zip(truth, predicted, strict=True):
        if t in index and p in index:
            matrix[index[t]][index[p]] += 1
    return matrix


def roc_auc(labels: Sequence[int], scores: Sequence[float]) -> float | None:
    """Area under the ROC curve (Mann-Whitney), None when one class is missing."""
    pos = [s for s, y in zip(scores, labels, strict=True) if y]
    neg = [s for s, y in zip(scores, labels, strict=True) if not y]
    if not pos or not neg:
        return None
    wins = 0.0
    for p in pos:
        for n in neg:
            wins += 1.0 if p > n else 0.5 if p == n else 0.0
    return wins / (len(pos) * len(neg))


def clopper_pearson_upper(errors: int, n: int, confidence: float = 0.95) -> float:
    """Exact one-sided upper bound on an error rate, by bisection on the binomial tail."""
    if n == 0:
        return 1.0
    if errors >= n:
        return 1.0
    alpha = 1 - confidence

    def tail(p: float) -> float:  # P(X <= errors) for X ~ Binomial(n, p)
        return sum(math.comb(n, k) * p**k * (1 - p) ** (n - k) for k in range(errors + 1))

    low, high = errors / n, 1.0
    for _ in range(80):
        mid = (low + high) / 2
        if tail(mid) > alpha:
            low = mid
        else:
            high = mid
    return high


def summary(values: Sequence[float], seed: int, transform: Callable[[float], float] = lambda x: x) -> dict[str, float]:
    low, high = bootstrap(values, seed)
    return {"mean": transform(mean(values)) if values else 0.0, "ci_low": transform(low), "ci_high": transform(high)}
