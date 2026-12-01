"""The difficulty router: an ordinal classifier over light < medium < heavy, with calibrated
probabilities and a single threshold tau as the quality dial.

Two logistic regressions share the features: P(class > light) and P(class > medium). Their difference
gives P(light), P(medium), P(heavy). The decision rule is the smallest class c whose probability of
being enough, P(class <= c), reaches tau. A higher tau sends more requests to larger models: it is the
organisation's choice between cost and quality, and it is recalibrated on each organisation's data.

The fitted model is stored as plain JSON (scaling, weights, feature names, tau), so the gateway can load
it without pickled code.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .features import FEATURE_NAMES

CLASSES = ("light", "medium", "heavy")
INDEX = {c: i for i, c in enumerate(CLASSES)}


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-z))


@dataclass
class OrdinalRouter:
    c: float = 0.5  # inverse regularisation strength
    balanced: bool = True  # weight classes equally when fitting
    tau: float = 0.7
    features: tuple[str, ...] = FEATURE_NAMES
    mean: list[float] = field(default_factory=list)
    scale: list[float] = field(default_factory=list)
    weights: list[list[float]] = field(default_factory=list)  # two rows: > light, > medium
    bias: list[float] = field(default_factory=list)
    constant: list[float | None] = field(default_factory=lambda: [None, None])  # when one side has no examples

    def matrix(self, rows: Sequence[dict[str, float]]) -> np.ndarray:
        return np.array([[r.get(f, 0.0) for f in self.features] for r in rows], dtype=float)

    def fit(self, rows: Sequence[dict[str, float]], labels: Sequence[str]) -> OrdinalRouter:
        import warnings

        from sklearn.linear_model import LogisticRegression

        warnings.filterwarnings("ignore", message="Unknown solver options")  # scikit-learn with newer SciPy

        x = self.matrix(rows)
        mean, scale = x.mean(axis=0), x.std(axis=0)
        scale[scale == 0] = 1.0
        z = (x - mean) / scale
        y = np.array([INDEX[label] for label in labels])
        self.mean, self.scale = mean.tolist(), scale.tolist()
        self.weights, self.bias, self.constant = [], [], [None, None]
        for k, threshold in enumerate((0, 1)):
            target = (y > threshold).astype(int)
            if target.min() == target.max():  # every example on one side: a constant probability
                self.weights.append([0.0] * len(self.features))
                self.bias.append(0.0)
                self.constant[k] = float(target[0])
                continue
            clf = LogisticRegression(C=self.c, class_weight="balanced" if self.balanced else None, max_iter=2000)
            clf.fit(z, target)
            self.weights.append(clf.coef_[0].tolist())
            self.bias.append(float(clf.intercept_[0]))
        return self

    def predict_proba(self, rows: Sequence[dict[str, float]]) -> np.ndarray:
        z = (self.matrix(rows) - np.array(self.mean)) / np.array(self.scale)
        above = []
        for k in range(2):
            if self.constant[k] is not None:
                above.append(np.full(len(z), self.constant[k]))
            else:
                above.append(_sigmoid(z @ np.array(self.weights[k]) + self.bias[k]))
        p_gt_small = above[0]
        p_gt_medium = np.minimum(above[1], p_gt_small)  # keep the two thresholds consistent
        return np.column_stack([1 - p_gt_small, p_gt_small - p_gt_medium, p_gt_medium])

    def decide(self, probs: np.ndarray, tau: float | None = None) -> list[str]:
        """The smallest class whose probability of being enough reaches tau."""
        tau = self.tau if tau is None else tau
        cumulative = np.cumsum(probs, axis=1)
        out = []
        for row in cumulative:
            index = next((i for i, value in enumerate(row) if value >= tau - 1e-12), len(CLASSES) - 1)
            out.append(CLASSES[index])
        return out

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "ordinal-logistic",
            "version": 1,
            "classes": list(CLASSES),
            "c": self.c,
            "tau": self.tau,
            "features": list(self.features),
            "mean": self.mean,
            "scale": self.scale,
            "weights": self.weights,
            "bias": self.bias,
            "constant": self.constant,
        }

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OrdinalRouter:
        if data.get("kind") != "ordinal-logistic":
            raise ValueError("not an ordinal-logistic router")
        return cls(
            c=data["c"],
            tau=data["tau"],
            features=tuple(data["features"]),
            mean=data["mean"],
            scale=data["scale"],
            weights=data["weights"],
            bias=data["bias"],
            constant=data["constant"],
        )


def expected_calibration_error(probs: np.ndarray, truth: Sequence[int], bins: int = 10) -> float:
    confidence = probs.max(axis=1)
    correct = (probs.argmax(axis=1) == np.array(truth)).astype(float)
    total = 0.0
    for lo in np.linspace(0, 1, bins, endpoint=False):
        mask = (confidence > lo) & (confidence <= lo + 1 / bins)
        if mask.any():
            total += mask.mean() * abs(correct[mask].mean() - confidence[mask].mean())
    return float(total)


def brier(probs: np.ndarray, truth: Sequence[int]) -> float:
    onehot = np.eye(len(CLASSES))[np.array(truth)]
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def macro_auc(probs: np.ndarray, truth: Sequence[int]) -> float | None:
    from sklearn.metrics import roc_auc_score

    y = np.array(truth)
    scores = []
    for k in range(len(CLASSES)):
        positive = (y == k).astype(int)
        if 0 < positive.sum() < len(y):
            scores.append(roc_auc_score(positive, probs[:, k]))
    return float(np.mean(scores)) if scores else None


def log_loss(probs: np.ndarray, truth: Sequence[int]) -> float:
    picked = probs[np.arange(len(truth)), np.array(truth)]
    return float(-np.mean([math.log(max(p, 1e-9)) for p in picked]))
