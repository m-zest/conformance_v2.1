"""Shared fixtures: an evaluation root in a temporary directory, with the simulator tier file."""

from __future__ import annotations

import gzip
import json
import shutil
import sys
from pathlib import Path

import pytest

EVAL = Path(__file__).resolve().parents[1]
REPO = EVAL.parent
sys.path[:0] = [str(EVAL), str(REPO / "sandbox")]
SIM_TIERS = REPO / "deploy" / "litellm" / "config.simulator.yaml"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    shutil.copytree(EVAL / "config", tmp_path / "config")
    (tmp_path / "datasets" / "tickets").mkdir(parents=True)
    monkeypatch.setenv("EVAL_TIERS_FILE", str(SIM_TIERS))
    monkeypatch.setenv("EVAL_TIERS_NAME", "config.simulator.yaml")
    return tmp_path


def copy_tickets(root: Path, names: list[str]) -> None:
    for name in names:
        shutil.copy(EVAL / "datasets" / "tickets" / f"{name}.yaml", root / "datasets" / "tickets")


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(r) + "\n" for r in rows).encode()
    path.write_bytes(gzip.compress(data) if path.suffix == ".gz" else data)
