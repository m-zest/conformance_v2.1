"""Description-only routing data: real issue descriptions and hand-written heavy tasks.

The router needs a task description and its light/medium/heavy label, not code that runs. Two sources
add realistic text and the heavy class our benchmark suites lack:

  swebench       SWE-bench test split (MIT licence; issues from 12 open-source Python projects). The
                 description is the GitHub issue; the label comes from the size of the real fix
                 (`scope.patch_label`: lines changed and files touched). The 500 tasks of SWE-bench
                 Verified also carry a human estimate of the time to fix, kept as a second label.
  heavy_tasks    about 40 English tasks written by us in varied styles (library MVPs, major refactors,
                 rewrites in another language), all heavy by OTP's definition.

Files are downloaded once, pinned by SHA-256 in datasets/lock.json, and never sent anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .. import scope
from ..fetch import ensure

SWEBENCH_TEST = "https://huggingface.co/datasets/princeton-nlp/SWE-bench/resolve/main/data/test-00000-of-00001.parquet"
SWEBENCH_VERIFIED = (
    "https://huggingface.co/datasets/princeton-nlp/SWE-bench_Verified/resolve/main/data/test-00000-of-00001.parquet"
)
# SWE-bench Verified's annotated time to fix, read as a light/medium/heavy label.
HUMAN_TIME = {"<15 min fix": "light", "15 min - 1 hour": "medium", "1-4 hours": "heavy", ">4 hours": "heavy"}


@dataclass(frozen=True)
class CorpusItem:
    uid: str
    source: str
    text: str
    scope: scope.Scope
    human: str | None = None  # an independent human label, when the source has one
    task_type: str = ""


def _parquet(path: Path) -> list[dict[str, object]]:
    import pyarrow.parquet as pq  # only needed for these sources

    return pq.read_table(path).to_pylist()


def swebench(datasets_dir: Path) -> list[CorpusItem]:
    rows = _parquet(ensure("swebench_test", SWEBENCH_TEST, "swebench-test.parquet", datasets_dir))
    verified = _parquet(ensure("swebench_verified", SWEBENCH_VERIFIED, "swebench-verified.parquet", datasets_dir))
    human = {str(r["instance_id"]): HUMAN_TIME.get(str(r.get("difficulty"))) for r in verified}
    out = []
    for r in rows:
        iid = str(r["instance_id"])
        out.append(
            CorpusItem(
                uid=f"swebench/{iid}",
                source="swebench",
                text=str(r["problem_statement"]).strip(),
                scope=scope.patch_label(str(r["patch"])),
                human=human.get(iid),
            )
        )
    return out


def heavy_tasks(datasets_dir: Path) -> list[CorpusItem]:
    path = datasets_dir / "heavy" / "heavy_tasks.yaml"
    if not path.exists():
        return []
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out = []
    for t in doc.get("tasks") or []:
        out.append(
            CorpusItem(
                uid=f"heavy_tasks/{t['id']}",
                source="heavy_tasks",
                text=str(t["text"]).strip(),
                scope=scope.Scope("heavy", "written", 0, 0, 0, f"hand-written {t['kind']}"),
                task_type={"refactor": "refactor"}.get(str(t["kind"]), "feature"),
            )
        )
    return out


def load(datasets_dir: Path, sources: tuple[str, ...] = ("swebench", "heavy_tasks")) -> list[CorpusItem]:
    items: list[CorpusItem] = []
    if "swebench" in sources:
        items += swebench(datasets_dir)
    if "heavy_tasks" in sources:
        items += heavy_tasks(datasets_dir)
    return items
