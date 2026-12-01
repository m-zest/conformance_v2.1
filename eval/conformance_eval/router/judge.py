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
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any, Protocol

from ..cache import Store
from ..llm import Completion, LiteLLMModel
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


MAX_TASK_CHARS = 12_000  # long issues are cut, the same way for every judge call


def judge_messages(text: str) -> list[dict[str, str]]:
    """The rubric and the task text only (no harness prompt), as the router sees it."""
    return [{"role": "system", "content": RUBRIC}, {"role": "user", "content": f"Task:\n\n{text[:MAX_TASK_CHARS]}"}]


class Judged(Protocol):
    uid: str
    text: str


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


def estimate(tasks: Sequence[Judged], price: GroupPrice, chars_token: float) -> dict[str, Any]:
    chars = [sum(len(m["content"]) for m in judge_messages(t.text)) for t in tasks]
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


class DirectModel:
    """Calls a model through the LiteLLM Python SDK with the group's parameters from the tiers file,
    for running the judge without the LiteLLM proxy. Credentials come from the environment."""

    def __init__(self, price: GroupPrice, attempts: int = 4) -> None:
        self.params = {k: v for k, v in price.params.items() if k != "model"}
        self.model = price.model
        self.attempts = attempts

    async def complete(self, messages_: list[dict[str, str]], params: dict[str, Any]) -> Completion:
        import litellm

        error = ""
        for attempt in range(1, self.attempts + 1):
            try:
                resp = await litellm.acompletion(model=self.model, messages=messages_, **{**self.params, **params})
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:300]
                await asyncio.sleep(2**attempt)
                continue
            data = resp.model_dump()
            usage = data.get("usage") or {}
            details = usage.get("completion_tokens_details") or {}
            return Completion(
                text=str((data["choices"][0].get("message") or {}).get("content") or ""),
                input_tokens=int(usage.get("prompt_tokens") or 0),
                output_tokens=int(usage.get("completion_tokens") or 0),
                reasoning_tokens=int(details.get("reasoning_tokens") or 0),
                attempts=attempt,
            )
        return Completion(text="", error=error, attempts=self.attempts)


class ProxyModel:
    def __init__(self, group: str, url: str, key: str) -> None:
        self.group = group
        self.client = LiteLLMModel(url, key, 120)

    async def complete(self, messages_: list[dict[str, str]], params: dict[str, Any]) -> Completion:
        return await self.client.complete(self.group, None, messages_, params)  # type: ignore[arg-type]

    async def close(self) -> None:
        await self.client.close()


async def run(
    tasks: Sequence[Judged],
    group: str,
    price: GroupPrice,
    model: DirectModel | ProxyModel,
    out_root: Path,
    cap_usd: float,
    params: dict[str, Any] | None = None,
    concurrency: int = 8,
) -> Path:
    spent = 0.0
    verdicts: dict[str, dict[str, Any]] = {}
    lock = asyncio.Lock()
    sem = asyncio.Semaphore(concurrency)

    async def one(task: Judged) -> None:
        nonlocal spent
        async with sem:
            async with lock:
                if spent >= cap_usd:
                    return
            c = await model.complete(judge_messages(task.text), {"max_tokens": 1024, **(params or {})})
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
        if isinstance(model, ProxyModel):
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
                "params": {"max_tokens": 1024, **(params or {})},
                "max_task_chars": MAX_TASK_CHARS,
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
