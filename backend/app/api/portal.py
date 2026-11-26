"""Review portal: review team members decide on AI use cases through a personal link, without a console account.

Console administrators and analysts create a reviewer (name, email, team) and send them their link.
The reviewer sees the requests waiting for their team, the full details of each request, every
team's decision and the discussion, and records their team's decision and comments. Everything is
written to the same inventory tables the console reads, so the console shows it at once.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import defaultdict
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import links, notifications
from ..config import settings
from ..db import get_session, utcnow
from ..models import Admin, Application, Reviewer, UseCase, UseCaseComment
from ..security import analyst_or_admin, audit
from .common import iso
from .inventory import (AUDIENCES, DATA_CATEGORIES, DECISION_LABELS, REVIEW_STATUSES, RISK_CLASSES, STAGES,
                        _ensure_reviews, _load, _usage, add_comment, decision, note_shared, notify_requester,
                        record_decision, teams)

router = APIRouter(tags=["review portal"])
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ------------------------------------------------------------------ console: managing reviewers

class ReviewerBody(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    email: str = Field(min_length=5, max_length=255)
    team: str


def _reviewer_public(r: Reviewer) -> dict:
    return {"id": r.id, "name": r.name, "email": r.email, "team": r.team, "created_at": iso(r.created_at),
            "created_by": r.created_by, "last_used_at": iso(r.last_used_at), "revoked": r.revoked_at is not None,
            "link": None if r.revoked_at else links.reviewer_link(r.id, r.link_version)}


@router.get("/api/reviewers")
async def list_reviewers(_: Admin = Depends(analyst_or_admin), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(Reviewer).order_by(Reviewer.revoked_at.is_not(None), Reviewer.team,
                                                            Reviewer.name))).scalars().all()
    return {"items": [_reviewer_public(r) for r in rows], "teams": teams(),
            "email_enabled": notifications.email_enabled()}


def _invite(r: Reviewer) -> None:
    body = (f"Hello {r.name},\n\nYou have been added as a reviewer for the {r.team} team in the AI use case "
            f"review process{' of ' + settings.company_name if settings.company_name else ''}.\n\n"
            f"Open your personal review page to see the requests waiting for your team and record your "
            f"decision:\n{links.reviewer_link(r.id, r.link_version)}\n\n"
            f"Keep this link to yourself. It works without a password.\n")
    asyncio.create_task(notifications.email([r.email], f"Your AI use case review link ({r.team})", body))


@router.post("/api/reviewers")
async def create_reviewer(body: ReviewerBody, actor: Admin = Depends(analyst_or_admin),
                          session: AsyncSession = Depends(get_session)):
    email = body.email.strip().lower()
    if not EMAIL.match(email):
        raise HTTPException(400, "Enter a valid email address")
    if body.team not in teams():
        raise HTTPException(400, "Unknown review team")
    r = Reviewer(name=body.name.strip(), email=email, team=body.team, created_by=actor.email)
    session.add(r)
    await audit(session, actor.email, "reviewer.created", email, {"team": body.team})
    await session.commit()
    _invite(r)
    return _reviewer_public(r)


async def _get_reviewer(session: AsyncSession, reviewer_id: str) -> Reviewer:
    r = (await session.execute(select(Reviewer).where(Reviewer.id == reviewer_id))).scalar_one_or_none()
    if r is None:
        raise HTTPException(404, "Reviewer not found")
    return r


@router.post("/api/reviewers/{reviewer_id}/new-link")
async def new_link(reviewer_id: str, actor: Admin = Depends(analyst_or_admin),
                   session: AsyncSession = Depends(get_session)):
    """Issue a new link. The previous one stops working."""
    r = await _get_reviewer(session, reviewer_id)
    r.link_version += 1
    r.revoked_at = None
    await audit(session, actor.email, "reviewer.new_link", r.email, {"team": r.team})
    await session.commit()
    _invite(r)
    return _reviewer_public(r)


@router.delete("/api/reviewers/{reviewer_id}")
async def revoke_reviewer(reviewer_id: str, actor: Admin = Depends(analyst_or_admin),
                          session: AsyncSession = Depends(get_session)):
    r = await _get_reviewer(session, reviewer_id)
    if r.revoked_at is None:
        r.revoked_at = utcnow()
        await audit(session, actor.email, "reviewer.revoked", r.email, {"team": r.team})
        await session.commit()
    return _reviewer_public(r)


# ------------------------------------------------------------------ the portal itself

class _Failures:
    """Slows down guessing: an address with many invalid links is refused for a while."""

    def __init__(self, limit: int = 20, window: float = 600) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, list[float]] = defaultdict(list)

    def blocked(self, key: str) -> bool:
        now = time.monotonic()
        self._hits[key] = [t for t in self._hits[key] if now - t < self.window]
        return len(self._hits[key]) >= self.limit

    def fail(self, key: str) -> None:
        self._hits[key].append(time.monotonic())


failures = _Failures()


def bearer(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else ""


def client_address(request: Request) -> str:
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


async def current_reviewer(request: Request, session: AsyncSession = Depends(get_session)) -> Reviewer:
    address = client_address(request)
    if failures.blocked(address):
        raise HTTPException(429, "Too many attempts with invalid links. Try again in a few minutes.")
    token = bearer(request)
    parsed = links.parse(token, "r")
    r = None
    if parsed:
        r = (await session.execute(select(Reviewer).where(Reviewer.id == parsed[0]))).scalar_one_or_none()
    if r is None or r.revoked_at is not None or not links.matches(token, links.reviewer_token(r.id, r.link_version)):
        failures.fail(address)
        raise HTTPException(401, "This review link is not valid any more. Ask the AI governance team for a new one.")
    if r.team not in teams():
        raise HTTPException(403, f"The {r.team} team is no longer part of the review process.")
    now = utcnow()
    if r.last_used_at is None or now - r.last_used_at > timedelta(minutes=5):
        r.last_used_at = now
        await session.commit()
    return r


def _flags(u: UseCase) -> list[str]:
    flags = []
    if "special" in (u.data_categories or []):
        flags.append("Special category data")
    if u.automated_decisions:
        flags.append("Decisions about people")
    if u.audience != "internal":
        flags.append(f"Used by {AUDIENCES.get(u.audience, u.audience).lower()}")
    if u.risk_class in ("high", "prohibited"):
        flags.append(f"{RISK_CLASSES[u.risk_class]} risk")
    return flags


def _summary(u: UseCase, reviews: list, team: str) -> dict:
    mine = next((r for r in reviews if r.team == team), None)
    overall = decision([r.status for r in reviews])
    return {"id": u.id, "ref": u.ref, "name": u.name, "department": u.department, "owner_name": u.owner_name,
            "created_at": iso(u.created_at), "updated_at": iso(u.updated_at), "stage": u.stage,
            "stage_label": STAGES.get(u.stage, u.stage), "risk_class": u.risk_class,
            "decision": overall, "decision_label": DECISION_LABELS[overall],
            "my_status": mine.status if mine else "pending",
            "reviews": [{"team": r.team, "status": r.status} for r in reviews], "flags": _flags(u)}


@router.get("/api/review/me")
async def me(r: Reviewer = Depends(current_reviewer)):
    return {"name": r.name, "email": r.email, "team": r.team, "teams": teams(), "company": settings.company_name,
            "review_statuses": REVIEW_STATUSES}


@router.get("/api/review/cases")
async def cases(r: Reviewer = Depends(current_reviewer), session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(UseCase).order_by(UseCase.created_at.desc()))).scalars().all()
    reviews = await _ensure_reviews(session, [u.id for u in rows])
    items = [_summary(u, reviews[u.id], r.team) for u in rows]
    waiting = [i for i in items if i["my_status"] == "pending" and i["stage"] != "retired"]
    return {"items": items, "counts": {"waiting": len(waiting), "all": len(items),
                                       "decided": len(items) - len([i for i in items if i["my_status"] == "pending"])}}


async def portal_detail(session: AsyncSession, u: UseCase, team: str | None) -> dict:
    reviews = (await _ensure_reviews(session, [u.id]))[u.id]
    comments = (await session.execute(select(UseCaseComment).where(UseCaseComment.use_case_id == u.id)
                                      .order_by(UseCaseComment.ts, UseCaseComment.id))).scalars().all()
    usage = None
    tool = None
    if u.app_id:
        app = (await session.execute(select(Application).where(Application.id == u.app_id))).scalar_one_or_none()
        tool = app.name if app else None
        usage = (await _usage(session, [u.app_id])).get(u.app_id)
    return {
        **_summary(u, reviews, team or ""),
        "purpose": u.purpose, "owner_email": u.owner_email, "ai_system": u.ai_system, "vendor": u.vendor,
        "audience": AUDIENCES.get(u.audience, u.audience),
        "data_categories": [DATA_CATEGORIES.get(c, c) for c in u.data_categories or []],
        "pii_details": u.pii_details, "automated_decisions": u.automated_decisions,
        "expected_users": u.expected_users, "human_oversight": u.human_oversight,
        "risk_label": RISK_CLASSES.get(u.risk_class, u.risk_class), "source": u.source, "tool": tool, "usage": usage,
        "reviews": [{"team": x.team, "status": x.status, "status_label": REVIEW_STATUSES[x.status],
                     "reviewer": x.reviewer, "decided_at": iso(x.decided_at), "note": x.note,
                     "note_shared": note_shared(x)} for x in reviews],
        "comments": [{"id": c.id, "ts": iso(c.ts), "author": c.author, "team": c.team, "kind": c.kind,
                      "text": c.text, "shared": c.kind == "requester" or bool(c.shared)} for c in comments],
    }


@router.get("/api/review/cases/{use_case_id}")
async def case(use_case_id: str, r: Reviewer = Depends(current_reviewer), session: AsyncSession = Depends(get_session)):
    return await portal_detail(session, await _load(session, use_case_id), r.team)


class DecisionBody(BaseModel):
    status: str
    note: str = Field(default="", max_length=5000)
    share_note: bool | None = None


class PortalComment(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    share: bool = False


@router.post("/api/review/cases/{use_case_id}/decision")
async def decide(use_case_id: str, body: DecisionBody, r: Reviewer = Depends(current_reviewer),
                 session: AsyncSession = Depends(get_session)):
    u = await _load(session, use_case_id)
    await record_decision(session, u, r.team, body.status, body.note, body.share_note, r.email,
                          via=" (review portal)")
    await session.commit()
    if body.status != "pending":
        notify_requester(u, f"{r.team}: {REVIEW_STATUSES[body.status]}.")
    return await portal_detail(session, u, r.team)


@router.post("/api/review/cases/{use_case_id}/comments")
async def comment(use_case_id: str, body: PortalComment, r: Reviewer = Depends(current_reviewer),
                  session: AsyncSession = Depends(get_session)):
    u = await _load(session, use_case_id)
    await add_comment(session, u, body.text, r.email, r.team, body.share)
    await session.commit()
    if body.share:
        notify_requester(u, f"The {r.team} team added a comment to your request.")
    return await portal_detail(session, u, r.team)
