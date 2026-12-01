from __future__ import annotations

import json
from pathlib import Path

import pytest

from conformance_eval import config as config_module
from conformance_eval import metrics
from conformance_eval.cache import Store, iter_records
from conformance_eval.extract import code_blocks, extract_code, prompt_imports
from conformance_eval.selection import assign_splits, choose
from conformance_eval.tasks import Task


def task(i: int, group: str = "", difficulty: str = "easy", suite: str = "s") -> Task:
    return Task(
        suite=suite, task_id=f"t{i}", prompt="x" * i, reference="", grader={}, group=group, difficulty=difficulty
    )


def test_extract_takes_the_last_definition_when_the_model_corrects_itself() -> None:
    text = (
        "```python\nfrom date import date\n\ndef solve(x):\n    return x + 1  # long first try\n```\n"
        "Wait, I have an import error. Let me fix:\n"
        "```python\nfrom datetime import date\n\ndef solve(x):\n    return x + 1\n```\n"
        "```python\nprint(solve(1))\n```"
    )
    assert extract_code(text, "python", "solve").startswith("from datetime import date")


def test_extract_prefers_language_and_entry_point() -> None:
    text = "Here:\n```text\nnot code\n```\n```python\nprint(1)\n```\n```python\ndef solve(x):\n    return x\n```\nDone."
    assert extract_code(text, "python", "solve").startswith("def solve")
    assert extract_code("```sql\nSELECT 1;\n```", "sql") == "SELECT 1;"
    assert extract_code("no fences at all", "python") == "no fences at all"
    assert extract_code("```python\ndef f():\n    return 1\n", "python").startswith("def f")
    assert code_blocks("") == []
    assert prompt_imports("from typing import List\nimport math\n\ndef f(x: List[int]):\n    import os\n") == (
        "from typing import List\nimport math"
    )


def test_config_loads_and_validates(root: Path) -> None:
    cfg = config_module.load(root=root)
    assert cfg.source == "simulator" and cfg.ladder["heavy"] in cfg.candidates and len(cfg.digest) == 16
    raw = (root / "config" / "eval.yaml").read_text()
    bad = root / "bad.yaml"
    for broken in (
        raw.replace("  medium: cand-gpt-oss-120b\n", ""),
        raw.replace("test: 0.25", "test: 0.5"),
        raw.replace("samples: 3 ", "samples: 0 "),
        "- not a mapping",
    ):
        bad.write_text(broken)
        with pytest.raises(config_module.ConfigError):
            config_module.load(bad, root=root)


def test_selection_is_deterministic_and_keeps_groups() -> None:
    tasks = [task(i, group=f"g{i // 2}") for i in range(40)]
    first = choose(tasks, 10, 2026)
    assert [t.uid for t in first] == [t.uid for t in choose(list(reversed(tasks)), 10, 2026)]
    assert [t.uid for t in first] == [t.uid for t in choose(tasks, 20, 2026)][:10]  # the pilot is a prefix
    groups = {t.group for t in first}
    assert all(sum(t.group == g for t in first) == 2 for g in groups)
    assert len(choose(tasks, None, 1)) == 40
    splits = assign_splits(tasks, {"train": 0.5, "calibration": 0.25, "test": 0.25}, 2026)
    by_group: dict[str, set[str]] = {}
    for t in tasks:
        by_group.setdefault(t.group, set()).add(splits[t.uid])
    assert all(len(v) == 1 for v in by_group.values())
    counts = {s: list(splits.values()).count(s) for s in ("train", "calibration", "test")}
    assert counts == {"train": 20, "calibration": 10, "test": 10}


def test_newer_append_replaces_packed_record(tmp_path: Path) -> None:
    store = Store(tmp_path).load()
    store.put("responses", "s", "g", {"key": "k", "error": "HTTP 429"})
    store.pack()
    retried = Store(tmp_path).load()
    retried.put("responses", "s", "g", {"key": "k", "text": "answer"})
    assert Store(tmp_path).load().get("responses", "k") == {"key": "k", "text": "answer"}
    retried.pack()
    assert Store(tmp_path).load().get("responses", "k") == {"key": "k", "text": "answer"}


def test_store_round_trip_and_deterministic_pack(tmp_path: Path) -> None:
    store = Store(tmp_path)
    for i in range(5):
        store.put("responses", "s", "g", {"key": f"k{4 - i}", "n": i})
    store.put("responses", "s", "g", {"key": "k0", "n": 99})
    (tmp_path / "responses" / "s" / "g.jsonl").open("a").write('{"key": "broken"')
    assert Store(tmp_path).load().get("responses", "k0") == {"key": "k0", "n": 99}
    assert store.pack() == 5
    packed = tmp_path / "responses" / "s" / "g.jsonl.gz"
    first = packed.read_bytes()
    assert [r["key"] for r in iter_records(packed)] == ["k0", "k1", "k2", "k3", "k4"]
    store.put("responses", "s", "g", {"key": "k9", "n": 9})
    store.pack()
    assert len(list(iter_records(packed))) == 6 and not (tmp_path / "responses" / "s" / "g.jsonl").exists()
    reloaded = Store(tmp_path).load()
    assert reloaded.get("responses", "k9") == {"key": "k9", "n": 9} and first != packed.read_bytes()


