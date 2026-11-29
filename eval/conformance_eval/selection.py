"""Which tasks a run uses, and which split each task belongs to. Deterministic from the seed.

Tasks are ordered by a hash of the seed and their split group, so the pilot (the first n tasks of
each suite) is always a subset of the full run, and HU and EN variants of a ticket stay together.
Splits are assigned per stratum (suite and difficulty) by the same kind of hash.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from .tasks import Task

SPLITS = ("train", "calibration", "test")


def _rank(seed: int, salt: str, value: str) -> str:
    return hashlib.sha256(f"{seed}|{salt}|{value}".encode()).hexdigest()


def choose(tasks: list[Task], count: int | None, seed: int) -> list[Task]:
    """The first `count` tasks in seeded order, keeping split groups whole (count None means all)."""
    groups: dict[str, list[Task]] = defaultdict(list)
    for task in tasks:
        groups[task.split_group].append(task)
    ordered = sorted(groups, key=lambda g: _rank(seed, "order", g))
    chosen: list[Task] = []
    for group in ordered:
        if count is not None and len(chosen) >= count:
            break
        chosen += sorted(groups[group], key=lambda t: t.task_id)
    return chosen


def assign_splits(tasks: list[Task], shares: dict[str, float], seed: int) -> dict[str, str]:
    """uid -> split. Groups never cross splits; each stratum is divided by the shares."""
    strata: dict[tuple[str, str], dict[str, list[Task]]] = defaultdict(lambda: defaultdict(list))
    for task in tasks:
        strata[(task.suite, task.difficulty)][task.split_group].append(task)
    result: dict[str, str] = {}
    for (_suite, _difficulty), groups in sorted(strata.items()):
        names = sorted(groups, key=lambda g: _rank(seed, "split", g))
        total = len(names)
        cut_train = round(total * shares["train"])
        cut_cal = cut_train + round(total * shares["calibration"])
        for index, name in enumerate(names):
            split = "train" if index < cut_train else "calibration" if index < cut_cal else "test"
            for task in groups[name]:
                result[task.uid] = split
    return result
