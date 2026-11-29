"""Proof that the cache and the reports hold no keys, headers or gateway credentials.

Three rules, applied to every record in cache/ and every file in reports/ and datasets/selfcheck.json:
1. no field of a record is named like a credential or an HTTP auth header;
2. no value contains the value of a secret this process knows (the LiteLLM key, provider and AWS keys,
   the sandbox token, a gateway key);
3. no value matches the shape of a known credential (provider keys, gateway keys, AWS access keys,
   bearer tokens, JWTs).
Rule 3 can be set off by a model that writes an example key into an answer. Such a finding is
reviewed by a person and, if it is not a real credential, recorded in cache/secrets-allowlist.json
with its fingerprint. Rules 1 and 2 have no allowlist.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cache import iter_records

HEADER_FIELDS = {
    "authorization",
    "proxy-authorization",
    "x-api-key",
    "api-key",
    "api_key",
    "apikey",
    "x-compliance-token",
    "x-sandbox-token",
    "cookie",
    "set-cookie",
    "x-amz-security-token",
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
    "master_key",
    "headers",
}
SECRET_ENV = (
    "LITELLM_MASTER_KEY",
    "ROUTING_UPSTREAM_KEY",
    "ROUTING_GROQ_API_KEY",
    "ROUTING_ANTHROPIC_API_KEY",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "AWS_BEARER_TOKEN_BEDROCK",
    "SANDBOX_TOKEN",
    "DEMO_APP_KEY",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "SECRET_KEY",
)
PATTERNS = {
    "anthropic_key": re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    "openai_key": re.compile(r"\bsk-(?!ant-)(?:proj-)?[A-Za-z0-9_\-]{32,}"),
    "groq_key": re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    "gateway_key": re.compile(r"\bgw_[A-Za-z0-9_\-]{24,}"),
    "aws_access_key": re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    "bedrock_api_key": re.compile(r"\bABSK[A-Za-z0-9+/=]{40,}"),
    "bearer_token": re.compile(r"\bBearer\s+[A-Za-z0-9._~+/\-]{24,}=*"),
    "jwt": re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
}


@dataclass(frozen=True)
class Finding:
    rule: str
    file: str
    where: str
    fingerprint: str
    preview: str

    def line(self) -> str:
        return f"{self.rule:18s} {self.file} {self.where} {self.preview} ({self.fingerprint[:12]})"


def _known_secrets() -> list[str]:
    return [v for v in (os.getenv(name, "") for name in SECRET_ENV) if len(v) >= 8]


def _walk(value: Any, path: str = "") -> Iterator[tuple[str, str | None, Any]]:
    """(path, key name or None, leaf value) for every node of a JSON value."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield f"{path}.{key}", str(key), item
            yield from _walk(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(item, f"{path}[{index}]")


def _mask(text: str) -> str:
    return text[:6] + "…" if len(text) > 6 else "…"


def _fingerprint(rule: str, text: str) -> str:
    return hashlib.sha256(f"{rule}:{text}".encode()).hexdigest()


def scan_value(record: Any, file: str, where: str, secrets: list[str]) -> list[Finding]:
    findings = []
    nodes = [(where, None, record)] + [(where + p, k, v) for p, k, v in _walk(record)]
    for path, key, leaf in nodes:
        if key is not None and key.lower() in HEADER_FIELDS:
            findings.append(Finding("credential_field", file, path, _fingerprint("field", path), key))
        if not isinstance(leaf, str):
            continue
        for secret in secrets:
            if secret in leaf:
                findings.append(Finding("known_secret", file, path, _fingerprint("known", secret), _mask(secret)))
        for rule, pattern in PATTERNS.items():
            for match in pattern.finditer(leaf):
                findings.append(Finding(rule, file, path, _fingerprint(rule, match.group()), _mask(match.group())))
    return findings


def _allowlist(root: Path) -> set[str]:
    path = root / "cache" / "secrets-allowlist.json"
    if not path.exists():
        return set()
    data = json.loads(path.read_text(encoding="utf-8"))
    return {str(item["fingerprint"]) for item in data.get("allowed", []) if item.get("fingerprint")}


def scan(root: Path) -> tuple[list[Finding], int]:
    """Findings that block a commit, and the number of records and files checked."""
    secrets = _known_secrets()
    allowed = _allowlist(root)
    findings: list[Finding] = []
    checked = 0
    cache = root / "cache"
    for path in sorted(cache.rglob("*")) if cache.exists() else []:
        if not path.is_file() or path.name == "secrets-allowlist.json":
            continue
        rel = str(path.relative_to(root))
        if path.suffix in (".jsonl", ".gz"):
            for record in iter_records(path):
                checked += 1
                findings += scan_value(record, rel, f"[{record.get('key', '?')[:12]}]", secrets)
        else:
            checked += 1
            findings += scan_value(path.read_text(encoding="utf-8", errors="replace"), rel, "", secrets)
    others = [root / "datasets" / "selfcheck.json", *sorted((root / "reports").rglob("*"))]
    for path in others:
        if not path.is_file() or path.suffix in (".png", ".svg"):
            continue
        checked += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = str(path.relative_to(root))
        try:
            findings += scan_value(json.loads(text), rel, "", secrets)
        except ValueError:
            findings += scan_value(text, rel, "", secrets)
    blocking = [f for f in findings if f.rule in ("credential_field", "known_secret") or f.fingerprint not in allowed]
    return blocking, checked
