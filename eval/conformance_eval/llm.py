"""Model calls through LiteLLM, and stand-in models for checks that need no model."""

from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from .tasks import Task

RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 529}


@dataclass
class Completion:
    text: str
    finish_reason: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    latency_ms: float = 0.0
    answered_group: str = ""
    answered_model: str = ""
    reported_cost: float | None = None
    error: str | None = None
    attempts: int = 1
    extra: dict[str, Any] = field(default_factory=dict)


class Model(Protocol):
    async def complete(
        self, group: str, task: Task, messages: list[dict[str, str]], params: dict[str, Any]
    ) -> Completion: ...

    async def close(self) -> None: ...


def _usage(data: dict[str, Any]) -> tuple[int, int, int, int]:
    usage = data.get("usage") or {}
    details = usage.get("completion_tokens_details") or {}
    prompt_details = usage.get("prompt_tokens_details") or {}
    return (
        int(usage.get("prompt_tokens") or 0),
        int(usage.get("completion_tokens") or 0),
        int(details.get("reasoning_tokens") or 0),
        int(prompt_details.get("cached_tokens") or 0),
    )


class LiteLLMModel:
    """Calls one LiteLLM model group with fallbacks disabled, retrying rate limits and outages."""

    def __init__(
        self,
        url: str,
        key: str,
        timeout: float,
        attempts: int = 6,
        transport: httpx.AsyncBaseTransport | None = None,
        backoff: float = 1.0,
    ) -> None:
        self._client = httpx.AsyncClient(
            base_url=url,
            timeout=httpx.Timeout(timeout, connect=15.0),
            headers={"authorization": f"Bearer {key}"},
            transport=transport,
        )
        self._backoff = backoff
        self._attempts = attempts

    async def complete(
        self, group: str, task: Task, messages: list[dict[str, str]], params: dict[str, Any]
    ) -> Completion:
        body = {"model": group, "messages": messages, "disable_fallbacks": True, **params}
        error = ""
        for attempt in range(1, self._attempts + 1):
            started = time.perf_counter()
            try:
                resp = await self._client.post("/v1/chat/completions", json=body)
            except httpx.HTTPError as exc:
                error = f"{type(exc).__name__}: {exc}"[:300]
            else:
                latency = (time.perf_counter() - started) * 1000
                if resp.status_code == 200:
                    data = resp.json()
                    choice = (data.get("choices") or [{}])[0]
                    message = choice.get("message") or {}
                    inp, out, reasoning, cached = _usage(data)
                    cost = resp.headers.get("x-litellm-response-cost")
                    return Completion(
                        text=str(message.get("content") or ""),
                        finish_reason=str(choice.get("finish_reason") or ""),
                        input_tokens=inp,
                        output_tokens=out,
                        reasoning_tokens=reasoning,
                        cached_tokens=cached,
                        latency_ms=round(latency, 1),
                        answered_group=resp.headers.get("x-litellm-model-group", ""),
                        answered_model=resp.headers.get("x-litellm-model-name", ""),
                        reported_cost=float(cost) if cost else None,
                        attempts=attempt,
                    )
                error = f"HTTP {resp.status_code}: {resp.text[:300]}"
                if resp.status_code not in RETRY_STATUS:
                    return Completion(text="", error=error, attempts=attempt)
            if attempt < self._attempts:
                await asyncio.sleep(self._backoff * (min(60.0, 2**attempt) + random.uniform(0, 1)))
        return Completion(text="", error=error, attempts=self._attempts)

    async def close(self) -> None:
        await self._client.aclose()


class ReferenceModel:
    """Answers every task with its reference solution: the self-check of the graders."""

    async def complete(
        self, group: str, task: Task, messages: list[dict[str, str]], params: dict[str, Any]
    ) -> Completion:
        fence = "sql" if task.language == "sql" else "python"
        return Completion(text=f"```{fence}\n{task.reference}\n```", answered_group=group, answered_model="reference")

    async def close(self) -> None:
        return None


class StarterModel:
    """Answers with the unchanged starter code: a bug-fix ticket must fail it."""

    async def complete(
        self, group: str, task: Task, messages: list[dict[str, str]], params: dict[str, Any]
    ) -> Completion:
        fence = "sql" if task.language == "sql" else "python"
        return Completion(text=f"```{fence}\n{task.starter or ''}\n```", answered_group=group, answered_model="starter")

    async def close(self) -> None:
        return None
