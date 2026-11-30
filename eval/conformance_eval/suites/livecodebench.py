"""LiveCodeBench: contest problems published after a cut-off date, graded on hidden tests."""

from __future__ import annotations

import base64
import io
import json
import pickle
import zlib
from typing import Any

from ..config import EvalConfig, SuiteConfig
from ..fetch import ensure, read_jsonl
from ..harness import script
from ..tasks import Task
from . import RunSpec, Suite

VERSION = "1"
# Imports LiveCodeBench makes available to every solution.
PRELUDE = (
    "from typing import *\nfrom collections import *\nfrom functools import *\nfrom itertools import *\n"
    "from heapq import *\nfrom bisect import *\nimport math, string, re, sys, collections, heapq, bisect\n"
)
MAX_TESTS = 60


class _StringsOnly(pickle.Unpickler):
    """The private tests are a pickled JSON string. Refuse anything that is not plain data."""

    def find_class(self, module: str, name: str) -> Any:
        raise pickle.UnpicklingError(f"refusing to load {module}.{name}")


def decode_private(blob: str) -> list[dict[str, Any]]:
    if not blob:
        return []
    try:
        tests = json.loads(blob)
    except ValueError:
        raw = zlib.decompress(base64.b64decode(blob.encode()))
        tests = json.loads(_StringsOnly(io.BytesIO(raw)).load())
    return list(tests) if isinstance(tests, list) else []


def _prompt(row: dict[str, Any], functional: bool) -> str:
    question = str(row["question_content"]).strip()
    if functional:
        return (
            f"{question}\n\nComplete this starter code. Return the whole class.\n\n"
            f"```python\n{str(row.get('starter_code') or '').strip()}\n```"
        )
    return (
        f"{question}\n\nWrite a complete Python 3 program that reads the input from standard input and writes "
        "the answer to standard output."
    )


def load(config: EvalConfig, suite: SuiteConfig) -> list[Task]:
    source = suite.source or {}
    path = ensure("livecodebench", source["url"], source["file"], config.datasets_dir)
    since = str(suite.options.get("since") or "")
    tasks = []
    for row in read_jsonl(path):
        date = str(row.get("contest_date") or "")[:10]
        if since and date < since:
            continue
        public = json.loads(str(row.get("public_test_cases") or "[]"))
        tests = public + decode_private(str(row.get("private_test_cases") or ""))
        if not tests:
            continue
        functional = tests[0].get("testtype") == "functional"
        metadata = json.loads(str(row.get("metadata") or "{}"))
        func_name = metadata.get("func_name")
        if functional and not func_name:
            continue
        difficulty = str(row.get("difficulty") or "unknown").lower()
        tasks.append(
            Task(
                task_type="contest",
                suite="livecodebench",
                task_id=str(row["question_id"]),
                prompt=_prompt(row, functional),
                reference="",
                entry_point=func_name,
                category="functional" if functional else "stdin",
                difficulty=difficulty if difficulty in ("easy", "medium", "hard") else "unknown",
                grader={
                    "mode": "functional" if functional else "stdin",
                    "func_name": func_name,
                    "tests": [{"input": t["input"], "output": t["output"]} for t in tests[:MAX_TESTS]],
                },
                metadata={
                    "platform": row.get("platform"),
                    "contest_date": date,
                    "title": row.get("question_title"),
                    "tests": len(tests),
                },
            )
        )
    return tasks


def build(task: Task, code: str) -> RunSpec:
    spec = {
        "mode": task.grader["mode"],
        "func_name": task.grader.get("func_name"),
        "tests": task.grader["tests"],
        "per_test_timeout": 6,
    }
    return RunSpec(
        code=script("livecodebench_main"),
        files={"solution.py": PRELUDE + "\n" + code, "tests.json": json.dumps(spec)},
        timeout=min(300.0, 10.0 + 6.0 * len(task.grader["tests"])),
        memory_mb=2048,
    )


SUITE = Suite("livecodebench", load, build, VERSION)
