"""Each benchmark format, from a small sample file in that format, graded in the sandbox runner."""

from __future__ import annotations

import base64
import json
import pickle
import zlib
from pathlib import Path

import pytest
from conftest import write_jsonl

from conformance_eval import config as config_module
from conformance_eval.runner import grade
from conformance_eval.sandbox import LocalSandbox
from conformance_eval.suites import bigcodebench, livecodebench, registry
from conformance_eval.suites.livecodebench import decode_private

HUMANEVAL = {
    "task_id": "HumanEval/0",
    "entry_point": "add_all",
    "prompt": 'from typing import List\n\n\ndef add_all(xs: List[int]) -> int:\n    """Sum."""\n',
    "canonical_solution": "    return sum(xs)\n",
    "base_input": [[[1, 2]], [[]]],
    "plus_input": [[[5] * 50]],
    "atol": 0,
}
FIND_ZERO = {
    "task_id": "HumanEval/32",
    "entry_point": "find_zero",
    "prompt": "import math\n\n\ndef poly(xs, x):\n    return sum(c * math.pow(x, i) for i, c in enumerate(xs))\n\n\n"
    'def find_zero(xs):\n    """Root."""\n',
    "canonical_solution": "    return -xs[0] / xs[1]\n",
    "base_input": [[[2, -1]], [[-3, 3]]],
    "plus_input": [],
    "atol": 1e-6,
}
MBPP = {
    "task_id": "Mbpp/2",
    "entry_point": "similar_elements",
    "prompt": '"""\nWrite a function to find the shared elements.\n'
    'assert set(similar_elements((3, 4), (4, 5))) == {4}\n"""\n',
    "canonical_solution": "def similar_elements(a, b):\n    return tuple(set(a) & set(b))\n",
    "base_input": [[[3, 4, 5, 6], [5, 7, 4, 10]]],
    "plus_input": [[[1, 2], [3]]],
    "atol": 0,
}
MBPP_REGEX = {
    "task_id": "Mbpp/737",
    "entry_point": "check_str",
    "prompt": '"""\nCheck whether the string starts with a vowel.\n"""\n',
    "canonical_solution": "import re\ndef check_str(s):\n    return re.search(r'^[aeiouAEIOU]', s)\n",
    "base_input": [["annie"], ["dawood"]],
    "plus_input": [],
    "atol": 0,
}
MBPP_FLOAT = {
    "task_id": "Mbpp/9",
    "entry_point": "area",
    "prompt": '"""\nArea.\n"""\n',
    "canonical_solution": "def area(r):\n    return 3.141592653589793 * r * r\n",
    "base_input": [[1.0], [2.5]],
    "plus_input": [],
    "atol": 0,
}


def private(tests: list[dict[str, str]]) -> str:
    return base64.b64encode(zlib.compress(pickle.dumps(json.dumps(tests)))).decode()


LCB_STDIN = {
    "question_id": "abc100_a",
    "question_title": "Sum",
    "question_content": "Read two integers and print their sum.",
    "platform": "atcoder",
    "contest_date": "2025-03-01T00:00:00",
    "difficulty": "easy",
    "starter_code": "",
    "public_test_cases": json.dumps([{"input": "1 2\n", "output": "3\n", "testtype": "stdin"}]),
    "private_test_cases": private([{"input": "10 -4\n", "output": "6\n", "testtype": "stdin"}]),
    "metadata": "{}",
}
LCB_FUNC = {
    "question_id": "lc1",
    "question_title": "Twice",
    "question_content": "Return twice the number.",
    "platform": "leetcode",
    "contest_date": "2025-04-01T00:00:00",
    "difficulty": "medium",
    "starter_code": "class Solution:\n    def twice(self, n: int) -> int:\n        ",
    "public_test_cases": json.dumps([{"input": "3", "output": "6", "testtype": "functional"}]),
    "private_test_cases": json.dumps([{"input": "-1", "output": "-2", "testtype": "functional"}]),
    "metadata": json.dumps({"func_name": "twice"}),
}
LCB_OLD = {**LCB_STDIN, "question_id": "old", "contest_date": "2023-01-01T00:00:00"}
BCB = {
    "task_id": "BigCodeBench/1",
    "entry_point": "task_func",
    "instruct_prompt": "Return the mean of a list.",
    "code_prompt": "import statistics\ndef task_func(values):\n",
    "canonical_solution": "    return statistics.mean(values)\n",
    "test": "import unittest\nclass TestCases(unittest.TestCase):\n    def test_mean(self):\n        "
    "self.assertEqual(task_func([1, 2, 3]), 2)\n    def test_one(self):\n        self.assertEqual(task_func([5]), 5)\n",
    "libs": "['statistics']",
}


@pytest.fixture
def cfg(root: Path) -> config_module.EvalConfig:
    raw = root / "datasets" / "raw"
    write_jsonl(raw / "HumanEvalPlus-v0.1.10.jsonl.gz", [HUMANEVAL, FIND_ZERO])
    write_jsonl(raw / "MbppPlus-v0.2.0.jsonl.gz", [MBPP, MBPP_FLOAT, MBPP_REGEX])
    write_jsonl(raw / "livecodebench-test6.jsonl", [LCB_STDIN, LCB_FUNC, LCB_OLD])
    write_jsonl(raw / "BigCodeBench-Hard-v0.1.4.jsonl", [BCB])
    return config_module.load(root=root)


