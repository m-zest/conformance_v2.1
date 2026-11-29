"""HumanEval+ and MBPP+ (EvalPlus): function synthesis with many extra test inputs."""

from __future__ import annotations

import json
from typing import Any

from ..config import EvalConfig, SuiteConfig
from ..extract import prompt_imports
from ..fetch import ensure, read_jsonl
from ..harness import script
from ..tasks import Task
from . import RunSpec, Suite

VERSION = "1"


def _reference(row: dict[str, Any]) -> str:
    entry = str(row["entry_point"])
    canonical = str(row.get("canonical_solution") or "")
    if f"def {entry}" in canonical:
        return canonical
    return str(row["prompt"]) + canonical


def _prompt(dataset: str, row: dict[str, Any]) -> str:
    if dataset == "humaneval":
        return (
            "Complete this Python function. Return the whole function with its imports.\n\n"
            f"```python\n{row['prompt'].strip()}\n```"
        )
    return f"Write a Python function `{row['entry_point']}` for the task below.\n\n{str(row['prompt']).strip()}"


def _loader(dataset: str, suite_name: str) -> Any:
    def load(config: EvalConfig, suite: SuiteConfig) -> list[Task]:
        source = suite.source or {}
        path = ensure(suite_name, source["url"], source["file"], config.datasets_dir)
        tasks = []
        for row in read_jsonl(path):
            inputs = list(row.get("base_input") or []) + list(row.get("plus_input") or [])
            task_id = str(row["task_id"]).replace("/", "-")
            tasks.append(
                Task(
                    suite=suite_name,
                    task_id=task_id,
                    prompt=_prompt(dataset, row),
                    reference=_reference(row),
                    entry_point=str(row["entry_point"]),
                    category="function",
                    grader={
                        "dataset": dataset,
                        "inputs": inputs,
                        "atol": row.get("atol") or 0,
                        "imports": prompt_imports(str(row["prompt"])) if dataset == "humaneval" else "",
                    },
                    metadata={"source_id": row["task_id"], "inputs": len(inputs)},
                )
            )
        return tasks

    return load


def build(task: Task, code: str) -> RunSpec:
    imports = task.grader.get("imports") or ""
    solution = f"{imports}\n\n{code}" if imports else code
    case = {
        "entry_point": task.entry_point,
        "dataset": task.grader["dataset"],
        "inputs": task.grader["inputs"],
        "atol": task.grader.get("atol") or 0,
    }
    return RunSpec(
        code=script("evalplus_main"),
        timeout=90.0,
        memory_mb=3072,
        files={"solution.py": solution, "reference.py": task.reference, "case.json": json.dumps(case)},
    )


HUMANEVAL = Suite("humaneval_plus", _loader("humaneval", "humaneval_plus"), build, VERSION)
MBPP = Suite("mbpp_plus", _loader("mbpp", "mbpp_plus"), build, VERSION)
