"""Download benchmark files once and pin them by SHA-256 in datasets/lock.json.

The first download records the checksum; commit lock.json. Every later run, on any machine,
verifies the file against it, so every report is computed from the same data. A file can also
be placed in datasets/raw/ by hand, for a server without access to GitHub or Hugging Face.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx


class FetchError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_lock(lock_path: Path) -> dict[str, dict[str, object]]:
    if not lock_path.exists():
        return {}
    data = json.loads(lock_path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def ensure(name: str, url: str, filename: str, datasets_dir: Path, timeout: float = 600.0) -> Path:
    """The local copy of a benchmark file, downloaded and verified as needed."""
    raw_dir = datasets_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    lock_path = datasets_dir / "lock.json"
    lock = _read_lock(lock_path)
    path = raw_dir / filename
    pinned = lock.get(name, {}).get("sha256")
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".part")
        try:
            with httpx.stream("GET", url, follow_redirects=True, timeout=timeout) as resp:
                if resp.status_code != 200:
                    raise FetchError(f"{name}: HTTP {resp.status_code} from {url}")
                with tmp.open("wb") as fh:
                    for chunk in resp.iter_bytes():
                        fh.write(chunk)
        except httpx.HTTPError as exc:
            raise FetchError(f"{name}: could not download {url}: {exc}. Place the file at {path} by hand.") from exc
        tmp.replace(path)
    actual = sha256_file(path)
    if pinned and pinned != actual:
        raise FetchError(
            f"{name}: {path} does not match the checksum in {lock_path}. The upstream file has "
            f"changed or the download is damaged; delete the file to download it again."
        )
    if not pinned:
        lock[name] = {
            "url": url,
            "file": filename,
            "sha256": actual,
            "bytes": path.stat().st_size,
            "pinned_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    import gzip

    opener = gzip.open if path.suffix == ".gz" else open
    rows = []
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


HF_ROWS = "https://datasets-server.huggingface.co"


def ensure_hf_rows(
    name: str, dataset: str, split: str, filename: str, datasets_dir: Path, timeout: float = 120.0
) -> Path:
    """A Hugging Face dataset split saved as JSON lines, through the Hugging Face dataset viewer API.

    Used where a benchmark publishes no single downloadable file. The rows are written in their
    published order with sorted keys, so the file and its checksum are the same on every download.
    When the requested split does not exist, the most recent split is used and recorded in the lock.
    """
    raw_dir = datasets_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / filename
    lock_path = datasets_dir / "lock.json"
    lock = _read_lock(lock_path)
    entry = lock.get(name, {})
    pinned = entry.get("sha256")
    chosen = str(entry.get("split") or split)
    if not path.exists():
        try:
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                splits = client.get(f"{HF_ROWS}/splits", params={"dataset": dataset})
                splits.raise_for_status()
                names = [s["split"] for s in splits.json().get("splits", [])]
                if chosen not in names:
                    if not names:
                        raise FetchError(f"{name}: {dataset} lists no splits")
                    chosen = names[-1]
                rows: list[dict[str, Any]] = []
                offset, total = 0, None
                while total is None or offset < total:
                    page = client.get(
                        f"{HF_ROWS}/rows",
                        params={
                            "dataset": dataset,
                            "config": "default",
                            "split": chosen,
                            "offset": offset,
                            "length": 100,
                        },
                    )
                    page.raise_for_status()
                    data = page.json()
                    total = int(data.get("num_rows_total") or 0)
                    batch = [r["row"] for r in data.get("rows", [])]
                    if not batch:
                        break
                    rows += batch
                    offset += len(batch)
        except httpx.HTTPError as exc:
            raise FetchError(
                f"{name}: could not read {dataset} from Hugging Face: {exc}. Place the file at {path} by hand."
            ) from exc
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_text(
            "".join(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
        )
        tmp.replace(path)
    actual = sha256_file(path)
    if pinned and pinned != actual:
        raise FetchError(
            f"{name}: {path} does not match the checksum in {lock_path}; delete the file to download it again."
        )
    if not pinned:
        lock[name] = {
            "dataset": dataset,
            "split": chosen,
            "file": filename,
            "sha256": actual,
            "bytes": path.stat().st_size,
            "pinned_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        lock_path.write_text(json.dumps(lock, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
