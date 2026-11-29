"""The whole pipeline on a few bank tickets with stand-in models: labels, baselines, report, cache, secrets."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from conftest import copy_tickets

from conformance_eval import config as config_module
from conformance_eval.cli import labelling, main
from conformance_eval.llm import Completion, LiteLLMModel
from conformance_eval.runner import Outcome, _response_record
from conformance_eval.tasks import Task

TICKETS = ["luhn-check", "fix-pagination", "annuity-schedule", "transfer-race", "sql-monthly-totals", "netting"]


class Staged:
    """A stand-in: the small ladder step solves easy tasks, medium solves medium ones, large everything."""

    level: ClassVar[dict[str, int]] = {"cand-haiku-5-5-low": 1, "cand-gpt-oss-120b": 2, "cand-sonnet-5-5-high": 3}
    rank: ClassVar[dict[str, int]] = {"easy": 1, "medium": 2, "hard": 3}

    def __init__(self) -> None:
        self.calls = 0

    async def complete(
        self, group: str, task: Task, messages: list[dict[str, str]], params: dict[str, Any]
    ) -> Completion:
        self.calls += 1
        ok = self.rank[task.difficulty] <= self.level.get(group, 2)
        code = task.reference if ok else (task.starter or "def broken():\n    return None\n")
        fence = "sql" if task.language == "sql" else "python"
        return Completion(
            text=f"```{fence}\n{code}\n```",
            input_tokens=400,
            output_tokens=150 * self.level.get(group, 2),
            reasoning_tokens=20,
            latency_ms=500.0 * self.level.get(group, 2),
            answered_group=group,
        )

    async def close(self) -> None:
        return None


async def test_quick_run_end_to_end(root: Path) -> None:
    copy_tickets(root, TICKETS)
    cfg = config_module.load(root=root)
    model = Staged()
    path = await labelling(cfg, "quick", local=True, model=model, suites_only=["tickets"])
    assert model.calls == 12 * len(cfg.candidates) * cfg.samples
    results = json.loads((path / "results.json").read_text())
    assert results["source"] == "simulator" and results["run"] == "quick"
    assert results["tasks"]["total"] == 12 and results["labels"]["distribution"] == {
        "small": 6,
        "medium": 2,
        "large": 4,
    }
    names = [s["name"] for s in results["strategies"]]
    assert "oracle" in names and "keyword rule" in names and "always cand-sonnet-5-5-high" in names
    oracle = next(s for s in results["strategies"] if s["name"] == "oracle")
    large = next(s for s in results["strategies"] if s["kind"] == "baseline")
    assert oracle["pass_at_1"]["mean"] == large["pass_at_1"]["mean"] == 1.0
    assert 0 < oracle["cost_saved"] < 1 and oracle["routing"]["accuracy"] == 1.0
    report = (path / "report.md").read_text()
    assert "Not a measurement" in report and (path / "pareto.png").exists() and (path / "pass_rates.png").exists()
    assert (root / "reports" / "latest-quick" / "report.md").exists()
    assert list((root / "cache" / "responses" / "tickets").glob("*.jsonl.gz"))

    again = Staged()
    await labelling(cfg, "quick", local=True, model=again, suites_only=["tickets"])
    assert again.calls == 0  # everything came from the cache


def test_check_cache_command(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    import conformance_eval.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "ROOT", root)
    assert main(["check-cache", "--config", str(root / "config" / "eval.yaml")]) == 0


async def test_litellm_client_parses_retries_and_flags_mismatch() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(request.content)
        assert body["disable_fallbacks"] is True and request.headers["authorization"] == "Bearer sk-test"
        if calls["n"] == 1:
            return httpx.Response(429, text="slow down")
        if body["model"] == "cand-bad":
            return httpx.Response(400, json={"error": "no such model"})
        return httpx.Response(
            200,
            headers={
                "x-litellm-model-group": "other-group",
                "x-litellm-model-name": "m1",
                "x-litellm-response-cost": "0.0012",
            },
            json={
                "choices": [{"message": {"content": "```python\nx = 1\n```"}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 30,
                    "completion_tokens_details": {"reasoning_tokens": 20},
                },
            },
        )

    model = LiteLLMModel("http://litellm", "sk-test", 30, attempts=3, transport=httpx.MockTransport(handler), backoff=0)
    task = Task(suite="s", task_id="t", prompt="p", reference="", grader={})
    completion = await model.complete("cand-a", task, [{"role": "user", "content": "p"}], {"max_tokens": 10})
    assert completion.output_tokens == 30 and completion.reasoning_tokens == 20 and completion.attempts == 2
    assert completion.reported_cost == 0.0012 and completion.answered_model == "m1"
    record = _response_record("k", task, "cand-a", 0, None, completion)
    assert record["integrity"] is False  # LiteLLM answered from another group
    outcome = Outcome(task=task, group="cand-a", sample=0, response=record, grade={"passed": True, "status": "ok"})
    assert not outcome.valid and not outcome.passed
    failed = await model.complete("cand-bad", task, [{"role": "user", "content": "p"}], {})
    assert failed.error and failed.error.startswith("HTTP 400")
    await model.close()
