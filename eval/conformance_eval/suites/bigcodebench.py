"""BigCodeBench-Hard (instruct): practical tasks across many libraries, graded with unittest."""

from __future__ import annotations

from ..config import EvalConfig, SuiteConfig
from ..fetch import ensure, ensure_hf_rows, read_jsonl
from ..harness import script
from ..tasks import Task
from . import RunSpec, Suite

VERSION = "1"


def load(config: EvalConfig, suite: SuiteConfig) -> list[Task]:
    source = suite.source or {}
    if source.get("hf_dataset"):
        path = ensure_hf_rows(
            "bigcodebench_hard", source["hf_dataset"], source.get("split", ""), source["file"], config.datasets_dir
        )
    else:
        path = ensure("bigcodebench_hard", source["url"], source["file"], config.datasets_dir)
    tasks = []
    for row in read_jsonl(path):
        code_prompt = str(row.get("code_prompt") or "")
        canonical = str(row.get("canonical_solution") or "")
        reference = canonical if "def task_func" in canonical else code_prompt + canonical
        libs = row.get("libs")
        tasks.append(
            Task(
                suite="bigcodebench_hard",
                task_id=str(row["task_id"]).replace("/", "-"),
                prompt=str(row["instruct_prompt"]).strip(),
                reference=reference,
                entry_point=str(row.get("entry_point") or "task_func"),
                difficulty="hard",
                category="libraries",
                grader={"test": str(row["test"])},
                metadata={"source_id": row["task_id"], "libs": libs if isinstance(libs, list) else str(libs or "")},
            )
        )
    return tasks


def build(task: Task, code: str) -> RunSpec:
    return RunSpec(
        code=script("unittest_main"),
        files={"solution.py": code, "test_code.py": task.grader["test"]},
        timeout=240.0,
        memory_mb=4096,
    )


SUITE = Suite("bigcodebench_hard", load, build, VERSION)
