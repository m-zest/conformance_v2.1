"""Evidence for failed answers: the raw answer, the code the grader ran, the grader's verdict and,
for each task, whether its reference solution passes in the sandbox today.

Writes inspection-<group>.md next to the run's report. Nothing is sent to a model: the answers come
from the cache and are graded again in the sandbox, so the file can be rebuilt by anyone.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .cache import Store
from .config import EvalConfig
from .extract import extract_code
from .runner import grade
from .sandbox import Sandbox, SandboxError
from .suites import registry
from .tasks import Task

RAW_LIMIT = 6000
CODE_LIMIT = 8000
TEST_LIMIT = 3000


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... ({len(text) - limit} more characters)"


def _fence(text: str, lang: str = "") -> str:
    fence = "````" if "```" in text else "```"
    return f"{fence}{lang}\n{text.rstrip()}\n{fence}"


def _failing_input(task: Task, message: str) -> str | None:
    """For EvalPlus: the input behind a message like 'input 130: got 1'."""
    inputs = task.grader.get("inputs")
    if not isinstance(inputs, list) or not message.startswith("input "):
        return None
    try:
        index = int(message.split()[1].rstrip(":"))
    except (IndexError, ValueError):
        return None
    if 0 <= index < len(inputs):
        return _clip(json.dumps(inputs[index], ensure_ascii=False, default=repr), 600)
    return None


def _responses(store: Store, group: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for record in store.data["responses"].values():
        if record.get("group") == group and int(record.get("sample") or 0) == 0:
            found[f"{record.get('suite')}/{record.get('task')}"] = record
    return found


async def _reference(task: Task, sandbox: Sandbox) -> str:
    if not task.reference:
        return "none published (tests only)"
    suite = registry()[task.suite]
    try:
        run = await sandbox.run(suite.build(task, task.reference))
    except SandboxError as exc:
        return f"sandbox error: {exc}"
    result = run.get("result") or {}
    if run.get("status") == "ok" and result.get("passed") is True:
        return "passes"
    return f"FAILS ({run.get('status')}, {result.get('error_type')}: {str(result.get('message'))[:200]})"


async def inspect(
    config: EvalConfig,
    sandbox: Sandbox,
    tasks: dict[str, Task],
    report_dir: Path,
    group: str,
    printer: Callable[[str], None] = print,
) -> Path:
    rows = json.loads((report_dir / "tasks.json").read_text(encoding="utf-8"))
    store = Store(config.cache_dir).load()
    answers = _responses(store, group)
    threshold = config.pass_threshold
    suites = registry()
    failed = [r for r in rows if r["pass_rate"].get(group, 0.0) < threshold]
    unsolved = [r for r in rows if r.get("label") == "none"]
    printer(f"Inspecting {len(failed)} failed answers of {group} and {len(unsolved)} tasks no ladder step passes")

    lines = [
        f"# Failed answers of {group}",
        "",
        f"Run `{report_dir.name}`, sandbox {sandbox.version}. Each answer comes from the cache and is graded "
        "again in the sandbox; the reference solution is run in the same sandbox.",
        "",
        "| Task | Passed by | Finish | Output tokens | Grader | Reference |",
        "|---|---|---|---|---|---|",
    ]
    details: list[str] = []
    for row in failed:
        uid = row["uid"]
        task = tasks.get(uid)
        record = answers.get(uid)
        if task is None or record is None:
            lines.append(f"| {uid} | | | | not found | |")
            continue
        text = str(record.get("text") or "")
        graded = await grade(task, suites[task.suite], text, sandbox)
        reference = await _reference(task, sandbox)
        others = [g.removeprefix("cand-") for g, v in row["pass_rate"].items() if g != group and v >= threshold]
        verdict = (
            f"{graded.get('status')} {graded.get('error_type') or ''} "
            f"{graded.get('tests_passed')}/{graded.get('tests_total')}"
        ).strip()
        lines.append(
            f"| {uid} | {', '.join(others) or 'none'} | {record.get('finish_reason')} | "
            f"{record.get('output_tokens')} | {verdict} | {reference} |"
        )
        code = extract_code(text, task.language, task.entry_point)
        message = str(graded.get("message") or "")
        block = [
            f"## {uid}",
            "",
            f"Passed by: {', '.join(others) or 'no other candidate'}. Finish reason `{record.get('finish_reason')}`, "
            f"{record.get('output_tokens')} output tokens, {text.count('```') // 2} code blocks in the answer.",
            "",
            f"Grader: `{verdict}`. Reference solution: {reference}.",
            "",
            "Message:",
            "",
            _fence(_clip(message, 1500)),
        ]
        failing = _failing_input(task, message)
        if failing:
            block += ["", "Failing input:", "", _fence(failing, "json")]
        block += [
            "",
            "<details><summary>Extracted code (what the grader ran)</summary>",
            "",
            _fence(_clip(code, CODE_LIMIT), task.language),
            "",
            "</details>",
            "",
            "<details><summary>Raw answer</summary>",
            "",
            _fence(_clip(text, RAW_LIMIT)),
            "",
            "</details>",
        ]
        tests = task.grader.get("test") or task.grader.get("tests")
        if isinstance(tests, str):
            block += [
                "",
                "<details><summary>Tests</summary>",
                "",
                _fence(_clip(tests, TEST_LIMIT), "python"),
                "",
                "</details>",
            ]
        details += ["", *block]

    lines += ["", "## Tasks no ladder step passes: reference check", ""]
    lines += ["| Task | Passed by any candidate | Reference |", "|---|---|---|"]
    for row in unsolved:
        task = tasks.get(row["uid"])
        reference = await _reference(task, sandbox) if task else "task not found"
        anyone = [g.removeprefix("cand-") for g, v in row["pass_rate"].items() if v >= threshold]
        lines.append(f"| {row['uid']} | {', '.join(anyone) or 'none'} | {reference} |")

    path = report_dir / f"inspection-{group}.md"
    path.write_text("\n".join(lines + details) + "\n", encoding="utf-8")
    printer(f"Written: {path}")
    return path
