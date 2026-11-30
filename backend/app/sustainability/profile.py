"""Installation profile: where the models behind each request run, and the installation's own figures.

A profile (profiles/default.yaml, or the file SUSTAINABILITY_PROFILE names) lists deployments. The first
deployment whose match fits a request decides the provider and region, and so the grid zone whose
emission factor applies. Every placement says how its zone was chosen, so the console can label it.
"""
from __future__ import annotations

import fnmatch
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from . import reference
from .reference import EU_AVERAGE, WORLD, OpenModel

log = logging.getLogger("conformance.sustainability")

# EcoLogits provider names for the direct APIs that have no region choice.
ECOLOGITS_PROVIDER = {"openai": "openai", "anthropic": "anthropic", "mistral": "mistralai", "google": "google_genai"}
AZURE_TYPES = ("regional", "data_zone_eu", "data_zone_us", "global")
HARDWARE = ("gpu", "cpu")
ISO3 = re.compile(r"^[A-Z]{3}$")

# Prefixes that routers and clouds put in front of a model name.
_ROUTER_PREFIX = re.compile(r"^(bedrock|azure|azure_ai|openai|anthropic|vertex_ai|gemini|mistral|ollama|ollama_chat|"
                            r"local|hosted_vllm|together_ai|groq)/")
_PROFILE_PREFIX = re.compile(r"^(eu|us|apac|global|jp|au|ca)\.")
_VENDOR_PREFIX = re.compile(r"^(anthropic|openai|qwen|mistral|meta|amazon|cohere|ai21|deepseek|google)\.")
_VERSION_SUFFIX = re.compile(r"(-v\d+(:\d+)?|:\d+)$")


class ProfileError(ValueError):
    pass


def normalise_model(name: str) -> tuple[str, str | None]:
    """(normalised name, Bedrock cross-region prefix or None): 'eu.anthropic.claude-x-v1:0' -> ('claude-x', 'eu')."""
    text = (name or "").strip().lower()
    text = _ROUTER_PREFIX.sub("", text)
    prefix = None
    match = _PROFILE_PREFIX.match(text)
    if match:
        prefix = match.group(1)
        text = text[match.end():]
    text = _VENDOR_PREFIX.sub("", text)
    text = _VERSION_SUFFIX.sub("", text)
    return text, prefix


@dataclass(frozen=True)
class Placement:
    """Where a request's model runs, and how that was decided."""

    deployment: str
    provider: str
    zone: str | None                # ISO 3166-1 alpha-3, EU27 or WORLD; None when it cannot be decided
    zone_basis: str                 # configured | region | inference_profile | deployment_type |
                                    # provider_default | installation | installation_not_set | unknown
    zone_note: str
    region: str | None = None
    hardware: str | None = None
    company_energy: dict[str, Any] | None = None
    ecologits_provider: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass
