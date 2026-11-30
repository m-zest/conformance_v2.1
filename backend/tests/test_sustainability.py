"""Sustainability: profiles, placement, every calculation path, storage, API and telemetry."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from app.sustainability import profile as profile_mod
from app.sustainability import reference
from app.sustainability.profile import ProfileError, normalise_model, validate

ROOT = Path(__file__).resolve().parents[2]


def make_profile(**overrides) -> profile_mod.Profile:
    raw = {
        "version": 1,
        "installation": {"country": None},
        "grid": {"hourly": "off", "company_factors": {}},
        "deployments": [
            {"name": "Bedrock", "match": {"models": ["bedrock/*", "eu.*", "anthropic.*", "qwen.*"]},
             "provider": "aws_bedrock", "region": "eu-central-1"},
            {"name": "Azure regional", "match": {"models": ["gpt-4.1*"]}, "provider": "azure",
             "region": "swedencentral", "deployment_type": "regional"},
            {"name": "Azure EU", "match": {"models": ["gpt-5*"]}, "provider": "azure", "region": "swedencentral",
             "deployment_type": "data_zone_eu"},
            {"name": "Azure global", "match": {"models": ["*-global"]}, "provider": "azure",
             "deployment_type": "global"},
            {"name": "Local GPU", "match": {"models": ["*:*b"]}, "provider": "local", "hardware": "gpu"},
            {"name": "Local CPU", "match": {"tools": ["batch"]}, "provider": "local", "hardware": "cpu"},
            {"name": "Measured", "match": {"models": ["internal-*"]}, "provider": "local",
             "company_energy": {"wh_per_1k_output_tokens": 2.0, "source": "own benchmark"}},
            {"name": "Anthropic API", "match": {"protocol": "anthropic"}, "provider": "anthropic"},
            {"name": "OpenAI API", "match": {"protocol": "openai"}, "provider": "openai"},
        ],
    }
    for key, value in overrides.items():
        section, _, field = key.partition("__")
        if field:
            raw[section][field] = value
        else:
            raw[section] = value
    return validate(raw, "test")


def test_bundled_factors_have_source_and_year_for_every_country() -> None:
    factors = reference.grid_factors()
    europe = ("AUT BEL BGR HRV CYP CZE DNK EST FIN FRA DEU GRC HUN IRL ITA LVA LTU LUX MLT NLD POL PRT ROU SVK "
              "SVN ESP SWE ISL NOR GBR CHE").split()
    for zone in [*europe, "EU27", "WORLD"]:
        f = factors[zone]
        assert f.gco2e_per_kwh > 0 and f.year >= 2024 and f.source and f.source_url.startswith("https://")
    assert "LIE" not in factors   # not in the source: falls back to the EU-27 average, labelled


def test_open_models_need_a_source_link() -> None:
    assert all(m.source.startswith("https://") for m in reference.open_models())
    with pytest.raises(ValueError):
        reference.open_model_entry({"id": "x", "match": ["x"], "total": 7, "active": 7})
    with pytest.raises(ValueError):
        reference.open_model_entry({"id": "x", "match": ["x"], "total": 7, "active": 9, "source": "https://a"})


@pytest.mark.parametrize("name,expected", [
    ("eu.anthropic.claude-haiku-4-5-20251001-v1:0", ("claude-haiku-4-5-20251001", "eu")),
    ("bedrock/qwen.qwen3-coder-30b-a3b-v1:0", ("qwen3-coder-30b-a3b", None)),
    ("openai.gpt-oss-120b-1:0", ("gpt-oss-120b-1", None)),
    ("ollama_chat/qwen2.5-coder:1.5b", ("qwen2.5-coder:1.5b", None)),
    ("gpt-4o", ("gpt-4o", None)),
])
def test_normalise_model(name, expected) -> None:
    assert normalise_model(name) == expected


@pytest.mark.parametrize("model,protocol,tool,zone,basis", [
    ("anthropic.claude-sonnet-4-6", "anthropic.messages", "", "DEU", "region"),
    ("eu.anthropic.claude-sonnet-4-6", "openai.chat", "", "EU27", "inference_profile"),
    ("gpt-4.1-mini", "openai.chat", "", "SWE", "region"),
    ("gpt-5-mini", "openai.chat", "", "EU27", "deployment_type"),
    ("gpt-4o-global", "openai.chat", "", "WORLD", "deployment_type"),
    ("claude-sonnet-4-6", "anthropic.messages", "", "USA", "provider_default"),
    ("gpt-4o", "openai.chat", "", "USA", "provider_default"),
])
def test_placement(model, protocol, tool, zone, basis) -> None:
    placed = make_profile().place(model, protocol, tool)
    assert (placed.zone, placed.zone_basis) == (zone, basis)
    assert placed.zone_note


def test_local_model_uses_the_installation_country_or_warns() -> None:
    unset = make_profile().place("qwen2.5-coder:1.5b", "openai.chat")
    assert unset.zone == "EU27" and unset.zone_basis == "installation_not_set"
    assert "country-not-configured" in unset.warnings
    assert any("country is not configured" in p for p in make_profile().problems)
    placed = make_profile(installation={"country": "nld"}).place("qwen2.5-coder:1.5b", "openai.chat")
    assert (placed.zone, placed.zone_basis, placed.hardware) == ("NLD", "installation", "gpu")
    assert make_profile().place("whatever", "", "batch").hardware == "cpu"


def test_no_matching_deployment_is_unknown() -> None:
    placed = make_profile(deployments=[]).place("gpt-4o", "openai.chat")
    assert placed.zone is None and placed.zone_basis == "unknown"


@pytest.mark.parametrize("change,message", [
    ({"installation": {"country": "Germany"}}, "alpha-3"),
    ({"deployments": [{"provider": "nowhere"}]}, "unknown provider"),
    ({"deployments": [{"provider": "azure", "deployment_type": "anywhere"}]}, "deployment_type"),
    ({"deployments": [{"provider": "local", "hardware": "tpu"}]}, "hardware"),
    ({"grid": {"company_factors": {"DEU": {"gco2e_per_kwh": 300}}}}, "source"),
    ({"version": 2}, "version"),
])
def test_invalid_profiles_are_refused(change, message) -> None:
    with pytest.raises(ProfileError, match=message):
        make_profile(**change)


def test_unknown_region_is_reported() -> None:
    p = make_profile(deployments=[{"name": "x", "provider": "aws_bedrock", "region": "mars-1"}])
    assert any("mars-1" in problem for problem in p.problems)
    assert p.place("anything").zone is None


@pytest.mark.parametrize("name", ["default.yaml", "example-azure-onprem.yaml"])
def test_shipped_profiles_load(name) -> None:
    p = profile_mod.load(ROOT / "profiles" / name)
    assert p.deployments
    raw = yaml.safe_load((ROOT / "profiles" / name).read_text())
    assert raw["version"] == 1
