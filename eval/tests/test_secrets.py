from __future__ import annotations

import json
from pathlib import Path

import pytest

from conformance_eval.cache import Store
from conformance_eval.secrets_check import scan


def test_clean_cache_passes(tmp_path: Path) -> None:
    Store(tmp_path / "cache").put("responses", "s", "g", {"key": "k1", "text": "def f():\n    return 1\n"})
    findings, checked = scan(tmp_path)
    assert findings == [] and checked == 1


def test_header_fields_and_known_secrets_are_caught(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LITELLM_MASTER_KEY", "sk-routing-secret-value-123")
    store = Store(tmp_path / "cache")
    store.put("responses", "s", "g", {"key": "k1", "request": {"headers": {"Authorization": "x"}}})
    store.put("responses", "s", "g", {"key": "k2", "text": "key sk-routing-secret-value-123 leaked"})
    rules = sorted(f.rule for f in scan(tmp_path)[0])
    assert rules == ["credential_field", "credential_field", "known_secret"]


def test_credential_shapes_and_allowlist(tmp_path: Path) -> None:
    store = Store(tmp_path / "cache")
    samples = {
        "k1": "use gw_" + "a" * 30,
        "k2": "AKIA" + "ABCDEFGHIJKLMNOP",
        "k3": "Bearer " + "x" * 30,
        "k4": "sk-ant-" + "b" * 30,
        "k5": "gsk_" + "c" * 30,
        "k6": "eyJ" + "a" * 12 + ".eyJ" + "b" * 12 + "." + "c" * 12,
    }
    for key, text in samples.items():
        store.put("responses", "s", "g", {"key": key, "text": text})
    (tmp_path / "reports" / "r").mkdir(parents=True)
    (tmp_path / "reports" / "r" / "report.md").write_text("all good\n")
    findings, _ = scan(tmp_path)
    assert sorted(f.rule for f in findings) == sorted(
        ["gateway_key", "aws_access_key", "bearer_token", "anthropic_key", "groq_key", "jwt"]
    )
    allowed = [{"fingerprint": f.fingerprint, "reason": "example key written by a model"} for f in findings]
    (tmp_path / "cache" / "secrets-allowlist.json").write_text(json.dumps({"allowed": allowed}))
    assert scan(tmp_path)[0] == []
