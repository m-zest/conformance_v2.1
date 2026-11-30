"""Bank tickets: realistic work for a bank's developers, in English and Hungarian, with unit tests.

Each file in datasets/tickets/ is one ticket with a prompt in both languages, an optional starter
(the code to fix or change), a reference solution and tests. Every ticket becomes two tasks,
<id>@en and <id>@hu, in the same split group. The self-check proves that the reference passes and
that the starter of a bug-fix ticket fails.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from ..config import EvalConfig, SuiteConfig
from ..harness import script
from ..tasks import DIFFICULTIES, Task
from . import RunSpec, Suite

VERSION = "1"
REQUIRED = ("id", "title", "category", "task_type", "difficulty", "prompt", "reference", "tests")
STARTER_LEAD = {"en": "The current code:", "hu": "A jelenlegi kód:"}


class TicketError(ValueError):
    pass


def parse(doc: Any, source: str = "") -> dict[str, Any]:
    if not isinstance(doc, dict):
        raise TicketError(f"{source}: a ticket must be a mapping")
    missing = [k for k in REQUIRED if not doc.get(k)]
    if missing:
        raise TicketError(f"{source}: missing {', '.join(missing)}")
    if doc["difficulty"] not in DIFFICULTIES[:3]:
        raise TicketError(f"{source}: difficulty must be easy, medium or hard")
    if doc["task_type"] not in ("bug_fix", "refactor", "feature"):
        raise TicketError(f"{source}: task_type must be bug_fix, refactor or feature")
    if doc["task_type"] in ("bug_fix", "refactor") and not doc.get("starter"):
        raise TicketError(f"{source}: a {doc['task_type']} ticket needs the starter code to change")
    prompts = doc["prompt"]
    if not isinstance(prompts, dict) or set(prompts) != {"en", "hu"}:
        raise TicketError(f"{source}: prompt needs en and hu")
    if doc.get("language", "python") not in ("python", "sql"):
        raise TicketError(f"{source}: language must be python or sql")
    return doc


def _prompt(ticket: dict[str, Any], lang: str) -> str:
    text = str(ticket["prompt"][lang]).strip()
    starter = ticket.get("starter")
    if starter:
        fence = "sql" if ticket.get("language") == "sql" else "python"
        text += f"\n\n{STARTER_LEAD[lang]}\n\n```{fence}\n{str(starter).strip()}\n```"
    return text


def load_dir(directory: Path) -> list[Task]:
    tasks = []
    for path in sorted(directory.glob("*.yaml")):
        ticket = parse(yaml.safe_load(path.read_text(encoding="utf-8")), path.name)
        for lang in ("en", "hu"):
            tasks.append(
                Task(
                    suite="tickets",
                    task_id=f"{ticket['id']}@{lang}",
                    prompt=_prompt(ticket, lang),
                    reference=str(ticket["reference"]),
                    language=str(ticket.get("language", "python")),
                    entry_point=ticket.get("entry_point"),
                    difficulty=str(ticket["difficulty"]),
                    category=str(ticket["category"]),
                    task_type=str(ticket["task_type"]),
                    lang=lang,
                    group=str(ticket["id"]),
                    starter=str(ticket["starter"]) if ticket.get("starter") else None,
                    grader={"tests": str(ticket["tests"])},
                    metadata={"title": ticket["title"]},
                )
            )
    return tasks


def load(config: EvalConfig, suite: SuiteConfig) -> list[Task]:
    return load_dir(config.datasets_dir / "tickets")


def build(task: Task, code: str) -> RunSpec:
    name = "solution.sql" if task.language == "sql" else "solution.py"
    return RunSpec(
        code=script("tickets_main"), files={name: code, "tests.py": task.grader["tests"]}, timeout=60.0, memory_mb=2048
    )


SUITE = Suite("tickets", load, build, VERSION)