async def check(cfg: config_module.EvalConfig, suite_name: str, answers: dict[str, tuple[str, bool]]) -> None:
    suite = registry()[suite_name]
    tasks = {t.task_id: t for t in suite.load(cfg, cfg.suites[suite_name])}
    sandbox = LocalSandbox(4)
    for task_id, (answer, expected) in answers.items():
        result = await grade(tasks[task_id], suite, answer, sandbox)
        assert result["passed"] is expected, (task_id, result)


async def test_evalplus(cfg: config_module.EvalConfig) -> None:
    await check(
        cfg,
        "humaneval_plus",
        {
            "HumanEval-0": (
                "```python\ndef add_all(xs):\n    return sum(xs)\n```",
                True,
            ),  # imports come from the prompt
            "HumanEval-32": ("```python\ndef find_zero(xs):\n    return -xs[0] / xs[1] + 1e-9\n```", True),
        },
    )
    await check(
        cfg, "humaneval_plus", {"HumanEval-0": ("```python\ndef add_all(xs):\n    return sum(xs[:3])\n```", False)}
    )
    await check(
        cfg,
        "mbpp_plus",
        {
            "Mbpp-2": (
                "```python\ndef similar_elements(a, b):\n    return tuple(sorted(set(a) & set(b), reverse=True))\n```",
                True,
            ),
            "Mbpp-9": ("```python\nimport math\ndef area(r):\n    return math.pi * r ** 2\n```", True),
        },
    )
    await check(
        cfg,
        "mbpp_plus",
        {
            "Mbpp-737": (
                "```python\nimport re\ndef check_str(s):\n    return re.match(r'[aeiou]', s, re.I)\n```",
                True,
            ),
        },
    )
    await check(cfg, "mbpp_plus", {"Mbpp-737": ("```python\ndef check_str(s):\n    return True\n```", False)})
    await check(cfg, "mbpp_plus", {"Mbpp-9": ("```python\ndef area(r):\n    return 3.14 * r * r\n```", False)})


async def test_livecodebench(cfg: config_module.EvalConfig) -> None:
    tasks = livecodebench.load(cfg, cfg.suites["livecodebench"])
    assert {t.task_id for t in tasks} == {"abc100_a", "lc1"}  # the 2023 problem is before the cut-off
    stdin_task = next(t for t in tasks if t.task_id == "abc100_a")
    assert len(stdin_task.grader["tests"]) == 2 and stdin_task.difficulty == "easy"
    await check(
        cfg,
        "livecodebench",
        {
            "abc100_a": ("```python\na, b = map(int, input().split())\nprint(a + b)\n```", True),
            "lc1": ("```python\nclass Solution:\n    def twice(self, n: int) -> int:\n        return 2 * n\n```", True),
        },
    )
    await check(
        cfg,
        "livecodebench",
        {
            "abc100_a": ("```python\na, b = map(int, input().split())\nprint(a - b)\n```", False),
            "lc1": ("```python\nclass Solution:\n    def twice(self, n):\n        return n + 2\n```", False),
        },
    )


def test_private_tests_refuse_objects() -> None:
    class Evil:
        def __reduce__(self) -> tuple[object, tuple[str]]:
            return (print, ("owned",))

    blob = base64.b64encode(zlib.compress(pickle.dumps(Evil()))).decode()
    with pytest.raises(pickle.UnpicklingError):
        decode_private(blob)
    assert decode_private("") == [] and decode_private(json.dumps([{"input": "1"}])) == [{"input": "1"}]


async def test_bigcodebench(cfg: config_module.EvalConfig) -> None:
    task = bigcodebench.load(cfg, cfg.suites["bigcodebench_hard"])[0]
    assert task.reference.startswith("import statistics")
    await check(
        cfg,
        "bigcodebench_hard",
        {
            "BigCodeBench-1": (
                "```python\nimport statistics\ndef task_func(values):\n    return statistics.mean(values)\n```",
                True,
            )
        },
    )
    await check(
        cfg,
        "bigcodebench_hard",
        {"BigCodeBench-1": ("```python\ndef task_func(values):\n    return values[0]\n```", False)},
    )


async def test_grading_classifies_failures(cfg: config_module.EvalConfig) -> None:
    suite = registry()["humaneval_plus"]
    task = next(t for t in suite.load(cfg, cfg.suites["humaneval_plus"]) if t.task_id == "HumanEval-0")
    sandbox = LocalSandbox(2)
    cases = {
        "```python\ndef add_all(xs)\n    return 1\n```": "SyntaxError",
        "```python\ndef other(xs):\n    return 1\n```": "MissingFunction",
        "```python\ndef add_all(xs):\n    return undefined_name\n```": "NameError",
        "```python\ndef add_all(xs):\n    while True:\n        pass\n```": "Timeout",
    }
    task = type(task)(**{**task.__dict__, "grader": {**task.grader}})
    evalplus_build = suite.build

    def quick_build(t, code):  # a short timeout keeps the endless loop case fast
        spec = evalplus_build(t, code)
        return type(spec)(code=spec.code, files=spec.files, timeout=3.0, memory_mb=spec.memory_mb)

    quick_suite = type(suite)(suite.name, suite.load, quick_build, suite.version)
    for answer, error in cases.items():
        result = await grade(task, quick_suite, answer, sandbox)
        assert not result["passed"] and result["error_type"] == error, (answer, result)
    insecure = await grade(
        task,
        quick_suite,
        "```python\nimport subprocess\ndef add_all(xs):\n"
        "    subprocess.call('echo ' + str(xs), shell=True)\n    return sum(xs)\n```",
        sandbox,
    )
    assert insecure["passed"] and insecure["secure"] is False and insecure["bandit"]
