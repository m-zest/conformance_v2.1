"""Conformance difficulty router as a LiteLLM classifier plugin.

LiteLLM 1.109.1 lets the complexity router (`auto_router/complexity_router`) delegate the tier choice
to a plugin: `classifier_type: custom` plus `classifier_plugin: <module>.<instance>`, resolved next to
the proxy config file. LiteLLM then dispatches to the models configured for that tier. See
config.conformance-plugin.example.yaml in this folder.

This file has no dependency beyond the Python standard library, so it runs in any LiteLLM image. It
loads a router trained by the evaluation (`eval/reports/latest-router-<run>/router.json`), computes
the class probabilities, applies tau (the quality dial), and returns a LiteLLM tier:
light -> SIMPLE, medium -> MEDIUM, heavy -> COMPLEX.

The feature code below must match eval/conformance_eval/router/features.py exactly; the test
eval/tests/test_litellm_plugin.py checks that on every pilot task.

Settings (environment variables):
  CONFORMANCE_ROUTER_MODEL   path to router.json (default: router.json next to this file)
  CONFORMANCE_ROUTER_TAU     overrides the tau stored in router.json
The request may name its task type in metadata `conformance_task_type` (bug_fix, refactor, feature,
function, contest); without it the task-type features are zero.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from pathlib import Path
from typing import Any

log = logging.getLogger("conformance.router")

CLASSES = ("light", "medium", "heavy")
TIER_FOR_CLASS = {"light": "SIMPLE", "medium": "MEDIUM", "heavy": "COMPLEX"}

# ---- features: keep identical to eval/conformance_eval/router/features.py ----------------------
TASK_TYPES = ("bug_fix", "refactor", "feature", "function", "contest")

_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)
_DEF = re.compile(r"^\s*(async\s+def|def|class)\s+\w+", re.M)
_FILE = re.compile(r"\b[\w/.-]+\.(py|sql|js|ts|java|cs|go|yaml|json)\b")
_BULLET = re.compile(r"^\s*([-*]|\d+[.)])\s+", re.M)
_BIG_NUMBER = re.compile(r"10\^\d|10\*\*\d|\b\d{5,}\b|2\s*\\?times\s*10")
_EXAMPLE = re.compile(r">>>|\bexample\b|\bpélda\b|sample input|\binput\b.*\boutput\b", re.I | re.S)

KEYWORDS: dict[str, tuple[str, ...]] = {
    "kw_fix": ("fix", "bug", "error", "crash", "wrong", "broken", "javít", "hiba"),
    "kw_refactor": ("refactor", "clean up", "without changing behaviour", "readab", "átír", "átalakít"),
    "kw_add": ("add", "implement", "create", "build", "write", "support", "írj", "készíts", "adj hozzá"),
    "kw_concurrency": ("thread", "async", "concurren", "race", "deadlock", "lock", "parallel", "párhuzamos"),
    "kw_security": ("inject", "security", "secure", "unsafe", "travers", "hash", "token", "sanitize", "biztonság"),
    "kw_data": ("sql", "query", "table", "join", "migration", "database"),
    "kw_algorithm": ("optimi", "complexity", "efficient", "graph", "shortest", "dynamic programming", "o(n"),
    "kw_numeric": ("round", "decimal", "interest", "precision", "float", "kamat", "kerekít"),
    "kw_edge": ("edge case", "must not", "should not", "unless", "except", "kivéve", "nem lehet"),
    # Scope vocabulary: words that describe how much work is asked, not how a benchmark is formatted.
    "kw_scope_rewrite": ("rewrite", "port ", "migrate", "migration", "convert", "translate", "replace the"),
    "kw_scope_build": ("library", "package", "framework", "mvp", "engine", "service", "platform", "sdk", "cli"),
    "kw_scope_wide": ("across", "every", "entire", "whole", "all the", "throughout", "codebase", "modules",
                      "architecture", "split", "restructure", "re-architect"),
    "kw_scope_small": ("typo", "one line", "off by one", "off-by-one", "minor", "small", "rename", "wrong value",
                       "returns", "should return", "instead of"),
}


def _log(n: float) -> float:
    return math.log1p(max(n, 0.0))


def extract(text: str, task_type: str = "") -> dict[str, float]:
    lower = text.lower()
    code = "\n".join(_FENCE.findall(text))
    prose = _FENCE.sub(" ", text)
    feats: dict[str, float] = {
        "log_chars": _log(len(text)),
        "log_prose_words": _log(len(prose.split())),
        "log_code_lines": _log(code.count("\n")),
        "code_share": len(code) / max(len(text), 1),
        "definitions": float(len(_DEF.findall(code))),
        "files_mentioned": float(len(set(_FILE.findall(text)))),
        "requirements": float(len(_BULLET.findall(prose))),
        "big_numbers": float(len(_BIG_NUMBER.findall(text))),
        "has_examples": 1.0 if _EXAMPLE.search(text) else 0.0,
        "hungarian": 1.0 if re.search(r"[őűáéíóú]", lower) else 0.0,
        "sql": 1.0 if re.search(r"\bselect\b|\bcreate table\b|\bsql\b", lower) else 0.0,
    }
    for name, words in KEYWORDS.items():
        feats[name] = float(sum(lower.count(w) for w in words) > 0)
    for t in TASK_TYPES:
        feats[f"type_{t}"] = 1.0 if task_type == t else 0.0
    return feats


# ---- model: the inference half of eval/conformance_eval/router/model.py, without numpy -----------
def _sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


class Router:
    def __init__(self, data: dict[str, Any], tau: float | None = None) -> None:
        if data.get("kind") != "ordinal-logistic":
            raise ValueError("router.json is not an ordinal-logistic router")
        self.features: list[str] = list(data["features"])
        self.mean: list[float] = data["mean"]
        self.scale: list[float] = data["scale"]
        self.weights: list[list[float]] = data["weights"]
        self.bias: list[float] = data["bias"]
        self.constant: list[float | None] = data["constant"]
        self.tau = float(data["tau"] if tau is None else tau)

    def probabilities(self, feats: dict[str, float]) -> list[float]:
        z = [(feats.get(f, 0.0) - m) / s for f, m, s in zip(self.features, self.mean, self.scale, strict=True)]
        above = []
        for k in range(2):
            constant = self.constant[k]
            if constant is not None:
                above.append(float(constant))
            else:
                above.append(_sigmoid(sum(w * x for w, x in zip(self.weights[k], z, strict=True)) + self.bias[k]))
        p_gt_small = above[0]
        p_gt_medium = min(above[1], p_gt_small)
        return [1 - p_gt_small, p_gt_small - p_gt_medium, p_gt_medium]

    def decide(self, probs: list[float]) -> str:
        """The smallest class whose probability of being enough reaches tau."""
        total = 0.0
        for cls, p in zip(CLASSES, probs, strict=True):
            total += p
            if total >= self.tau - 1e-12:
                return cls
        return CLASSES[-1]


def _text(messages: Any) -> str:
    """The request's user text (system prompts excluded), as the router was trained on task text."""
    parts = []
    for m in messages or ():
        if not isinstance(m, dict) or m.get("role") == "system":
            continue
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            parts.extend(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return "\n\n".join(p for p in parts if p)


class ConformanceClassifier:
    """LiteLLM ClassifierPlugin: `async classify(context) -> tier name | None`."""

    def __init__(self, model_path: str | None = None, tau: float | None = None) -> None:
        path = Path(model_path or os.getenv("CONFORMANCE_ROUTER_MODEL") or Path(__file__).with_name("router.json"))
        env_tau = os.getenv("CONFORMANCE_ROUTER_TAU")
        self.router = Router(
            json.loads(path.read_text(encoding="utf-8")),
            tau if tau is not None else (float(env_tau) if env_tau else None),
        )

    def decide(self, text: str, task_type: str = "") -> tuple[str, list[float]]:
        probs = self.router.probabilities(extract(text, task_type))
        return self.router.decide(probs), probs

    async def classify(self, context: Any) -> str | None:
        text = _text(getattr(context, "structured_messages", None))
        if not text:
            return None  # nothing to judge: LiteLLM's classifier_fallback decides
        metadata = getattr(context, "metadata", None) or {}
        task_type = str(metadata.get("conformance_task_type", "")) if hasattr(metadata, "get") else ""
        cls, probs = self.decide(text, task_type)
        # LiteLLM records only the tier; the class probabilities and tau go to this log.
        log.info(
            "conformance_router class=%s tau=%.2f p_small=%.3f p_medium=%.3f p_large=%.3f",
            cls,
            self.router.tau,
            *probs,
        )
        return TIER_FOR_CLASS[cls]


def _load() -> ConformanceClassifier | None:
    try:
        return ConformanceClassifier()
    except FileNotFoundError:
        return None  # imported without a model (tests); the proxy config check then reports it


router = _load()
