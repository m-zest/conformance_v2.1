"""Features of a coding request, from its text only.

Only what a gateway sees in a real request is used: the instruction, the code it contains, and the
task type when the source provides one. No benchmark identity (suite, task id) is used, so a router
trained here can be applied to another organisation's data.
"""

from __future__ import annotations

import math
import re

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
    "kw_scope_wide": (
        "across",
        "every",
        "entire",
        "whole",
        "all the",
        "throughout",
        "codebase",
        "modules",
        "architecture",
        "split",
        "restructure",
        "re-architect",
    ),
    "kw_scope_small": (
        "typo",
        "one line",
        "off by one",
        "off-by-one",
        "minor",
        "small",
        "rename",
        "wrong value",
        "returns",
        "should return",
        "instead of",
    ),
}


def _log(n: float) -> float:
    return math.log1p(max(n, 0.0))


def extract(text: str, task_type: str = "") -> dict[str, float]:
    """Numeric features of one request."""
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


FEATURE_NAMES = tuple(extract("").keys())
