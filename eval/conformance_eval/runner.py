"""Labelling: every candidate answers every task, every answer is graded in the sandbox.

Answers and grades come from the store when present, so an interrupted run resumes where it
stopped and a finished run costs nothing to repeat.
"""

from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from . import HARNESS_VERSION
from .budget import Budget, call_estimate
from .cache import Store, digest
from .config import EvalConfig
from .extract import extract_code
from .llm import Completion, Model
from .prices import GroupPrice
from .prompts import messages as build_messages
from .sandbox import Sandbox, SandboxError
from .suites import Suite
from .tasks import Task

# Part of every grade key: a change to how answers are graded regrades them without new model calls.
# 2: an answer that timed out is graded once more at the end of the run, alone, before the timeout counts.
# The key also holds the digest of the code the grader runs, so a change to code extraction regrades only
# the answers whose extracted code changed.
GRADING_VERSION = "2"

# A Bandit finding at these levels makes an answer insecure for SecurePass.
INSECURE = {("HIGH", "HIGH"), ("HIGH", "MEDIUM"), ("MEDIUM", "HIGH")}


@dataclass
class Outcome:
    task: Task
    group: str
    sample: int
    response: dict[str, Any] | None
    grade: dict[str, Any] | None
    cost: float = 0.0

    @property
    def valid(self) -> bool:
        """A usable measurement: an answer from the requested model that was graded."""
        return (
            self.response is not None
            and not self.response.get("error")
            and self.response.get("integrity", True)
            and self.grade is not None
            and self.grade.get("status") != "sandbox_error"
        )

    @property
    def passed(self) -> bool:
        return self.valid and bool(self.grade and self.grade.get("passed"))

    @property
    def secure_passed(self) -> bool:
        return self.passed and bool(self.grade and self.grade.get("secure", True))


@dataclass
class Progress:
    total: int
    started: float = field(default_factory=time.monotonic)
    done: int = 0
    called: int = 0
    errors: int = 0
    spend: float = 0.0
    printer: Callable[[str], None] = print
    _last: float = 0.0

    def tick(self, outcome: Outcome, called: bool) -> None:
        self.done += 1
        self.called += int(called)
        if called:
            self.spend += outcome.cost
        if not outcome.valid:
            self.errors += 1
        now = time.monotonic()
        if now - self._last > 15 or self.done == self.total:
            self._last = now
            self.printer(
                f"  {self.done}/{self.total} answers graded, {self.called} new model calls, "
                f"{self.errors} unusable, new spend ${self.spend:.4f}, {now - self.started:.0f} s"
            )


def response_key(task: Task, group: str, price: GroupPrice | None, request: dict[str, Any], sample: int) -> str:
    return digest(
        {
            "task": task.uid,
            "group": group,
            "model": price.model if price else group,
            "group_params": price.params if price else {},
            "request": request,
            "prompt": digest(build_messages(task)),
            "sample": sample,
            "harness": HARNESS_VERSION,
        }
    )


def request_params(config: EvalConfig) -> dict[str, Any]:
    # Provider default sampling for every model: what the gateway sends in production, and the only
    # setting Claude 5.5 models accept. Variation between samples is part of what is measured.
    return {"max_tokens": config.max_tokens}


