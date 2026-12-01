"""Model registry: difficulty class to model, prices optional, OTP's models as configuration."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.routing.registry import CLASSES, RegistryError, litellm_prices, load, parse
from app.routing.tiers import load_tiers

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "deploy" / "registry"


def model(alias, serves, order=100, inp=None, out=None, available=True):
    return {"alias": alias, "serves": serves, "order": order, "input_per_mtok": inp, "output_per_mtok": out,
            "available": available}


def test_shipped_registries_load_and_route_every_class():
    for name in ("registry.bedrock.yaml", "registry.otp.yaml"):
        registry = load(REGISTRY / name)
        routes = registry.public()["routes"]
        assert set(routes) == set(CLASSES)


def test_otp_registry_prices_are_public_azure_prices_or_marked_assumptions():
    otp = load(REGISTRY / "registry.otp.yaml")
    assert otp.currency == "EUR" and all(m.priced for m in otp.models)
    for m in otp.models:
        if m.provider == "local":
            assert m.price_source.startswith("ASSUMPTION: priced as")
        else:
            assert m.price_source.startswith("Azure AI Foundry list price, Data Zone EU")
    assert all(otp.choose(c).rule == "price" for c in CLASSES)


def test_bedrock_registry_takes_prices_from_litellm():
    tiers = load_tiers(ROOT / "deploy" / "litellm" / "config.bedrock.yaml")
    registry = load(REGISTRY / "registry.bedrock.yaml").with_prices(litellm_prices(tiers))
    assert registry.missing_aliases(set(tiers.groups)) == []
    assert all(m.priced and m.price_source.startswith("LiteLLM") for m in registry.models)
    assert [registry.choose(c).model.alias for c in CLASSES] == ["tier-light", "tier-medium", "tier-heavy"]
    assert registry.choose("light").rule == "price"


def test_cheapest_capable_model_wins():
    registry = parse({"version": 1, "models": [
        model("big", "heavy", order=1, inp=3, out=15), model("mid", "medium", order=2, inp=0.5, out=2),
        model("tiny", "light", order=3, inp=0.1, out=0.4)]})
    assert registry.choose("light").model.alias == "tiny"
    assert registry.choose("medium").model.alias == "mid"     # tiny cannot serve medium
    assert registry.choose("heavy").model.alias == "big"


def test_a_larger_model_can_be_cheaper_and_is_then_chosen():
    registry = parse({"version": 1, "models": [
        model("cheap-heavy", "heavy", inp=0.1, out=0.2), model("light", "light", inp=0.5, out=1)]})
    assert registry.choose("light").model.alias == "cheap-heavy"


def test_unavailable_models_are_skipped():
    registry = parse({"version": 1, "models": [
        model("a", "light", order=1, available=False), model("b", "heavy", order=2)]})
    assert registry.choose("light").model.alias == "b"


@pytest.mark.parametrize("raw,message", [
    ({"version": 2}, "version: 1"),
    ({"version": 1, "models": [model("a", "huge")]}, "serves must be"),
    ({"version": 1, "models": [model("a", "heavy"), model("a", "heavy")]}, "twice"),
    ({"version": 1, "models": [model("a", "light")]}, "no available model serves medium"),
    ({"version": 1, "models": [model("a", "heavy", inp=-1, out=1)]}, "negative"),
])
def test_invalid_registries_are_refused(raw, message):
    with pytest.raises(RegistryError, match=message):
        parse(raw)


def test_serves_takes_a_class_or_an_exact_list():
    registry = parse({"version": 1, "models": [
        {"alias": "cheap", "serves": "light", "input_per_mtok": 0.1, "output_per_mtok": 0.1},
        {"alias": "mid-only", "serves": ["medium"], "input_per_mtok": 0.5, "output_per_mtok": 0.5},
        {"alias": "big", "serves": "heavy", "input_per_mtok": 2, "output_per_mtok": 2},
    ]})
    assert [registry.choose(c).model.alias for c in CLASSES] == ["cheap", "mid-only", "big"]
    assert registry.public()["models"][1]["classes"] == ["medium"]
    with pytest.raises(RegistryError):
        parse({"version": 1, "models": [{"alias": "x", "serves": ["huge"]}]})