class Profile:
    path: str
    country: str | None
    cpu_server_watts: float | None
    power_sampler_url: str | None
    hourly: str
    company_factors: dict[str, dict[str, Any]]
    electricitymaps_zones: dict[str, str]
    deployments: list[dict[str, Any]]
    regions: dict[str, dict[str, Any]]
    models: tuple[OpenModel, ...]
    problems: list[str] = field(default_factory=list)   # configuration warnings shown in the console

    def region_table(self, provider: str) -> dict[str, Any]:
        return self.regions.get(provider) or {}

    def deployment_for(self, model: str, protocol: str, tool: str) -> dict[str, Any] | None:
        raw = (model or "").lower()
        name, _ = normalise_model(model)
        for dep in self.deployments:
            m = dep.get("match") or {}
            patterns = [p.lower() for p in m.get("models") or []]
            if patterns and not any(fnmatch.fnmatch(raw, p) or fnmatch.fnmatch(name, p) for p in patterns):
                continue
            if m.get("protocol") and not (protocol or "").lower().startswith(str(m["protocol"]).lower()):
                continue
            if m.get("tools") and tool not in m["tools"]:
                continue
            return dep
        return None

    def place(self, model: str, protocol: str = "", tool: str = "") -> Placement:
        dep = self.deployment_for(model, protocol, tool)
        if dep is None:
            return Placement(deployment="", provider="unknown", zone=None, zone_basis="unknown",
                             zone_note="No deployment in the profile matches this model")
        _, bedrock_prefix = normalise_model(model)
        provider = str(dep["provider"])
        table = self.region_table(provider)
        base = {"deployment": str(dep.get("name") or provider), "provider": provider,
                "region": dep.get("region"), "hardware": dep.get("hardware"),
                "company_energy": dep.get("company_energy"),
                "ecologits_provider": ECOLOGITS_PROVIDER.get(provider)}
        label = table.get("label", provider)

        if dep.get("country"):   # stated in the profile for this deployment
            zone = str(dep["country"]).upper()
            return Placement(**base, zone=zone, zone_basis="configured",
                             zone_note=f"{base['deployment']}: {_zone_label(zone)}, set in the profile")
        if table.get("requires_country"):
            return Placement(**base, zone=None, zone_basis="unknown",
                             zone_note=f"{base['deployment']}: no country set in the profile", warnings=("region-unknown",))
        if table.get("installation_country"):
            if self.country:
                return Placement(**base, zone=self.country, zone_basis="installation",
                                 zone_note=f"Installation country {self.country}")
            return Placement(**base, zone=EU_AVERAGE, zone_basis="installation_not_set",
                             zone_note="Installation country not configured: EU-27 average used",
                             warnings=("country-not-configured",))
        if table.get("provider_default"):
            zone = _provider_default_zone(base["ecologits_provider"])
            return Placement(**base, zone=zone, zone_basis="provider_default",
                             zone_note=f"{label}: EcoLogits provider default ({zone or 'unknown'})")
        if provider == "aws_bedrock" and bedrock_prefix:
            zone = (table.get("inference_profiles") or {}).get(bedrock_prefix)
            if zone:
                return Placement(**base, zone=zone, zone_basis="inference_profile",
                                 zone_note=f"{label} cross-region inference profile '{bedrock_prefix}.': "
                                           f"{_zone_label(zone)}")
        if provider == "azure":
            kind = str(dep.get("deployment_type") or "regional")
            if kind != "regional":
                zone = (table.get("deployment_types") or {}).get(kind)
                return Placement(**base, zone=zone, zone_basis="deployment_type",
                                 zone_note=f"{label}, {kind.replace('_', ' ')} deployment: {_zone_label(zone)}")
        region = dep.get("region")
        zone = (table.get("regions") or {}).get(region) if region else None
        if zone:
            return Placement(**base, zone=zone, zone_basis="region", zone_note=f"{label} {region}: {zone}")
        return Placement(**base, zone=None, zone_basis="unknown",
                         zone_note=f"{label}: region {region or '(none)'} is not in the region table",
                         warnings=("region-unknown",))


def _zone_label(zone: str | None) -> str:
    return {EU_AVERAGE: "EU-27 average", WORLD: "world average"}.get(zone or "", zone or "unknown")


def _provider_default_zone(ecologits_provider: str | None) -> str | None:
    if not ecologits_provider:
        return None
    from ecologits.tracers.utils import PROVIDER_CONFIG_MAP

    config = PROVIDER_CONFIG_MAP.get(ecologits_provider)
    return config.datacenter_location if config else None


def _merge_regions(extra: dict[str, Any]) -> dict[str, dict[str, Any]]:
    merged = {k: dict(v) for k, v in reference.regions().items()}
    for provider, items in (extra or {}).items():
        entry = merged.setdefault(provider, {"label": provider, "regions": {}})
        entry["regions"] = {**(entry.get("regions") or {}), **(items or {})}
    return merged


