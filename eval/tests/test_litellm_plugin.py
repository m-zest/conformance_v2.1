"""The LiteLLM classifier plugin gives the same features, probabilities and class as the evaluated router."""

import asyncio
import importlib.util
import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from conformance_eval.router.features import extract
from conformance_eval.router.model import OrdinalRouter

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "deploy" / "litellm" / "plugins" / "conformance_router.py"
MODEL = ROOT / "eval" / "reports" / "latest-router-pilot" / "router.json"


def _plugin():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("conformance_router_plugin", PLUGIN)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TEXTS = [
    "Fix the bug in `ledger.py`: rounding of interest uses float.\n```python\ndef f(x):\n    return x\n```",
    "Refactor the module without changing behaviour. Keep the tests.",
    "Írj egy függvényt, amely kiszámolja a kamatot. Példa: 1000 -> 1050",
    "Given N up to 2 times 10^5, find the shortest path in a graph. Sample input: 3\nOutput: 2",
    "Add SQL migration: CREATE TABLE accounts; - add index\n- add constraint",
    "",
]


def test_features_match_the_evaluation_exactly() -> None:
    plugin = _plugin()
    for text in TEXTS:
        for task_type in ("", "bug_fix", "contest"):
            assert plugin.extract(text, task_type) == extract(text, task_type)


def test_probabilities_and_class_match_the_evaluated_router() -> None:
    plugin = _plugin()
    data = json.loads(MODEL.read_text())
    ours = OrdinalRouter.from_dict(data)
    theirs = plugin.Router(data)
    rng = random.Random(7)
    for text in TEXTS * 3:
        task_type = rng.choice(("", "feature", "function"))
        want = ours.predict_proba([extract(text, task_type)])
        got = theirs.probabilities(plugin.extract(text, task_type))
        assert got == pytest.approx(want[0].tolist(), abs=1e-12)
        for tau in (0.5, 0.7, 0.9):
            assert theirs.__class__(data, tau).decide(got) == ours.decide(want, tau)[0]


def test_classify_returns_a_litellm_tier_and_declines_empty_requests() -> None:
    plugin = _plugin()
    clf = plugin.ConformanceClassifier(str(MODEL))
    ctx = SimpleNamespace(structured_messages=[{"role": "user", "content": TEXTS[0]}], metadata={})
    assert asyncio.run(clf.classify(ctx)) in {"SIMPLE", "MEDIUM", "COMPLEX"}
    assert asyncio.run(clf.classify(SimpleNamespace(structured_messages=[], metadata={}))) is None
    always_large = plugin.ConformanceClassifier(str(MODEL), tau=1.01)
    assert asyncio.run(always_large.classify(ctx)) == "COMPLEX"
