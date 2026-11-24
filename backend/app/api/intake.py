"""Public request form: employees submit an AI tool or use case for review without a dashboard account.

Submissions become use cases in the AI inventory with a pending review for every team.
The submitter receives a reference and can check the review status with it and their email address.

The form is not behind a login, so it is rate limited per address and carries a hidden
honeypot field. Identity in a submission is self-declared. In production publish the form
behind your single sign-on (for example an authenticating reverse proxy).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import notifications
from ..config import settings
from ..db import get_session
from ..models import UseCase
from .common import iso
from .inventory import (AUDIENCES, DATA_CATEGORIES, DECISION_LABELS, REVIEW_STATUSES, _ensure_reviews, decision,
                        register, teams)

log = logging.getLogger("conformance.intake")
router = APIRouter(prefix="/api/intake", tags=["intake"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USAGE = {"idea": "proposed", "trying": "pilot", "regular": "production"}
OVERSIGHT = {
    "always": "A person always reviews the output before it is used.",
    "sometimes": "A person reviews the output some of the time.",
    "never": "The output is used without a person reviewing it.",
}


class RateLimit:
    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = defaultdict(list)

    def allow(self, key: str, limit: int, window: float = 3600) -> bool:
        now = time.monotonic()
        self._hits[key] = [t for t in self._hits[key] if now - t < window]
        if len(self._hits[key]) >= limit:
            return False
        self._hits[key].append(now)
        return True


rate_limit = RateLimit()


class IntakeBody(BaseModel):
    requester_name: str = Field(min_length=2, max_length=160)
    requester_email: str = Field(min_length=5, max_length=255)
    department: str = Field(default="", max_length=120)
    name: str = Field(min_length=3, max_length=200)
    purpose: str = Field(min_length=10, max_length=5000)
    ai_system: str = Field(default="", max_length=200)
    vendor: str = Field(default="", max_length=120)
    usage: str = "idea"
    audience: str = "internal"
    expected_users: str = Field(default="", max_length=40)
    data_categories: list[str] = []
    pii_details: str = Field(default="", max_length=5000)
    automated_decisions: bool = False
    oversight: str = "always"
    notes: str = Field(default="", max_length=5000)
    website: str = ""   # honeypot: real people never see or fill this field


def _require_enabled() -> None:
    if not settings.intake_enabled:
        raise HTTPException(404, "The request form is not enabled")


@router.get("/config")
async def config():
    _require_enabled()
    return {"company": settings.company_name, "teams": teams(), "data_categories": DATA_CATEGORIES,
            "audiences": AUDIENCES}


@router.post("")
async def submit(body: IntakeBody, request: Request, session: AsyncSession = Depends(get_session)):
    _require_enabled()
    client = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    if not rate_limit.allow(client, settings.intake_per_hour):
        raise HTTPException(429, "Too many requests from this address. Try again later.")
    if body.website:
        raise HTTPException(400, "The request could not be accepted")
    email = body.requester_email.strip().lower()
    if not EMAIL.match(email):
        raise HTTPException(400, "Enter a valid email address")
    if body.usage not in USAGE or body.audience not in AUDIENCES or body.oversight not in OVERSIGHT:
        raise HTTPException(400, "Invalid answer in the form")
    if any(c not in DATA_CATEGORIES for c in body.data_categories):
        raise HTTPException(400, "Unknown data category")
    sensitive = {"personal", "special", "employee", "customer", "financial"} & set(body.data_categories)
    if sensitive and len(body.pii_details.strip()) < 3:
        raise HTTPException(400, "Describe which personal or sensitive data will be used")

    values = {
        "name": body.name.strip(), "purpose": body.purpose.strip(), "owner_name": body.requester_name.strip(),
        "owner_email": email, "department": body.department.strip(), "stage": USAGE[body.usage],
        "risk_class": "unassessed", "ai_system": body.ai_system.strip(), "vendor": body.vendor.strip(),
        "app_id": None, "audience": body.audience, "data_categories": body.data_categories,
        "pii_details": body.pii_details.strip(), "automated_decisions": body.automated_decisions,
        "expected_users": body.expected_users.strip(), "human_oversight": OVERSIGHT[body.oversight],
    }
    u = await register(session, values, f"{email} (request form)", source="request_form",
                       note=body.notes.strip() and f"Additional information from the requester: {body.notes.strip()}")
    await session.commit()
    log.info("new AI use case request %s from the request form", u.ref)

    flags = []
    if "special" in body.data_categories:
        flags.append("special category data")
    if body.automated_decisions:
        flags.append("decisions about people")
    if body.audience != "internal":
        flags.append(f"used by {AUDIENCES[body.audience].lower()}")
    summary = f"{body.requester_name.strip()} ({body.department.strip() or 'no department'}) requested \"{u.name}\"."
    if flags:
        summary += " Needs attention: " + ", ".join(flags) + "."
    if any(c["configured"] for c in notifications.channels()):
        asyncio.create_task(notifications.send({
            "id": u.id, "title": f"New AI use case request {u.ref}", "summary": summary,
            "severity": "high" if flags else "medium", "user": body.requester_name.strip(), "tool": u.name,
            "source": "request_form", "url": f"{settings.dashboard_url}/inventory?id={u.id}"},
            event="inventory.requested"))
    return {"ref": u.ref, "name": u.name, "teams": teams()}


@router.get("/status")
async def status(ref: str, email: str, request: Request, session: AsyncSession = Depends(get_session)):
    """Review status for the requester. Needs both the reference and the requester's email address."""
    _require_enabled()
    client = request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")
    if not rate_limit.allow("status:" + client, 60):
        raise HTTPException(429, "Too many lookups. Try again later.")
    u = (await session.execute(select(UseCase).where(
        func.upper(UseCase.ref) == ref.strip().upper(),
        func.lower(UseCase.owner_email) == email.strip().lower()))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "No request matches this reference and email address")
    reviews = (await _ensure_reviews(session, [u.id]))[u.id]
    statuses = [r.status for r in reviews]
    overall = decision(statuses)
    return {
        "ref": u.ref, "name": u.name, "submitted_at": iso(u.created_at), "updated_at": iso(u.updated_at),
        "decision": overall, "decision_label": DECISION_LABELS[overall],
        "reviews": [{"team": r.team, "status": r.status, "status_label": REVIEW_STATUSES[r.status],
                     "decided_at": iso(r.decided_at),
                     # Notes are shared only when the requester has to act on them.
                     "note": r.note if r.status in ("changes_requested", "rejected") else ""} for r in reviews],
    }
