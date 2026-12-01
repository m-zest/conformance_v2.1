"""Evaluation settings: config/eval.yaml plus environment variables set by docker-compose.routing.yml."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
LADDER_STEPS = ("light", "medium", "heavy")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class SuiteConfig:
    name: str
    size: int | None  # None means every task
    pilot: int
    options: dict[str, Any] = field(default_factory=dict)

    @property
    def source(self) -> dict[str, str] | None:
        source = self.options.get("source")
        return source if isinstance(source, dict) else None


@dataclass(frozen=True)
class EvalConfig:
    seed: int
    samples: int
    pass_threshold: float
    max_tokens: int
    request_timeout: float
    concurrency_per_group: int
    sandbox_parallel: int
    candidates: tuple[str, ...]
    ladder: dict[str, str]
    splits: dict[str, float]
    suites: dict[str, SuiteConfig]
    root: Path = ROOT
    litellm_url: str = "http://litellm:4000"
    litellm_key: str = ""
    sandbox_url: str = "http://sandbox:8080"
    sandbox_token: str = ""
    tiers_file: str = "/etc/litellm/config.yaml"
    tiers_name: str = ""
    max_usd: float = 10.0
    concurrency_overrides: dict[str, int] = field(default_factory=dict)
    max_attempts: int = 9
    output_estimate: dict[str, int] = field(default_factory=dict)
    pilot: dict[str, Any] = field(default_factory=dict)
    escalation: str | None = None  # a stronger group tried only on the tasks no candidate passes
    escalation_share: float = 0.2  # expected share of such tasks, for the cost estimate
    defects: dict[str, str] = field(default_factory=dict)  # uid -> why the benchmark task is wrong
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def for_pilot(self) -> EvalConfig:
        """The pilot's settings: fewer samples, tasks and candidates (config/eval.yaml, pilot)."""
        pilot = self.pilot
        if not pilot:
            return self
        candidates = tuple(pilot.get("candidates") or self.candidates)
        ladder = dict(pilot.get("ladder") or self.ladder)
        if set(ladder.values()) - set(candidates):
            raise ConfigError("the pilot ladder must use pilot candidates")
        per_suite = pilot.get("tasks_per_suite")
        suites = {name: replace(s, pilot=int(per_suite)) if per_suite else s for name, s in self.suites.items()}
        return replace(
            self,
            samples=int(pilot.get("samples", self.samples)),
            candidates=candidates,
            ladder=ladder,
            suites=suites,
            escalation=pilot.get("escalation"),
        )

    def concurrency(self, group: str) -> int:
        return max(1, self.concurrency_overrides.get(group, self.concurrency_per_group))

    def output_tokens(self, group: str) -> int:
        estimate = self.output_estimate
        if group.endswith("-high"):
            return int(estimate.get("high_effort", 6000))
        if "gpt-oss" in group:
            return int(estimate.get("gpt_oss", 3000))
        return int(estimate.get("default", 2000))

    @property
    def datasets_dir(self) -> Path:
        return self.root / "datasets"

    @property
    def cache_dir(self) -> Path:
        return self.root / "cache"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    @property
    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.raw, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def source(self) -> str:
        """simulator for the simulator tiers, otherwise the name of the tier configuration."""
        name = self.tiers_name or Path(self.tiers_file).name
        return "simulator" if "simulator" in name else name.removesuffix(".yaml").replace("config.", "") or "live"


def load(path: Path | None = None, root: Path | None = None) -> EvalConfig:
    base = root or ROOT
    file = path or base / "config" / "eval.yaml"
    try:
        raw = yaml.safe_load(file.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read {file}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"{file} must be a mapping")
    candidates = tuple(raw.get("candidates") or ())
    ladder = dict(raw.get("ladder") or {})
    if set(ladder) != set(LADDER_STEPS):
        raise ConfigError("ladder needs exactly light, medium and heavy")
    missing = [g for g in ladder.values() if g not in candidates]
    if missing:
        raise ConfigError(f"ladder groups must be candidates: {', '.join(missing)}")
    splits = {k: float(v) for k, v in (raw.get("splits") or {}).items()}
    if set(splits) != {"train", "calibration", "test"} or abs(sum(splits.values()) - 1) > 1e-6:
        raise ConfigError("splits needs train, calibration and test shares that add up to 1")
    suites = {}
    for name, opts in (raw.get("suites") or {}).items():
        opts = dict(opts or {})
        size = opts.pop("size", "all")
        suites[name] = SuiteConfig(
            name=name, size=None if size == "all" else int(size), pilot=int(opts.pop("pilot", 30)), options=opts
        )
    budget = dict(raw.get("budget") or {})
    max_usd = float(os.getenv("EVAL_MAX_USD") or budget.get("max_usd", 10))
    if max_usd <= 0:
        raise ConfigError("the budget must be more than 0 USD")
    escalation = dict(raw.get("escalation") or {})
    escalation_group = escalation.get("candidate")
    if escalation_group in candidates:
        raise ConfigError("the escalation candidate must not also be a regular candidate")
    samples = int(raw.get("samples", 3))
    if samples < 1:
        raise ConfigError("samples must be at least 1")
    return EvalConfig(
        seed=int(raw.get("seed", 2026)),
        samples=samples,
        pass_threshold=float(raw.get("pass_threshold", 0.66)),
        max_tokens=int(raw.get("max_tokens", 16000)),
        request_timeout=float(raw.get("request_timeout_seconds", 600)),
        concurrency_per_group=int(raw.get("concurrency_per_group", 6)),
        sandbox_parallel=int(raw.get("sandbox_parallel", 4)),
        candidates=candidates,
        ladder=ladder,
        splits=splits,
        suites=suites,
        root=base,
        litellm_url=os.getenv("LITELLM_URL", "http://litellm:4000").rstrip("/"),
        litellm_key=os.getenv("LITELLM_MASTER_KEY", ""),
        sandbox_url=os.getenv("SANDBOX_URL", "http://sandbox:8080").rstrip("/"),
        sandbox_token=os.getenv("SANDBOX_TOKEN", ""),
        tiers_file=os.getenv("EVAL_TIERS_FILE", "/etc/litellm/config.yaml"),
        tiers_name=os.getenv("EVAL_TIERS_NAME", ""),
        max_usd=max_usd,
        concurrency_overrides={str(k): int(v) for k, v in (raw.get("concurrency_overrides") or {}).items()},
        max_attempts=int(raw.get("max_attempts", 9)),
        output_estimate=dict(budget.get("output_tokens_estimate") or {}),
        pilot=dict(raw.get("pilot") or {}),
        escalation=str(escalation_group) if escalation_group else None,
        escalation_share=float(escalation.get("expected_share", 0.2)),
        defects={str(k): str(v) for k, v in (raw.get("defects") or {}).items()},
        raw=raw,
    )
