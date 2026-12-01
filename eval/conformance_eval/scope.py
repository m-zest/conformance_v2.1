"""Scope-based difficulty label: light, medium or heavy, by how much work a task asks for.

OTP labels its tasks by scope, most likely by hand: light is a small bug fix or edit; heavy is work
like a library MVP, a major refactor or a rewrite in another language; medium is in between. This
module applies that definition the same way to every task, from the size of the work in the task's
reference solution, so the label is reproducible and does not depend on which model solved the task.

Rubric (all line counts are logical lines: code only, without blank lines, comments, docstrings and
import lines):

  Edit tasks (bug fix or refactor of given code), by lines changed between the starter and the
  reference:
    light   at most EDIT_LIGHT lines changed
    medium  at most EDIT_MEDIUM lines changed
    heavy   more, or a rewrite in another language, or changes across MANY_FILES files or more

  New code (function, feature, contest program), by the size of the solution:
    light   at most NEW_LIGHT lines and one function
    medium  at most NEW_MEDIUM lines
    heavy   more, or MANY_DEFINITIONS top-level functions or classes or more (a module or
            library), or MANY_FILES files or more

Tasks without a reference solution (LiveCodeBench) use the shortest answer that passed the tests in a
labelling run, when there is one; otherwise they get no scope label and are left out.
"""

from __future__ import annotations

import ast
import difflib
import warnings
from dataclasses import dataclass
from typing import Any

CLASSES = ("light", "medium", "heavy")

EDIT_LIGHT = 12
EDIT_MEDIUM = 60
NEW_LIGHT = 10
NEW_MEDIUM = 60
MANY_DEFINITIONS = 4
MANY_FILES = 3

EDIT_TYPES = ("bug_fix", "refactor")


@dataclass(frozen=True)
class Scope:
    label: str | None
    basis: str  # "edit", "new", "answer" or "none"
    lines: int  # changed lines for an edit, solution lines for new code
    definitions: int
    files: int
    reason: str

    def public(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "basis": self.basis,
            "lines": self.lines,
            "definitions": self.definitions,
            "files": self.files,
            "reason": self.reason,
        }


def _parse(code: str) -> ast.Module | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)  # benchmark code with old-style escapes
        try:
            return ast.parse(code)
        except SyntaxError:
            return None


def _docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = getattr(node, "body", [])
            first = body[0] if body else None
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                lines.update(range(first.lineno, (first.end_lineno or first.lineno) + 1))
    return lines


def logical_lines(code: str) -> list[str]:
    """Code lines without blanks, comments, docstrings and imports, whitespace-normalised."""
    tree = _parse(code)
    skip = _docstring_lines(tree) if tree else set()
    out = []
    for number, line in enumerate(code.splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#") or number in skip:
            continue
        if text.startswith(("import ", "from ")) and " import " in f" {text} ":
            continue
        out.append(" ".join(text.split()))
    return out


def definitions(code: str) -> int:
    """Top-level functions and classes (methods count with their class)."""
    tree = _parse(code)
    if tree is None:
        return 0
    return sum(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) for n in tree.body)


def changed_lines(before: str, after: str) -> int:
    diff = difflib.ndiff(logical_lines(before), logical_lines(after))
    return sum(1 for line in diff if line.startswith(("+ ", "- ")))


def _files(task: Any) -> int:
    meta = getattr(task, "metadata", None) or {}
    files = meta.get("files") if isinstance(meta, dict) else None
    return len(files) if isinstance(files, dict | list) and files else 1


def label(task: Any, passing_answer: str | None = None) -> Scope:
    """Scope label of one task. `passing_answer` is used only when the task has no reference."""
    files = _files(task)
    meta = getattr(task, "metadata", None) or {}
    if isinstance(meta, dict) and meta.get("rewrite_from"):
        return Scope("heavy", "edit", 0, 0, files, f"rewrite from {meta['rewrite_from']}")
    reference = (getattr(task, "reference", "") or "").strip()
    starter = (getattr(task, "starter", "") or "").strip()
    if getattr(task, "task_type", "") in EDIT_TYPES and starter and reference:
        n = changed_lines(starter, reference)
        defs = definitions(reference)
        if files >= MANY_FILES:
            return Scope("heavy", "edit", n, defs, files, f"edit across {files} files")
        cls = "light" if n <= EDIT_LIGHT else "medium" if n <= EDIT_MEDIUM else "heavy"
        return Scope(cls, "edit", n, defs, files, f"{n} lines changed")
    basis = "new"
    code = reference
    if not code and passing_answer:
        basis, code = "answer", passing_answer
    if not code:
        return Scope(None, "none", 0, 0, files, "no reference solution and no passing answer")
    n = len(logical_lines(code))
    defs = definitions(code)
    if files >= MANY_FILES:
        return Scope("heavy", basis, n, defs, files, f"new code across {files} files")
    if defs >= MANY_DEFINITIONS:
        return Scope("heavy", basis, n, defs, files, f"{defs} top-level functions or classes")
    if n <= NEW_LIGHT and defs <= 1:
        cls = "light"
    elif n <= NEW_MEDIUM:
        cls = "medium"
    else:
        cls = "heavy"
    return Scope(cls, basis, n, defs, files, f"{n} solution lines, {defs} definitions")


def patch_stats(patch: str) -> tuple[int, int]:
    """Files touched and logical lines changed (added or removed, without blanks and comments) in a
    unified diff."""
    files = 0
    changed = 0
    for line in patch.splitlines():
        if line.startswith("diff --git"):
            files += 1
        elif line.startswith(("+", "-")) and not line.startswith(("+++", "---")):
            text = line[1:].strip()
            if text and not text.startswith("#"):
                changed += 1
    return files, changed


def patch_label(patch: str) -> Scope:
    """Scope label of a real change, from its patch: the edit rubric above."""
    files, n = patch_stats(patch)
    if files >= MANY_FILES:
        return Scope("heavy", "patch", n, 0, files, f"patch across {files} files")
    cls = "light" if n <= EDIT_LIGHT else "medium" if n <= EDIT_MEDIUM else "heavy"
    return Scope(cls, "patch", n, 0, files, f"{n} lines changed in {files} file(s)")
