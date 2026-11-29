"""Every bank ticket: valid file, reference passes, bug-fix starter fails."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import yaml

from conformance_eval.llm import ReferenceModel, StarterModel
from conformance_eval.runner import grade
from conformance_eval.sandbox import LocalSandbox
from conformance_eval.suites import tickets

TICKETS = Path(__file__).resolve().parents[1] / "datasets" / "tickets"


def test_ticket_files_are_valid() -> None:
    tasks = tickets.load_dir(TICKETS)
    ids = [t.group for t in tasks]
    assert len(tasks) == 2 * len(set(ids)) >= 80
    assert {t.lang for t in tasks} == {"en", "hu"}
    assert {t.difficulty for t in tasks} == {"easy", "medium", "hard"}
    assert {t.language for t in tasks} == {"python", "sql"}
    for task in tasks:
        assert task.prompt.strip() and task.split_group == f"tickets/{task.group}"
    hu = next(t for t in tasks if t.task_id == "fix-pagination@hu")
    assert "A jelenlegi kód:" in hu.prompt and "```python" in hu.prompt


@pytest.mark.parametrize(
    "doc, message",
    [
        ([], "mapping"),
        ({"id": "x"}, "missing"),
        (
            {
                "id": "x",
                "title": "t",
                "category": "c",
                "difficulty": "extreme",
                "prompt": {"en": "a", "hu": "b"},
                "reference": "r",
                "tests": "t",
            },
            "difficulty",
        ),
        (
            {
                "id": "x",
                "title": "t",
                "category": "c",
                "difficulty": "easy",
                "prompt": {"en": "a"},
                "reference": "r",
                "tests": "t",
            },
            "en and hu",
        ),
        (
            {
                "id": "x",
                "title": "t",
                "category": "c",
                "difficulty": "easy",
                "prompt": {"en": "a", "hu": "b"},
                "reference": "r",
                "tests": "t",
                "language": "cobol",
            },
            "language",
        ),
    ],
)
def test_ticket_validation(doc: object, message: str) -> None:
    with pytest.raises(tickets.TicketError, match=message):
        tickets.parse(doc, "x.yaml")


async def test_references_pass_and_starters_fail() -> None:
    sandbox = LocalSandbox(8)
    tasks = [t for t in tickets.load_dir(TICKETS) if t.lang == "en"]
    reference, starter = ReferenceModel(), StarterModel()

    async def one(task: tickets.Task) -> list[str]:
        problems = []
        answer = await reference.complete("r", task, [], {})
        result = await grade(task, tickets.SUITE, answer.text, sandbox)
        if not result["passed"]:
            problems.append(f"{task.task_id}: reference fails {result}")
        if task.starter:
            answer = await starter.complete("s", task, [], {})
            if (await grade(task, tickets.SUITE, answer.text, sandbox))["passed"]:
                problems.append(f"{task.task_id}: starter passes")
        return problems

    problems = [p for result in await asyncio.gather(*(one(t) for t in tasks)) for p in result]
    assert problems == []


def test_yaml_files_load() -> None:
    for path in TICKETS.glob("*.yaml"):
        assert yaml.safe_load(path.read_text(encoding="utf-8"))["id"] == path.stem
