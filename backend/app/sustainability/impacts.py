"""The impact of one request: energy, location-based CO2e, water and resources, with the method used.

Paths, decided per request:
  company_provided  the deployment declares its own energy per 1,000 output tokens
  measured          a local GPU model with a power sampler reading
  estimated         EcoLogits for models in its repository; EcoLogits' formula with the published size
                    for open-weight models; duration x configured power for CPU-only local inference
  not_estimable     everything else, with the reason

Usage CO2e is energy x the grid factor chosen in grid.py, so the factor (and its source and year) is the
one stored and shown. Embodied CO2e (hardware manufacturing) comes from EcoLogits where it applies.
"""
from __future__ import annotations

import logging
import re
import warnings
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

from .grid import GridFactor
from .profile import Placement, Profile, normalise_model
from .reference import EU_AVERAGE, WORLD, OpenModel

log = logging.getLogger("conformance.sustainability")


def _quiet_ecologits() -> None:
    """EcoLogits logs a warning per request; Conformance stores those warnings on each row instead."""
    from ecologits.log import logger as ecologits_logger

    ecologits_logger.setLevel(logging.ERROR)

# EcoLogits namespaces (model ID prefix) for its internal provider names.
_NAMESPACE = {"openai": "openai", "anthropic": "anthropic", "mistralai": "mistralai", "google_genai": "google",
              "cohere": "cohere"}
_SEARCH = ("anthropic", "openai", "mistralai", "google_genai", "cohere")
_ZONE_FOR_ECOLOGITS = {EU_AVERAGE: "EEE", WORLD: "WOR"}
_DATE = re.compile(r"-\d{8}$")
_DOT_VERSION = re.compile(r"(?<=\d)\.(?=\d)")


def ecologits_version() -> str:
    from importlib.metadata import version

    return version("ecologits")


@dataclass
class RequestFacts:
    """What the recorder knows about a finished request."""

    request_id: str
    model: str
    protocol: str
    tool: str
    source: str                 # gateway, or a connector for observed tools
    action: str
    output_tokens: int
    input_tokens: int
    latency_s: float
    tokens_estimated: bool = False


@dataclass
class Measurement:
    """Energy read from a power sampler for one request (already shared out between overlapping requests)."""

    energy_kwh: float
    detail: str


@dataclass
class Impact:
    method: str
    method_detail: str = ""
    reason: str = ""
    deployment: str = ""
    provider: str = ""
    zone: str | None = None
    zone_basis: str = ""
    zone_note: str = ""
    grid_basis: str | None = None
    grid_gco2e_per_kwh: float | None = None
    grid_source: str | None = None
    grid_year: int | None = None
    grid_note: str | None = None
    grid_time: str | None = None
    energy_kwh_min: float | None = None
    energy_kwh_max: float | None = None
    gwp_usage_kg_min: float | None = None
    gwp_usage_kg_max: float | None = None
    gwp_embodied_kg_min: float | None = None
    gwp_embodied_kg_max: float | None = None
    gwp_kg_min: float | None = None
    gwp_kg_max: float | None = None
    water_l_min: float | None = None
    water_l_max: float | None = None
    adpe_kg_min: float | None = None
    adpe_kg_max: float | None = None
    pe_mj_min: float | None = None
    pe_mj_max: float | None = None
    ecologits_version: str | None = None
    model_key: str | None = None
    size_source: str | None = None
    warnings: list[str] = field(default_factory=list)
    tokens_estimated: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _range(value: Any) -> tuple[float, float]:
    if value is None:
        return 0.0, 0.0
    if hasattr(value, "min") and hasattr(value, "max"):
        return float(value.min), float(value.max)
    return float(value), float(value)


def _apply_grid(impact: Impact, grid: GridFactor) -> None:
    impact.grid_basis, impact.grid_gco2e_per_kwh = grid.basis, grid.gco2e_per_kwh
    impact.grid_source, impact.grid_year, impact.grid_note, impact.grid_time = grid.source, grid.year, grid.note, grid.time
    lo, hi = impact.energy_kwh_min or 0.0, impact.energy_kwh_max or 0.0
    impact.gwp_usage_kg_min, impact.gwp_usage_kg_max = lo * grid.kg_per_kwh, hi * grid.kg_per_kwh
    emb_lo, emb_hi = impact.gwp_embodied_kg_min or 0.0, impact.gwp_embodied_kg_max or 0.0
    impact.gwp_kg_min = impact.gwp_usage_kg_min + emb_lo
    impact.gwp_kg_max = impact.gwp_usage_kg_max + emb_hi


def _candidates(name: str) -> list[str]:
    names = [name, _DATE.sub("", name), _DOT_VERSION.sub("-", name), _DATE.sub("", _DOT_VERSION.sub("-", name)),
             name.removesuffix("-latest")]
    return list(dict.fromkeys(n for n in names if n))


@lru_cache(maxsize=512)
def find_in_ecologits(name: str, preferred: str | None) -> tuple[str, str] | None:
    """(internal provider, registered name) of a model EcoLogits can estimate through its text API."""
    _quiet_ecologits()
    from ecologits.model_repository import models as repository

    providers = [p for p in (preferred, *_SEARCH) if p in _NAMESPACE]
    for provider in dict.fromkeys(providers):
        for candidate in _candidates(name):
            if repository.find_model(provider=provider, model_name=candidate) is not None:
                return provider, candidate
    return None


def find_open_model(name: str, profile: Profile) -> OpenModel | None:
    import fnmatch

    return next((m for m in profile.models if any(fnmatch.fnmatch(name, p) for p in m.match)), None)


def _not_estimable(base: Impact, reason: str) -> Impact:
    base.method, base.reason = "not_estimable", reason
    return base


