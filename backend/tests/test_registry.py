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


def test_otp_registry_has_no_invented_prices():
    otp = load(REGISTRY / "registry.otp.yaml")
    assert all(m.input_per_mtok is None and m.output_per_mtok is None for m in otp.models)
    assert otp.choose("small").rule == "order" and otp.choose("small").model.alias == "otp-local-27b"
    assert otp.choose("large").model.alias == "otp-local-320b"


def test_bedrock_registry_takes_prices_from_litellm():
    tiers = load_tiers(ROOT / "deploy" / "litellm" / "config.bedrock.yaml")
    registry = load(REGISTRY / "registry.bedrock.yaml").with_prices(litellm_prices(tiers))
    assert registry.missing_aliases(set(tiers.groups)) == []
    assert all(m.priced and m.price_source.startswith("LiteLLM") for m in registry.models)
    assert [registry.choose(c).model.alias for c in CLASSES] == ["tier-small", "tier-medium", "tier-large"]
    assert registry.choose("small").rule == "price"


def test_cheapest_capable_model_wins():
    registry = parse({"version": 1, "models": [
        model("big", "large", order=1, inp=3, out=15), model("mid", "medium", order=2, inp=0.5, out=2),
        model("tiny", "small", order=3, inp=0.1, out=0.4)]})
    assert registry.choose("small").model.alias == "tiny"
    assert registry.choose("medium").model.alias == "mid"     # tiny cannot serve medium
    assert registry.choose("large").model.alias == "big"


def test_a_larger_model_can_be_cheaper_and_is_then_chosen():
    registry = parse({"version": 1, "models": [
        model("cheap-large", "large", inp=0.1, out=0.2), model("small", "small", inp=0.5, out=1)]})
    assert registry.choose("small").model.alias == "cheap-large"


def test_unavailable_models_are_skipped():
    registry = parse({"version": 1, "models": [
        model("a", "small", order=1, available=False), model("b", "large", order=2)]})
    assert registry.choose("small").model.alias == "b"


@pytest.mark.parametrize("raw,message", [
    ({"version": 2}, "version: 1"),
    ({"version": 1, "models": [model("a", "huge")]}, "serves must be"),
    ({"version": 1, "models": [model("a", "large"), model("a", "large")]}, "twice"),
    ({"version": 1, "models": [model("a", "small")]}, "no available model serves medium"),
    ({"version": 1, "models": [model("a", "large", inp=-1, out=1)]}, "negative"),
])
def test_invalid_registries_are_refused(raw, message):
    with pytest.raises(RegistryError, match=message):
        parse(raw)
