"""LiteLLM's complexity_router as a baseline, with no model calls.

LiteLLM (1.94 and later, Auto Routing, beta) ships `auto_router/complexity_router`. Its two local
classifiers need no model call: `heuristic` (weighted keyword and length scoring) and `heuristic_v2`
(success probabilities from a bundled artifact, threshold 0.75 by default). Both are run here on the
same request messages our router sees, with LiteLLM's default settings.

LiteLLM has four tiers; our ladder has three. Mapping: SIMPLE to light, MEDIUM to medium, COMPLEX and
REASONING to heavy. LiteLLM is an optional dependency: without it the baseline is skipped and the
report says so.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

TIER_TO_STEP = {"SIMPLE": "light", "MEDIUM": "medium", "COMPLEX": "heavy", "REASONING": "heavy"}
CLASSIFIERS = ("heuristic", "heuristic_v2")
_TIERS = {"SIMPLE": "s", "MEDIUM": "m", "COMPLEX": "l", "REASONING": "l"}


def version() -> str | None:
    try:
        from importlib.metadata import version as v

        return v("litellm")
    except Exception:
        return None


def _split(messages: Sequence[dict[str, str]]) -> tuple[str, str | None]:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system") or None
    user = "\n\n".join(m["content"] for m in messages if m["role"] != "system")
    return user, system


def classify(all_messages: Sequence[Sequence[dict[str, str]]]) -> dict[str, list[str]] | None:
    """Ladder step chosen by each LiteLLM classifier, per request; None when LiteLLM is not installed."""
    try:
        from litellm.router_strategy.complexity_router.complexity_router import ComplexityRouter
    except ImportError:
        return None
    out: dict[str, list[str]] = {}
    for name in CLASSIFIERS:
        router: Any = ComplexityRouter("baseline", None, {"tiers": _TIERS, "classifier_type": name})
        steps = []
        for msgs in all_messages:
            user, system = _split(msgs)
            if name == "heuristic":
                tier = router.classify(user, system)[0]
            else:
                tier = router._classify_with_heuristic_v2(user).tier
            steps.append(TIER_TO_STEP[tier.value if hasattr(tier, "value") else str(tier)])
        out[name] = steps
    return out
