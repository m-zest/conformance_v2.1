"""Scope-based label: rubric thresholds, edits versus new code, and agreement statistics."""

from types import SimpleNamespace

from conformance_eval import scope
from conformance_eval.router.scope_study import agreement, kappa, per_class


def task(**kw):  # type: ignore[no-untyped-def]
    base = {"reference": "", "starter": "", "task_type": "function", "metadata": {}}
    return SimpleNamespace(**{**base, **kw})


def body(n: int) -> str:
    return "def f(x):\n" + "".join(f"    x = x + {i}\n" for i in range(n - 2)) + "    return x\n"


def test_new_code_by_size() -> None:
    assert scope.label(task(reference=body(5))).label == "light"
    assert scope.label(task(reference=body(30))).label == "medium"
    assert scope.label(task(reference=body(80))).label == "heavy"


def test_docstrings_comments_and_imports_do_not_count() -> None:
    code = 'import os\n\ndef f(x):\n    """A long\n    docstring."""\n    # comment\n    return x\n'
    assert scope.logical_lines(code) == ["def f(x):", "return x"]


def test_many_top_level_definitions_is_heavy_but_methods_are_not() -> None:
    module = "".join(f"def f{i}():\n    return {i}\n" for i in range(4))
    assert scope.label(task(reference=module)).label == "heavy"
    cls = "class C:\n" + "".join(f"    def m{i}(self):\n        return {i}\n" for i in range(4))
    assert scope.definitions(cls) == 1


def test_edits_by_changed_lines_and_rewrite() -> None:
    before = body(20)
    small = before.replace("x = x + 3", "x = x - 3")
    assert scope.label(task(task_type="bug_fix", starter=before, reference=small)).label == "light"
    assert scope.label(task(task_type="refactor", starter=body(40), reference=body(5) + "y = 1\n" * 30)).label in (
        "medium",
        "heavy",
    )
    assert scope.label(task(metadata={"rewrite_from": "COBOL"})).label == "heavy"


def test_no_reference_uses_a_passing_answer_or_stays_unlabelled() -> None:
    assert scope.label(task()).label is None
    assert scope.label(task(), passing_answer=body(5)).basis == "answer"


def test_agreement_statistics() -> None:
    assert kappa(["light", "medium"], ["light", "medium"]) == 1.0
    a = agreement(["light", "light", "medium"], ["light", "medium", "medium"], ("light", "medium"), ("light", "medium"))
    assert a["table"] == [[1, 1], [0, 1]] and abs(a["agree"] - 2 / 3) < 1e-9
    pc = per_class([0, 0, 1], [0, 1, 1])
    assert pc["light"]["precision"] == 1.0 and pc["medium"]["recall"] == 1.0 and pc["heavy"]["support"] == 0
