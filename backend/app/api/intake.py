"""Public request form: employees submit an AI tool or use case for review without a dashboard account.

Submissions become use cases in the AI inventory with a pending review for every team.
The submitter receives a reference and a private link. The link shows what they submitted, each
team's status, the notes and comments the teams chose to share, and lets them reply. The older
lookup with reference and email address still works and shows the status only.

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

from .. import links, notifications
from ..config import settings
from ..db import get_session
from ..models import Reviewer, UseCase, UseCaseComment
from .common import iso
from .inventory import (AUDIENCES, DATA_CATEGORIES, DECISION_LABELS, REVIEW_STATUSES, STAGES, _ensure_reviews,
                        add_comment, comment_shared, decision, note_shared, register, teams)
from .portal import bearer, client_address, failures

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

    link = links.requester_link(u.id, u.ref)
    if notifications.email_enabled():
        asyncio.create_task(notifications.email([email], f"Your AI request {u.ref} was received", (
            f"Hello {body.requester_name.strip()},\n\nYour request \"{u.name}\" ({u.ref}) was received and sent to "
            f"{', '.join(teams())} for review.\n\nFollow the review, read the teams' notes and reply at your "
            f"private link:\n{link}\n\nKeep this link to yourself. Anyone with it can see the request.\n")))
        reviewers = (await session.execute(select(Reviewer).where(Reviewer.revoked_at.is_(None)))).scalars().all()
        for r in reviewers:
            if r.team in teams():
                asyncio.create_task(notifications.email([r.email], f"New AI request {u.ref} waits for {r.team}", (
                    f"Hello {r.name},\n\n{summary}\n\nOpen your review page to read it and record the "
                    f"{r.team} decision:\n{links.reviewer_link(r.id, r.link_version)}\n")))
    return {"ref": u.ref, "name": u.name, "teams": teams(), "link": link,
            "emailed": notifications.email_enabled()}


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


# ------------------------------------------------------------------ the requester's private link

async def _requester_case(request: Request, session: AsyncSession) -> UseCase:
    address = client_address(request)
    if failures.blocked(address):
        raise HTTPException(429, "Too many attempts with invalid links. Try again in a few minutes.")
    token = bearer(request)
    parsed = links.parse(token, "q")
    u = None
    if parsed:
        u = (await session.execute(select(UseCase).where(UseCase.id == parsed[0]))).scalar_one_or_none()
    if u is None or not links.matches(token, links.requester_token(u.id, u.ref)):
        failures.fail(address)
        raise HTTPException(401, "This link is not valid. Use the link from your confirmation, or ask the AI "
                                 "governance team for it.")
    return u


async def _track(session: AsyncSession, u: UseCase) -> dict:
    reviews = (await _ensure_reviews(session, [u.id]))[u.id]
    overall = decision([r.status for r in reviews])
    comments = (await session.execute(select(UseCaseComment).where(UseCaseComment.use_case_id == u.id)
                                      .order_by(UseCaseComment.ts, UseCaseComment.id))).scalars().all()
    updates = []
    for c in comments:
        if c.kind == "decision":
            # The decision itself is always visible; the note only when the team shared it.
            text = c.text if c.shared else c.text.split(". ", 1)[0].rstrip(".") + "."
            prefix = f"{c.team}: "
            text = text[len(prefix):] if c.team and text.startswith(prefix) else text
            updates.append({"ts": iso(c.ts), "kind": "decision", "who": f"{c.team} team", "text": text})
        elif c.kind == "requester":
            updates.append({"ts": iso(c.ts), "kind": "requester", "who": "You", "text": c.text})
        elif c.kind == "comment" and comment_shared(c):
            updates.append({"ts": iso(c.ts), "kind": "comment",
                            "who": f"{c.team} team" if c.team else "AI governance team", "text": c.text})
    return {
        "ref": u.ref, "name": u.name, "submitted_at": iso(u.created_at), "updated_at": iso(u.updated_at),
        "decision": overall, "decision_label": DECISION_LABELS[overall], "company": settings.company_name,
        "details": {
            "requester": u.owner_name, "email": u.owner_email, "department": u.department, "purpose": u.purpose,
            "ai_system": u.ai_system, "vendor": u.vendor, "stage": STAGES.get(u.stage, u.stage),
            "audience": AUDIENCES.get(u.audience, u.audience),
            "data_categories": [DATA_CATEGORIES.get(c, c) for c in u.data_categories or []],
            "pii_details": u.pii_details, "automated_decisions": u.automated_decisions,
            "expected_users": u.expected_users, "human_oversight": u.human_oversight,
        },
        "reviews": [{"team": r.team, "status": r.status, "status_label": REVIEW_STATUSES[r.status],
                     "decided_at": iso(r.decided_at), "note": r.note if note_shared(r) else ""} for r in reviews],
        "updates": updates,
    }


@router.get("/track")
async def track(request: Request, session: AsyncSession = Depends(get_session)):
    """Everything the requester may see about their request. Needs the private link's token."""
    _require_enabled()
    return await _track(session, await _requester_case(request, session))


class ReplyBody(BaseModel):
    text: str = Field(min_length=2, max_length=5000)


@router.post("/track/reply")
async def reply(body: ReplyBody, request: Request, session: AsyncSession = Depends(get_session)):
    """The requester answers the teams, for example after changes were requested."""
    _require_enabled()
    u = await _requester_case(request, session)
    if not rate_limit.allow("reply:" + u.id, 30):
        raise HTTPException(429, "Too many replies. Try again later.")
    await add_comment(session, u, body.text, f"{u.owner_name or u.owner_email} (requester)", kind="requester")
    await session.commit()
    if any(c["configured"] for c in notifications.channels()):
        asyncio.create_task(notifications.send({
            "id": u.id, "title": f"Reply from the requester of {u.ref}",
            "summary": f"{u.owner_name or u.owner_email} replied on \"{u.name}\".", "severity": "low",
            "user": u.owner_name, "tool": u.name, "source": "request_form",
            "url": f"{settings.dashboard_url}/inventory?id={u.id}"}, event="inventory.reply"))
    return await _track(session, u)
