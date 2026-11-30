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

    level: ClassVar[dict[str, int]] = {
        "cand-qwen3-coder-30b": 1,
        "cand-gpt-oss-120b": 2,
        "cand-sonnet-4-6": 3,
        "cand-sonnet-4-6-high": 3,
    }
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
    path = await labelling(cfg, "quick", local=True, model=model, suites_only=["tickets"], yes=True)
    pilot = cfg.for_pilot()
    assert pilot.samples == 1 and "cand-sonnet-4-6-high" not in pilot.candidates
    assert model.calls == 12 * len(pilot.candidates) * pilot.samples
    results = json.loads((path / "results.json").read_text())
    assert results["source"] == "simulator" and results["run"] == "quick"
    # Ladder small = gpt-oss-20b (the cheapest candidate); the simulator's 20b answers every task the
    # 120b answers, so no task needs the medium step.
    assert results["tasks"]["total"] == 12 and results["labels"]["distribution"] == {
        "small": 8,
        "large": 4,
    }
    names = [s["name"] for s in results["strategies"]]
    assert "perfect router (ceiling)" in names and "keyword rule" in names and "always cand-sonnet-4-6" in names
    oracle = next(s for s in results["strategies"] if s["kind"] == "oracle")
    large = next(s for s in results["strategies"] if s["kind"] == "baseline")
    assert oracle["pass_at_1"]["mean"] == large["pass_at_1"]["mean"] == 1.0
    assert 0 < oracle["cost_saved"] < 1 and oracle["routing"]["accuracy"] == 1.0
    report = (path / "report.md").read_text()
    assert "Not a measurement" in report and (path / "pareto.png").exists() and (path / "pass_rates.png").exists()
    assert (root / "reports" / "latest-quick" / "report.md").exists()
    assert list((root / "cache" / "responses" / "tickets").glob("*.jsonl.gz"))

    again = Staged()
    await labelling(cfg, "quick", local=True, model=again, suites_only=["tickets"], yes=True)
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


async def test_budget_cap_stops_the_run(root: Path) -> None:
    from dataclasses import replace

    copy_tickets(root, TICKETS)
    cfg = replace(config_module.load(root=root), max_usd=0.05)
    model = Staged()
    path = await labelling(cfg, "quick", local=True, model=model, suites_only=["tickets"], yes=True)
    results = json.loads((path / "results.json").read_text())
    assert results["budget"]["stopped"] and results["budget"]["calls_not_made"] > 0
    assert results["budget"]["spent_usd"] <= 0.05
    assert model.calls < 12 * len(cfg.for_pilot().candidates)
    assert "Stopped at the spending cap" in (path / "report.md").read_text()
    assert "Tasks passed per suite" in (path / "report.md").read_text()


def test_estimate_and_confirmation(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from conformance_eval.budget import Estimate
    from conformance_eval.cache import Store
    from conformance_eval.cli import confirm, estimate
    from conformance_eval.prices import load_groups
    from conformance_eval.suites import tickets

    copy_tickets(root, TICKETS)
    cfg = config_module.load(root=root).for_pilot()
    tasks = tickets.load_dir(root / "datasets" / "tickets")
    prices, _ = load_groups(cfg.tiers_file)
    plan = estimate(cfg, tasks, Store(root / "cache"), prices)
    assert sum(plan.calls.values()) == len(tasks) * len(cfg.candidates)
    sonnet = plan.usd["cand-sonnet-4-6"]
    assert sonnet > plan.usd["cand-qwen3-coder-30b"] * 10 and plan.total > 0
    lines = Estimate(plan.calls, plan.cached, {k: v * 1000 for k, v in plan.usd.items()}).lines(prices, 10)
    assert any("above the cap" in line for line in lines)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert confirm("go? ") is False
    monkeypatch.setenv("EVAL_MAX_USD", "3.5")
    assert config_module.load(root=root).max_usd == 3.5
    assert config_module.load(root=root).output_tokens("cand-sonnet-4-6-high") == 6000
    assert config_module.load(root=root).output_tokens("cand-gpt-oss-20b") == 3000
    assert config_module.load(root=root).concurrency("cand-sonnet-4-6") == 2
    assert config_module.load(root=root).concurrency("cand-gpt-oss-20b") == 6


class WeakLarge(Staged):
    """Sonnet without high effort solves only medium tasks, so hard tasks go to the escalation group."""

    level: ClassVar[dict[str, int]] = {**Staged.level, "cand-sonnet-4-6": 2}


async def test_escalation_runs_only_on_unsolved_tasks(root: Path) -> None:
    copy_tickets(root, TICKETS)
    cfg = config_module.load(root=root)
    assert cfg.escalation == "cand-sonnet-4-6-high" and cfg.escalation not in cfg.candidates
    model = WeakLarge()
    path = await labelling(cfg, "full", local=True, model=model, suites_only=["tickets"], yes=True)
    results = json.loads((path / "results.json").read_text())
    esc = results["escalation"]
    hard = results["labels"]["distribution"].get("none", 0)
    assert hard and esc["tasks"] == hard and esc["solved"] == hard and esc["cost_usd"] > 0
    assert model.calls == 12 * len(cfg.candidates) * cfg.samples + hard * cfg.samples
    assert "## Escalation" in (path / "report.md").read_text()


class SlowOnce:
    """A sandbox stand-in whose first `slow` runs time out, as under heavy load."""

    version = "test"

    def __init__(self, slow: int) -> None:
        self.slow = slow
        self.runs = 0

    async def run(self, spec: Any) -> dict[str, Any]:
        self.runs += 1
        if self.runs <= self.slow:
            return {"status": "timeout", "result": {}}
        return {"status": "ok", "result": {"passed": True, "tests_passed": 1, "tests_total": 1}}

    async def bandit(self, code: str) -> dict[str, Any]:
        return {"findings": []}

    async def close(self) -> None:
        return None


async def test_timeouts_are_graded_again_alone(root: Path) -> None:
    from conformance_eval.cache import Store
    from conformance_eval.cli import load_tasks
    from conformance_eval.prices import load_groups
    from conformance_eval.runner import run_all
    from conformance_eval.suites import registry

    copy_tickets(root, ["luhn-check"])
    cfg = config_module.load(root=root).for_pilot()
    tasks = load_tasks(cfg, ["tickets"])["tickets"]
    prices, _ = load_groups(cfg.tiers_file)
    lines: list[str] = []
    outcomes = await run_all(
        tasks,
        ["cand-sonnet-4-6"],
        cfg,
        Staged(),
        SlowOnce(len(tasks)),
        Store(root / "cache"),
        prices,
        registry(),
        printer=lines.append,
    )
    assert all(o.passed and o.grade and o.grade["regraded_alone"] for o in outcomes)
    assert any("timed out again" in line for line in lines)
