"""Benchmark suites. Each turns its source into Task objects and knows how to grade an answer."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..config import EvalConfig, SuiteConfig
from ..tasks import Task


@dataclass(frozen=True)
class RunSpec:
    """What the sandbox runs to grade one answer."""

    code: str
    files: dict[str, str]
    stdin: str = ""
    timeout: float = 60.0
    memory_mb: int = 2048

    def payload(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "files": self.files,
            "stdin": self.stdin,
            "timeout": self.timeout,
            "memory_mb": self.memory_mb,
        }


@dataclass(frozen=True)
class Suite:
    name: str
    load: Callable[[EvalConfig, SuiteConfig], list[Task]]
    build: Callable[[Task, str], RunSpec]  # (task, extracted answer code) -> sandbox run
    version: str


def registry() -> dict[str, Suite]:
    from . import bigcodebench, evalplus, livecodebench, tickets

    suites = [evalplus.HUMANEVAL, evalplus.MBPP, livecodebench.SUITE, bigcodebench.SUITE, tickets.SUITE]
    return {s.name: s for s in suites}
