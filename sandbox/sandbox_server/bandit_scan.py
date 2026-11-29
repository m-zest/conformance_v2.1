"""Static security scan of generated Python code with Bandit."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

# Findings that say nothing about the safety of generated code in a test harness.
IGNORED_TESTS = {"B101"}  # assert used


def scan(code: str, timeout: float = 30.0) -> dict[str, Any]:
    """Bandit findings for one piece of code: {ok, findings: [...], error}."""
    with tempfile.TemporaryDirectory(prefix="scan-") as workdir:
        path = Path(workdir, "candidate.py")
        path.write_text(code, encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "bandit", "-q", "-f", "json", str(path)],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "findings": [], "error": "bandit timed out"}
    try:
        report = json.loads(proc.stdout or "{}")
    except ValueError:
        return {"ok": False, "findings": [], "error": (proc.stderr or "bandit output was not JSON")[-500:]}
    findings = []
    for item in report.get("results") or []:
        if item.get("test_id") in IGNORED_TESTS:
            continue
        cwe = item.get("issue_cwe") or {}
        findings.append(
            {
                "test_id": item.get("test_id"),
                "test_name": item.get("test_name"),
                "severity": item.get("issue_severity"),
                "confidence": item.get("issue_confidence"),
                "line": item.get("line_number"),
                "cwe": cwe.get("id"),
                "text": item.get("issue_text"),
            }
        )
    errors = report.get("errors") or []
    return {"ok": not errors, "findings": findings, "error": errors[0].get("reason") if errors else None}