def _ecologits_estimate(base: Impact, found: tuple[str, str], facts: RequestFacts) -> Impact:
    from ecologits.estimations.text import text_impacts

    provider, registered = found
    zone = _ZONE_FOR_ECOLOGITS.get(base.zone or "", base.zone)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = text_impacts(f"{_NAMESPACE[provider]}/{registered}", max(facts.input_tokens, 0), facts.output_tokens,
                           provider=_NAMESPACE[provider], datacenter_location=zone,
                           request_latency=facts.latency_s if facts.latency_s > 0 else None)
    if out.errors:
        return _not_estimable(base, "; ".join(str(e.message) for e in out.errors))
    base.method, base.method_detail = "estimated", f"EcoLogits {ecologits_version()}"
    base.model_key = f"{provider}/{registered}"
    _fill(base, out)
    base.warnings += [w.code for w in out.warnings or []]
    return base


def _open_model_estimate(base: Impact, model: OpenModel, facts: RequestFacts) -> Impact:
    from ecologits.electricity_mix_repository import electricity_mixes
    from ecologits.impacts.llm import compute_llm_impacts
    from ecologits.tracers.utils import PROVIDER_CONFIG_MAP

    zone = _ZONE_FOR_ECOLOGITS.get(base.zone or "", base.zone or "WOR")
    mix = electricity_mixes.find_electricity_mix(zone=zone) or electricity_mixes.find_electricity_mix(zone="WOR")
    hosting = PROVIDER_CONFIG_MAP["huggingface_hub"]   # EcoLogits' defaults for open models served in the cloud
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = compute_llm_impacts(
            model_active_parameter_count=model.active, model_total_parameter_count=model.total,
            output_token_count=facts.output_tokens, if_electricity_mix_adpe=mix.adpe, if_electricity_mix_pe=mix.pe,
            if_electricity_mix_gwp=mix.gwp, if_electricity_mix_wue=mix.wue, datacenter_pue=hosting.datacenter_pue,
            datacenter_wue=hosting.datacenter_wue,
            request_latency=facts.latency_s if facts.latency_s > 0 else None)
    base.method = "estimated"
    base.method_detail = f"EcoLogits {ecologits_version()} formula, size from the model card"
    base.model_key, base.size_source = model.id, model.source
    _fill(base, out)
    return base


def _fill(base: Impact, out: Any) -> None:
    base.energy_kwh_min, base.energy_kwh_max = _range(out.energy.value)
    base.gwp_embodied_kg_min, base.gwp_embodied_kg_max = _range(out.embodied.gwp.value)
    base.water_l_min, base.water_l_max = _range(getattr(out, "wcf", None) and out.wcf.value)
    base.adpe_kg_min, base.adpe_kg_max = _range(out.adpe.value)
    base.pe_mj_min, base.pe_mj_max = _range(out.pe.value)
    base.ecologits_version = ecologits_version()


def compute(facts: RequestFacts, placement: Placement, profile: Profile, grid: GridFactor | None,
            measurement: Measurement | None = None) -> Impact | None:
    """The impact of one request, or None for a request that never reached a model (blocked)."""
    if facts.action == "blocked":
        return None
    base = Impact(method="not_estimable", deployment=placement.deployment, provider=placement.provider,
                  zone=placement.zone, zone_basis=placement.zone_basis, zone_note=placement.zone_note,
                  warnings=list(placement.warnings), tokens_estimated=facts.tokens_estimated)
    if facts.source != "gateway":
        return _not_estimable(base, "Observed tool: the vendor reports no token counts or model")
    if facts.output_tokens <= 0:
        return _not_estimable(base, "No output tokens were recorded for this request")
    if placement.zone is None or grid is None:
        return _not_estimable(base, placement.zone_note or "No grid zone for this request")

    name, _ = normalise_model(facts.model)
    if placement.company_energy:
        per_1k = float(placement.company_energy["wh_per_1k_output_tokens"])
        energy = per_1k * facts.output_tokens / 1000 / 1000
        base.method = "company_provided"
        base.method_detail = f"Company-provided energy: {per_1k:g} Wh per 1,000 output tokens " \
                             f"({placement.company_energy['source']})"
        base.energy_kwh_min = base.energy_kwh_max = energy
        base.warnings.append("embodied-not-included")
        _apply_grid(base, grid)
        return base

    if placement.provider == "local" and placement.hardware == "cpu":
        if not profile.cpu_server_watts or facts.latency_s <= 0:
            return _not_estimable(base, "CPU-only local inference needs installation.cpu_server_watts in the profile")
        energy = profile.cpu_server_watts * facts.latency_s / 3_600_000
        base.method = "estimated"
        base.method_detail = f"Request duration x configured server power ({profile.cpu_server_watts:g} W)"
        base.energy_kwh_min = base.energy_kwh_max = energy
        base.warnings.append("embodied-not-included")
        _apply_grid(base, grid)
        return base

    if placement.provider == "local" and measurement is not None:
        base.method, base.method_detail = "measured", measurement.detail
        base.energy_kwh_min = base.energy_kwh_max = measurement.energy_kwh
        base.warnings.append("embodied-not-included")
        _apply_grid(base, grid)
        return base

    found = find_in_ecologits(name, placement.ecologits_provider)
    if found is not None:
        result = _ecologits_estimate(base, found, facts)
    else:
        model = find_open_model(name, profile)
        if model is None:
            return _not_estimable(base, f"Model '{facts.model}' is not in EcoLogits and has no published size in "
                                        "the profile")
        result = _open_model_estimate(base, model, facts)
    if result.method == "not_estimable":
        return result
    if placement.provider == "local":
        result.warnings.append("local-estimated-without-power-reading")
    _apply_grid(result, grid)
    return result
