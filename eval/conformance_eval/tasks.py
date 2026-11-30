"""The unit of the evaluation: one coding task with a prompt, a reference solution and tests."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

DIFFICULTIES = ("easy", "medium", "hard", "unknown")
# What the developer asks for. bug_fix, refactor and feature are the work the router is built for;
# function (a standalone function from a specification) and contest (competitive programming) are
# public benchmark tasks kept as a smaller share.
TASK_TYPES = ("bug_fix", "refactor", "feature", "function", "contest")


@dataclass(frozen=True)
class Task:
    suite: str
    task_id: str
    prompt: str
    reference: str
    grader: dict[str, Any]
    language: str = "python"  # language of the solution: python | sql
    entry_point: str | None = None
    difficulty: str = "unknown"
    category: str = ""
    task_type: str = "function"
    lang: str = "en"  # language of the prompt: en | hu
    group: str = ""  # tasks of one group always share a split (for example HU and EN variants)
    starter: str | None = None  # code given to the model, for bug-fix tasks
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def uid(self) -> str:
        return f"{self.suite}/{self.task_id}"

    @property
    def split_group(self) -> str:
        return f"{self.suite}/{self.group or self.task_id}"
