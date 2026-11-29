"""Content-addressed store of model answers and grading results.

Every model answer is stored under a key derived from everything that determines it: the model
group, the provider model behind it, its parameters, the prompt and the sample number. Grading
results are keyed by the answer and by the grader and tests. A re-run reuses what is stored and
only asks for what is missing, so labelling is paid for once and a report can be rebuilt by
anyone from the committed cache, without keys.

Request headers, keys and credentials are never part of a record (see secrets_check.py).
Records are appended to cache/<kind>/<suite>/<group>.jsonl while a run is in progress and packed
into sorted, deterministic .jsonl.gz files at the end, which is what gets committed.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

KINDS = ("responses", "grades")


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def iter_records(path: Path) -> Iterator[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    try:
        with opener(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue  # a line cut off by an interrupted run
                if isinstance(record, dict):
                    yield record
    except (EOFError, gzip.BadGzipFile):
        return


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._lock = threading.Lock()
        self.data: dict[str, dict[str, dict[str, Any]]] = {kind: {} for kind in KINDS}
        self._loaded = False

    def files(self, kind: str) -> list[Path]:
        base = self.root / kind
        if not base.exists():
            return []
        found = [p for p in base.rglob("*") if p.suffix in (".jsonl", ".gz") and p.is_file()]
        # Packed .jsonl.gz files first, then the .jsonl appends of the current run, so newer records win.
        return sorted(found, key=lambda p: (p.suffix != ".gz", str(p)))

    def load(self) -> Store:
        for kind in KINDS:
            for path in self.files(kind):
                for record in iter_records(path):
                    key = record.get("key")
                    if isinstance(key, str):
                        self.data[kind][key] = record
        self._loaded = True
        return self

    def get(self, kind: str, key: str) -> dict[str, Any] | None:
        return self.data[kind].get(key)

    def put(self, kind: str, suite: str, group: str, record: dict[str, Any]) -> None:
        path = self.root / kind / suite / f"{group}.jsonl"
        line = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            self.data[kind][record["key"]] = record

    def pack(self) -> int:
        """Merge every shard into one sorted .jsonl.gz file per suite and group. Returns records written."""
        written = 0
        for kind in KINDS:
            shards: dict[Path, dict[str, dict[str, Any]]] = {}
            for path in self.files(kind):
                target = path if path.suffix == ".gz" else path.with_suffix(".jsonl.gz")
                bucket = shards.setdefault(target, {})
                for record in iter_records(path):
                    if isinstance(record.get("key"), str):
                        bucket[record["key"]] = record
            for target, records in shards.items():
                lines = [
                    json.dumps(records[k], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
                    for k in sorted(records)
                ]
                payload = ("\n".join(lines) + "\n").encode("utf-8")
                tmp = target.with_name(target.name + ".tmp")
                with open(tmp, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
                    gz.write(payload)
                tmp.replace(target)
                plain = target.with_suffix("")  # x.jsonl.gz -> x.jsonl
                if plain.exists():
                    plain.unlink()
                written += len(records)
        return written