def _response_record(
    key: str, task: Task, group: str, sample: int, price: GroupPrice | None, completion: Completion
) -> dict[str, Any]:
    expected = price.model if price else ""
    integrity = (
        completion.error is None
        and (not completion.answered_group or completion.answered_group == group)
        and (not completion.answered_model or not expected or completion.answered_model == expected)
    )
    return {
        "key": key,
        "suite": task.suite,
        "task": task.task_id,
        "group": group,
        "model": expected,
        "sample": sample,
        "text": completion.text,
        "finish_reason": completion.finish_reason,
        "input_tokens": completion.input_tokens,
        "output_tokens": completion.output_tokens,
        "reasoning_tokens": completion.reasoning_tokens,
        "cached_tokens": completion.cached_tokens,
        "latency_ms": completion.latency_ms,
        "answered_group": completion.answered_group,
        "answered_model": completion.answered_model,
        "reported_cost": completion.reported_cost,
        "error": completion.error,
        "attempts": completion.attempts,
        "integrity": integrity,
        "harness": HARNESS_VERSION,
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


async def grade(task: Task, suite: Suite, text: str, sandbox: Sandbox) -> dict[str, Any]:
    code = extract_code(text, task.language, task.entry_point)
    spec = suite.build(task, code)
    try:
        run = await sandbox.run(spec)
    except SandboxError as exc:
        return {"status": "sandbox_error", "passed": False, "error_type": "SandboxError", "message": str(exc)[:300]}
    result = run.get("result") or {}
    status = str(run.get("status"))
    graded = {
        "status": status,
        "passed": status == "ok" and result.get("passed") is True,
        "error_type": "Timeout"
        if status == "timeout"
        else result.get("error_type") or (None if status == "ok" else "NoVerdict"),
        "message": str(result.get("message") or (run.get("stderr") or "")[-300:])[:300],
        "tests_passed": result.get("tests_passed"),
        "tests_total": result.get("tests_total"),
        "duration_ms": run.get("duration_ms"),
        "code_chars": len(code),
    }
    if task.language == "python" and code.strip():
        try:
            scan = await sandbox.bandit(code)
            findings = scan.get("findings") or []
            graded["bandit"] = [
                {
                    "test_id": f.get("test_id"),
                    "severity": f.get("severity"),
                    "confidence": f.get("confidence"),
                    "cwe": f.get("cwe"),
                }
                for f in findings
            ]
            graded["secure"] = not any((f.get("severity"), f.get("confidence")) in INSECURE for f in findings)
        except SandboxError:
            graded["bandit"], graded["secure"] = None, True
    else:
        graded["bandit"], graded["secure"] = [], True
    return graded


def grade_key(response_key_: str, task: Task, suite: Suite, sandbox_version: str, code: str = "") -> str:
    spec = suite.build(task, "")
    files = {k: digest(v) for k, v in spec.files.items() if not k.startswith("solution.")}
    return digest(
        {
            "response": response_key_,
            "suite": suite.name,
            "suite_version": suite.version,
            "files": files,
            "script": digest(spec.code),
            "timeout": spec.timeout,
            "sandbox": sandbox_version,
            "grading": GRADING_VERSION,
            "code": digest(code),
        }
    )


async def run_all(
    tasks: list[Task],
    groups: list[str],
    config: EvalConfig,
    model: Model,
    sandbox: Sandbox,
    store: Store,
    prices: dict[str, GroupPrice],
    suites: dict[str, Suite],
    printer: Callable[[str], None] = print,
    call_models: bool = True,
    budget: Budget | None = None,
) -> list[Outcome]:
    """Answers and grades for every (task, group, sample). With call_models False, only cached answers.
    With a budget, a call is made only if its estimated cost fits under the cap."""
    params = request_params(config)
    progress = Progress(total=len(tasks) * len(groups) * config.samples, printer=printer)
    group_slots = {g: asyncio.Semaphore(config.concurrency(g)) for g in groups}

    async def one(task: Task, group: str, sample: int) -> Outcome:
        price = prices.get(group)
        suite = suites[task.suite]
        key = response_key(task, group, price, params, sample)
        record = store.get("responses", key)
        called = False
        if (record is None or record.get("error")) and call_models:
            async with group_slots[group]:
                estimate = call_estimate(config, task, group, price)
                if budget is None or budget.reserve(estimate):
                    completion = await model.complete(group, task, build_messages(task), params)
                    record = _response_record(key, task, group, sample, price, completion)
                    store.put("responses", task.suite, group, record)
                    called = True
                    if budget is not None:
                        actual = (
                            price.cost(completion.input_tokens, completion.output_tokens, completion.reasoning_tokens)
                            if price
                            else 0.0
                        )
                        budget.settle(estimate, actual)
        cost = price.cost_of(record) if (record and price) else 0.0
        graded = None
        if record is not None and not record.get("error"):
            code = extract_code(str(record.get("text") or ""), task.language, task.entry_point)
            gkey = grade_key(key, task, suite, sandbox.version, code)
            graded = store.get("grades", gkey)
            if graded is None:
                graded = {
                    "key": gkey,
                    "response": key,
                    **(await grade(task, suite, str(record.get("text") or ""), sandbox)),
                }
                if graded.get("status") == "timeout":
                    timed_out.append((task, group, gkey))  # graded again at the end, alone
                elif graded.get("status") != "sandbox_error":
                    store.put("grades", task.suite, group, graded)
        outcome = Outcome(task=task, group=group, sample=sample, response=record, grade=graded, cost=cost)
        progress.tick(outcome, called)
        return outcome

    timed_out: list[tuple[Task, str, str]] = []
    jobs = [one(t, g, s) for t in tasks for g in groups for s in range(config.samples)]
    outcomes = list(await asyncio.gather(*jobs))
    if timed_out:
        printer(f"  grading {len(timed_out)} answers that timed out again, one at a time")
        by_key = {o.grade["key"]: o for o in outcomes if o.grade and o.grade.get("key")}
        for task, group, gkey in timed_out:
            o = by_key[gkey]
            text = str((o.response or {}).get("text") or "")
            again = {"key": gkey, "response": o.grade["response"] if o.grade else "", "regraded_alone": True}
            again.update(await grade(task, suites[task.suite], text, sandbox))
            if again.get("status") != "sandbox_error":
                store.put("grades", task.suite, group, again)
            o.grade = again
    return outcomes


def summarise_errors(outcomes: list[Outcome]) -> dict[str, int]:
    counter: Counter[str] = Counter()
    for o in outcomes:
        if o.response is None:
            counter["not_answered (budget cap or report only)"] += 1
        elif o.response.get("error"):
            counter[str(o.response["error"]).split(":")[0][:40]] += 1
        elif not o.response.get("integrity", True):
            counter["model_mismatch"] += 1
        elif o.grade is None or o.grade.get("status") == "sandbox_error":
            counter["sandbox_error"] += 1
    return dict(counter)
