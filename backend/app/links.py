"""Personal links for people without a console account: review team members and requesters.

A link carries an identifier and an HMAC over it, keyed with the installation secret, so nothing
secret is stored in the database and the console can show the same link again at any time.
A reviewer link is invalidated by revoking the reviewer or issuing a new link (which bumps its
version). The token sits in the URL fragment (after #), which browsers never send to the server,
so it does not appear in access logs or Referer headers.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

from .config import settings


def _mac(message: str) -> str:
    digest = hmac.new(settings.secret_key.encode(), message.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:24]).decode().rstrip("=")


def reviewer_token(reviewer_id: str, version: int) -> str:
    return f"r.{reviewer_id}.{_mac(f'reviewer:{reviewer_id}:{version}')}"


def requester_token(use_case_id: str, ref: str) -> str:
    return f"q.{use_case_id}.{_mac(f'requester:{use_case_id}:{ref}')}"


def parse(token: str, kind: str) -> tuple[str, str] | None:
    """Split a token into (identifier, mac) when it has the expected shape."""
    parts = (token or "").strip().split(".")
    if len(parts) != 3 or parts[0] != kind or not parts[1].isalnum() or len(parts[1]) > 40:
        return None
    return parts[1], parts[2]


def matches(token: str, expected: str) -> bool:
    return hmac.compare_digest(token.strip().encode(), expected.encode())


def reviewer_link(reviewer_id: str, version: int) -> str:
    return f"{settings.dashboard_url}/review#{reviewer_token(reviewer_id, version)}"


def requester_link(use_case_id: str, ref: str) -> str:
    return f"{settings.dashboard_url}/request/track#{requester_token(use_case_id, ref)}"
