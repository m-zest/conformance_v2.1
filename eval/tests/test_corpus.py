"""Description-only sources: patch-size labels and the hand-written heavy tasks."""

from pathlib import Path

from conformance_eval import scope
from conformance_eval.router import corpus

DATASETS = Path(__file__).resolve().parents[1] / "datasets"

PATCH = """diff --git a/a.py b/a.py
--- a/a.py
+++ b/a.py
@@ -1,3 +1,3 @@
-x = 1
+x = 2
+# a comment
+
"""


def test_patch_label_counts_code_lines_and_files() -> None:
    assert scope.patch_stats(PATCH) == (1, 2)
    assert scope.patch_label(PATCH).label == "light"
    three_files = "".join(PATCH.replace("a.py", f"f{i}.py") for i in range(3))
    assert scope.patch_label(three_files).label == "heavy"
    big = "diff --git a/b b/b\n" + "".join(f"+line_{i} = {i}\n" for i in range(70))
    assert scope.patch_label(big).label == "heavy"


def test_heavy_tasks_are_forty_varied_heavy_tasks() -> None:
    items = corpus.heavy_tasks(DATASETS)
    assert len(items) == 40 and {i.scope.label for i in items} == {"heavy"}
    assert len({i.uid for i in items}) == 40
    lengths = sorted(len(i.text) for i in items)
    assert lengths[0] < 250 and lengths[-1] > 500  # short one-liners and long specs