def test_metrics() -> None:
    assert metrics.clopper_pearson_upper(0, 30) == pytest.approx(0.0950, abs=1e-4)
    assert metrics.clopper_pearson_upper(0, 59) == pytest.approx(0.0495, abs=1e-4)
    assert metrics.clopper_pearson_upper(2, 93) < 0.07 and metrics.clopper_pearson_upper(0, 0) == 1.0
    assert metrics.clopper_pearson_upper(5, 5) == 1.0
    assert metrics.roc_auc([1, 1, 0, 0], [0.9, 0.8, 0.3, 0.8]) == pytest.approx(0.875)
    assert metrics.roc_auc([1, 1], [0.1, 0.2]) is None
    truth, pred = ["light", "heavy", "medium", "light"], ["light", "heavy", "light", "light"]
    assert metrics.accuracy(truth, pred) == 0.75 and metrics.accuracy([], []) == 0.0
    assert metrics.macro_f1(truth, pred, ["light", "medium", "heavy"]) == pytest.approx((0.8 + 0 + 1) / 3)
    assert metrics.confusion(truth, pred, ["light", "medium", "heavy"]) == [[2, 0, 0], [1, 0, 0], [0, 0, 1]]
    assert metrics.bootstrap([1.0, 0.0, 1.0, 1.0], 7) == metrics.bootstrap([1.0, 0.0, 1.0, 1.0], 7)
    assert metrics.bootstrap([], 1) == (0.0, 0.0) and metrics.percentile([], 0.5) == 0.0
    assert metrics.percentile([1, 2, 3, 4], 0.5) == 2.5
    assert metrics.summary([1.0, 1.0], 1)["mean"] == 1.0


def test_lock_file_pins_downloads(root: Path) -> None:
    from conformance_eval.fetch import FetchError, ensure

    raw = root / "datasets" / "raw"
    raw.mkdir(parents=True)
    (raw / "data.jsonl").write_text('{"a": 1}\n')
    ensure("demo", "https://example.invalid/data.jsonl", "data.jsonl", root / "datasets")
    lock = json.loads((root / "datasets" / "lock.json").read_text())
    assert len(lock["demo"]["sha256"]) == 64
    (raw / "data.jsonl").write_text('{"a": 2}\n')
    with pytest.raises(FetchError, match="checksum"):
        ensure("demo", "https://example.invalid/data.jsonl", "data.jsonl", root / "datasets")
    with pytest.raises(FetchError, match="by hand"):
        ensure("other", "http://127.0.0.1:9/none.jsonl", "none.jsonl", root / "datasets", timeout=2)


def test_hugging_face_rows_are_saved_and_pinned(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import httpx

    from conformance_eval import fetch

    rows = [{"task_id": f"T/{i}", "value": i} for i in range(150)]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/splits":
            return httpx.Response(200, json={"splits": [{"split": "v0.1.3"}, {"split": "v0.1.5"}]})
        offset, length = int(request.url.params["offset"]), int(request.url.params["length"])
        assert request.url.params["split"] == "v0.1.5"  # the requested split does not exist: the latest is used
        page = [{"row": r} for r in rows[offset : offset + length]]
        return httpx.Response(200, json={"rows": page, "num_rows_total": len(rows)})

    real = httpx.Client
    monkeypatch.setattr(fetch.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    path = fetch.ensure_hf_rows("demo", "org/data", "v0.1.4", "demo.jsonl", root / "datasets")
    assert [r["task_id"] for r in fetch.read_jsonl(path)] == [r["task_id"] for r in rows]
    lock = json.loads((root / "datasets" / "lock.json").read_text())
    assert lock["demo"]["split"] == "v0.1.5" and len(lock["demo"]["sha256"]) == 64
    assert fetch.ensure_hf_rows("demo", "org/data", "v0.1.4", "demo.jsonl", root / "datasets") == path
    path.write_text('{"changed": true}\n')
    with pytest.raises(fetch.FetchError, match="checksum"):
        fetch.ensure_hf_rows("demo", "org/data", "v0.1.4", "demo.jsonl", root / "datasets")


def test_reasoning_tokens_are_billed_as_output() -> None:
    from conformance_eval.prices import GroupPrice, billed_output_tokens

    assert billed_output_tokens(500, 300) == 500  # reasoning already inside the completion tokens
    assert billed_output_tokens(16000, 16123) == 16123  # a provider reporting more reasoning than output
    price = GroupPrice("g", "m", 1.0, 10.0, {}, False, "")
    assert price.cost_of({"input_tokens": 1000, "output_tokens": 100, "reasoning_tokens": 2000}) == pytest.approx(
        (1000 * 1.0 + 2000 * 10.0) / 1_000_000
    )
