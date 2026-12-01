"""LLM-as-judge baseline: a cheap model labels each task light, medium or heavy, zero-shot.

The judge reads the same request text as the router and a rubric written from OTP's definitions. It is
a baseline for the trained classifier: if a cheap model asked once does as well, the classifier is not
worth it.

This is a paid run. `estimate()` prices it from measured token counts and makes no call; `run()` calls
the model only when asked, with a spending cap.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any

from ..cache import Store
from ..llm import LiteLLMModel
from ..prices import GroupPrice
from ..prompts import messages
from ..tasks import Task
from .model import CLASSES

RUBRIC = """You label software tasks by scope, the amount of work they ask for.

light: a small bug fix or edit, or a short self-contained function (a few lines of change).
medium: a feature or function of moderate size, or a change across a few functions in one module.
heavy: a large piece of work, for example a library MVP, a major refactor, or a rewrite in another
language.

Judge the scope of the work asked for, not how hard it is to think about. Reply with JSON only:
{"label": "light" | "medium" | "heavy"}"""

OUTPUT_TOKEN_SCENARIOS = (100, 300, 800)  # per call; a short JSON answer, plus reasoning for reasoning models


def judge_messages(task: Task) -> list[dict[str, str]]:
    text = "\n\n".join(m["content"] for m in messages(task))
    return [{"role": "system", "content": RUBRIC}, {"role": "user", "content": f"Task:\n\n{text}"}]


def parse(text: str) -> str | None:
    match = re.search(r"\{[^{}]*\}", text or "")
    if match:
        try:
            label = str(json.loads(match.group(0)).get("label", "")).strip().lower()
            if label in CLASSES:
                return label
        except (ValueError, AttributeError):
            pass
    words = re.findall(r"\b(light|medium|heavy)\b", (text or "").lower())
    return words[-1] if words else None


def chars_per_token(store: Store, group: str, tasks: dict[str, Task]) -> float | None:
    """Measured characters per input token for a model: prompt characters over the input tokens the
    provider reported for its cached answers."""
    ratios = []
    for r in store.data["responses"].values():
        task = tasks.get(f"{r.get('suite')}/{r.get('task')}")
        if r.get("group") == group and r.get("input_tokens") and task is not None:
            ratios.append(sum(len(m["content"]) for m in messages(task)) / int(r["input_tokens"]))
    return mean(ratios) if ratios else None


def estimate(tasks: list[Task], price: GroupPrice, chars_token: float) -> dict[str, Any]:
    chars = [sum(len(m["content"]) for m in judge_messages(t)) for t in tasks]
    input_tokens = sum(c / chars_token for c in chars)
    rows = []
    for out in OUTPUT_TOKEN_SCENARIOS:
        total = price.cost(int(input_tokens), out * len(tasks))
        rows.append({"output_tokens_per_call": out, "usd": round(total, 4)})
    return {
        "group": price.group,
        "model": price.model,
        "calls": len(tasks),
        "chars_per_token": round(chars_token, 2),
        "input_tokens": int(input_tokens),
        "price_per_mtok": {"input": price.input_per_mtok, "output": price.output_per_mtok},
        "scenarios": rows,
    }


async def run(
    tasks: list[Task],
    group: str,
    price: GroupPrice,
    url: str,
    key: str,
    out_root: Path,
    cap_usd: float,
    params: dict[str, Any] | None = None,
    concurrency: int = 8,
) -> Path:
    model = LiteLLMModel(url, key, 120)
    spent = 0.0
    verdicts: dict[str, dict[str, Any]] = {}
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)

    async def one(task: Task) -> None:
        nonlocal spent
        async with sem:
            async with lock:
                if spent >= cap_usd:
                    return
            c = await model.complete(group, task, judge_messages(task), {"max_tokens": 1024, **(params or {})})
            cost = price.cost(c.input_tokens, c.output_tokens, c.reasoning_tokens)
            async with lock:
                spent += cost
                verdicts[task.uid] = {
                    "label": parse(c.text) if not c.error else None,
                    "error": c.error or None,
                    "input_tokens": c.input_tokens,
                    "output_tokens": c.output_tokens,
                    "reasoning_tokens": c.reasoning_tokens,
                    "cost_usd": cost,
                }

    try:
        await asyncio.gather(*(one(t) for t in tasks))
    finally:
        await model.close()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = out_root / f"{stamp}-judge"
    out.mkdir(parents=True, exist_ok=True)
    (out / "verdicts.json").write_text(
        json.dumps(
            {
                "group": group,
                "model": price.model,
                "rubric": RUBRIC,
                "spent_usd": spent,
                "cap_usd": cap_usd,
                "verdicts": verdicts,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    latest = out_root / "latest-judge"
    if latest.exists():
        shutil.rmtree(latest)
    shutil.copytree(out, latest)
    return out
