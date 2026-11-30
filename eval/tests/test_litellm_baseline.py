"""LiteLLM complexity_router baseline: tier mapping, and a clean skip when LiteLLM is absent."""

import builtins

import pytest

from conformance_eval.router import litellm_baseline


def test_every_litellm_tier_maps_to_a_ladder_step() -> None:
    assert set(litellm_baseline.TIER_TO_STEP) == {"SIMPLE", "MEDIUM", "COMPLEX", "REASONING"}
    assert set(litellm_baseline.TIER_TO_STEP.values()) == {"small", "medium", "large"}


def test_system_and_user_text_are_split() -> None:
    user, system = litellm_baseline._split(
        [{"role": "system", "content": "S"}, {"role": "user", "content": "U1"}, {"role": "user", "content": "U2"}]
    )
    assert system == "S" and user == "U1\n\nU2"


def test_returns_none_without_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    real = builtins.__import__

    def fake(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("litellm"):
            raise ImportError(name)
        return real(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", fake)
    assert litellm_baseline.classify([[{"role": "user", "content": "hi"}]]) is None


def test_classifies_with_litellm_when_installed() -> None:
    pytest.importorskip("litellm.router_strategy.complexity_router.complexity_router")
    out = litellm_baseline.classify(
        [[{"role": "user", "content": "What is 2+2?"}], [{"role": "user", "content": "Implement a parser."}]]
    )
    assert out is not None and set(out) == set(litellm_baseline.CLASSIFIERS)
    assert all(len(v) == 2 and set(v) <= {"small", "medium", "large"} for v in out.values())
