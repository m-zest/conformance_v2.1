"""The difficulty router: features, ordinal model, decision rule, evaluation."""

from __future__ import annotations

import random
from pathlib import Path

import numpy as np
import pytest

from conformance_eval.router import study
from conformance_eval.router.features import FEATURE_NAMES, extract
from conformance_eval.router.model import OrdinalRouter


def synthetic(n: int = 120, seed: int = 1, noise: float = 0.0) -> list[study.Example]:
    rng = random.Random(seed)
    out = []
    for i in range(n):
        label = ("light", "medium", "heavy")[i % 3]
        if rng.random() < noise:
            label = rng.choice(("light", "medium", "heavy"))
        body = {
            "light": "Fix the typo in the label.",
            "medium": "Add a function that validates the IBAN and returns errors.\n" + "- rule\n" * 4,
            "heavy": "Fix the race condition and deadlock in the concurrent transfer service.\n```python\n"
            + "def f():\n    pass\n" * 30
            + "```",
        }[label]
        passes = {"light": 1.0 if label == "light" else 0.0, "medium": 0.0 if label == "heavy" else 1.0, "heavy": 1.0}
        out.append(
            study.Example(
                uid=f"s{i % 4}/t{i}",
                suite=f"s{i % 4}",
                task_type="feature",
                text=body,
                label=label,
                passes=passes,
                costs={"light": 0.1, "medium": 0.5, "heavy": 3.0},
            )
        )
    return out


def test_features_are_stable_and_named() -> None:
    feats = extract("Fix the bug in `report.py`:\n```python\ndef total():\n    return None\n```", "bug_fix")
    assert set(feats) == set(FEATURE_NAMES)
    assert feats["kw_fix"] == 1 and feats["definitions"] == 1 and feats["files_mentioned"] == 1
    assert feats["type_bug_fix"] == 1 and feats["type_feature"] == 0


def test_probabilities_are_valid_and_tau_is_monotone() -> None:
    data = synthetic()
    rows = [extract(e.text, e.task_type) for e in data]
    model = OrdinalRouter().fit(rows, [e.label for e in data])
    probs = model.predict_proba(rows)
    assert np.allclose(probs.sum(axis=1), 1) and (probs >= -1e-9).all()
    order = {"light": 0, "medium": 1, "heavy": 2}
    low = [order[c] for c in model.decide(probs, 0.5)]
    high = [order[c] for c in model.decide(probs, 0.95)]
    assert all(h >= lo for lo, h in zip(low, high, strict=True))  # a higher tau never picks a smaller class


def test_model_round_trips_as_json(tmp_path: Path) -> None:
    data = synthetic()
    rows = [extract(e.text, e.task_type) for e in data]
    model = OrdinalRouter(tau=0.8).fit(rows, [e.label for e in data])
    model.save(tmp_path / "router.json")
    import json

    again = OrdinalRouter.from_dict(json.loads((tmp_path / "router.json").read_text()))
    assert np.allclose(again.predict_proba(rows), model.predict_proba(rows)) and again.tau == 0.8


def test_a_learnable_signal_is_found_and_judged_meaningful() -> None:
    data = synthetic(noise=0.05)
    probs, per_repeat = study.cross_validate(data, seed=3, repeats=3)
    truth = [("light", "medium", "heavy").index(e.label) for e in data]
    cls = study.classification(probs, truth, seed=3)
    assert cls["accuracy"] > 0.85 and cls["macro_auc"] > 0.9
    base = {"majority_class": "light", "majority_accuracy": 0.34, "majority_macro_f1": 0.17}
    loso = study.leave_one_suite_out(data, tau=0.7)
    assert study._verdict(cls, base, loso, per_repeat)["meaningful"]


def test_noise_is_judged_not_meaningful() -> None:
    data = synthetic()
    rng = random.Random(5)
    for e in data:
        e.label = rng.choice(("light", "light", "medium", "heavy"))
    probs, per_repeat = study.cross_validate(data, seed=3, repeats=3)
    truth = [("light", "medium", "heavy").index(e.label) for e in data]
    cls = study.classification(probs, truth, seed=3)
    share = sum(e.label == "light" for e in data) / len(data)
    base = {"majority_class": "light", "majority_accuracy": share, "majority_macro_f1": 0.25}
    assert not study._verdict(cls, base, study.leave_one_suite_out(data, tau=0.7), per_repeat)["meaningful"]


def test_routing_outcome_uses_measured_pass_and_cost() -> None:
    data = synthetic(n=6)
    perfect = study.routing(data, [e.label for e in data])
    assert perfect["pass_rate"] == 1.0
    assert perfect["cost_per_1000"] == pytest.approx(1000 * (0.1 + 0.5 + 3.0) * 2 / 6)


def test_router_reports_are_not_taken_for_labelling_runs(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from conformance_eval.cli import labelling_runs

    for name in ("20261129T205646Z-pilot", "20261130T210105Z-router-pilot", "latest-pilot", "20261201T000000Z-full"):
        (tmp_path / name).mkdir()
    config = SimpleNamespace(reports_dir=tmp_path)
    assert [p.name for p in labelling_runs(config, "pilot")] == ["20261129T205646Z-pilot"]  # type: ignore[arg-type]