def validate(raw: dict[str, Any], path: str) -> Profile:
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ProfileError(f"{path}: a profile is a mapping with version: 1")
    inst = raw.get("installation") or {}
    grid = raw.get("grid") or {}
    problems: list[str] = []
    factors = reference.grid_factors()

    country = inst.get("country")
    if country is not None:
        country = str(country).upper()
        if not ISO3.match(country):
            raise ProfileError(f"{path}: installation.country must be an ISO 3166-1 alpha-3 code such as DEU")
        if country not in factors and country not in (grid.get("company_factors") or {}):
            problems.append(f"No yearly grid factor for {country}: the EU-27 average is used, labelled.")
    watts = inst.get("cpu_server_watts")
    if watts is not None and float(watts) <= 0:
        raise ProfileError(f"{path}: installation.cpu_server_watts must be positive")

    company: dict[str, dict[str, Any]] = {}
    for zone, item in (grid.get("company_factors") or {}).items():
        zone = str(zone).upper()
        if not isinstance(item, dict) or float(item.get("gco2e_per_kwh", -1)) < 0 or not item.get("source"):
            raise ProfileError(f"{path}: company factor {zone} needs gco2e_per_kwh (>= 0) and a source")
        company[zone] = {"gco2e_per_kwh": float(item["gco2e_per_kwh"]), "source": str(item["source"]),
                         "year": item.get("year")}

    regions = _merge_regions(raw.get("regions") or {})
    deployments = list(raw.get("deployments") or [])
    for i, dep in enumerate(deployments):
        where = f"{path}: deployment {i + 1} ({dep.get('name', '?')})"
        provider = dep.get("provider")
        if provider not in regions:
            raise ProfileError(f"{where}: unknown provider {provider!r}; known: {', '.join(sorted(regions))}")
        table = regions[provider]
        if table.get("regions") and dep.get("region") and dep["region"] not in table["regions"]:
            problems.append(f"{where}: region {dep['region']} is not in the region table; add it under regions:.")
        if dep.get("country") is not None:
            country_value = str(dep["country"]).upper()
            if not (ISO3.match(country_value) or country_value in (EU_AVERAGE, WORLD)):
                raise ProfileError(f"{where}: country must be an ISO 3166-1 alpha-3 code, EU27 or WORLD")
        if table.get("requires_country") and not dep.get("country"):
            problems.append(f"{where}: provider 'other' needs a country (ISO code, EU27 or WORLD).")
        if provider == "azure" and str(dep.get("deployment_type") or "regional") not in AZURE_TYPES:
            raise ProfileError(f"{where}: deployment_type must be one of {', '.join(AZURE_TYPES)}")
        if dep.get("hardware") is not None and dep["hardware"] not in HARDWARE:
            raise ProfileError(f"{where}: hardware must be gpu or cpu")
        energy = dep.get("company_energy")
        if energy is not None and (float(energy.get("wh_per_1k_output_tokens", -1)) < 0 or not energy.get("source")):
            raise ProfileError(f"{where}: company_energy needs wh_per_1k_output_tokens (>= 0) and a source")
        if provider == "local" and not country:
            problems.append("The installation country is not configured: local and on-premises models use the "
                            "EU-27 average, labelled. Set installation.country in the profile.")
    models = (*reference.open_models(), *(reference.open_model_entry(m) for m in raw.get("models") or []))
    return Profile(path=path, country=country, cpu_server_watts=float(watts) if watts else None,
                   power_sampler_url=inst.get("power_sampler_url") or None, hourly=str(grid.get("hourly", "auto")),
                   company_factors=company,
                   electricitymaps_zones={str(k).upper(): str(v) for k, v in (grid.get("electricitymaps_zones") or {}).items()},
                   deployments=deployments, regions=regions, models=tuple(models),
                   problems=sorted(set(problems)))


def default_path() -> Path:
    here = Path(__file__).resolve()
    for root in (here.parents[2], here.parents[3]):   # /srv in the image, the repository root in a checkout
        candidate = root / "profiles" / "default.yaml"
        if candidate.exists():
            return candidate
    return here.parents[3] / "profiles" / "default.yaml"


def load(path: str | Path | None = None) -> Profile:
    file = Path(path or os.getenv("SUSTAINABILITY_PROFILE") or default_path())
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ProfileError(f"cannot read the sustainability profile {file}: {exc}") from exc
    return validate(raw, str(file))


@lru_cache(maxsize=1)
def active() -> Profile | ProfileError:
    """The installation's profile, or the error that stops it from loading (shown in the console)."""
    try:
        profile = load()
    except ProfileError as exc:
        log.error("%s", exc)
        return exc
    except Exception as exc:   # a broken installation must switch the figures off, never stop the gateway
        log.exception("the sustainability profile could not be loaded")
        return ProfileError(f"{type(exc).__name__}: {exc}")
    for problem in profile.problems:
        log.warning("sustainability profile: %s", problem)
    return profile
