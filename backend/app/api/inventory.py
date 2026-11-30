"""AI inventory: the register of AI use cases, their review by each team, and their live usage."""
from __future__ import annotations

import asyncio
import csv
import io
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import links, notifications
from ..config import settings
from ..db import get_session, utcnow
from ..models import Admin, Alert, Application, RequestImpact, RequestLog, UseCase, UseCaseComment, UseCaseReview
from ..security import analyst_or_admin, any_role, audit
from .common import app_brief, iso

router = APIRouter(prefix="/api/inventory", tags=["inventory"])

STAGES = {"proposed": "Proposed", "pilot": "Pilot", "production": "Production", "retired": "Retired"}
RISK_CLASSES = {"unassessed": "Not assessed", "minimal": "Minimal", "limited": "Limited", "high": "High",
                "prohibited": "Prohibited"}
AUDIENCES = {"internal": "Employees", "customers": "Customers", "public": "Public"}
REVIEW_STATUSES = {"pending": "Pending", "approved": "Approved", "changes_requested": "Changes requested",
                   "rejected": "Rejected", "not_applicable": "Not applicable"}
DATA_CATEGORIES = {
    "personal": "Personal data", "special": "Special category data", "employee": "Employee data",
    "customer": "Customer data", "financial": "Financial data", "confidential": "Confidential business data",
    "source_code": "Source code", "public": "Public information only",
}
EDITABLE = ("name", "purpose", "owner_name", "owner_email", "department", "stage", "risk_class", "ai_system", "vendor",
            "app_id", "audience", "data_categories", "pii_details", "automated_decisions", "expected_users",
            "human_oversight")
FIELD_LABELS = {"name": "name", "purpose": "purpose", "owner_name": "owner", "owner_email": "owner email",
                "department": "department", "stage": "stage", "risk_class": "risk class", "ai_system": "AI system",
                "vendor": "vendor", "app_id": "linked tool", "audience": "audience",
                "data_categories": "data categories", "pii_details": "personal data details",
                "automated_decisions": "decisions about people", "expected_users": "expected users",
                "human_oversight": "human oversight"}


def teams() -> list[str]:
    return list(settings.review_teams)


def decision(statuses: list[str]) -> str:
    """Overall decision from the team reviews."""
    if not statuses or all(s == "pending" for s in statuses):
        return "awaiting_review"
    if "rejected" in statuses:
        return "rejected"
    if "changes_requested" in statuses:
        return "changes_requested"
    if all(s in ("approved", "not_applicable") for s in statuses) and "approved" in statuses:
        return "approved"
    return "in_review"


DECISION_LABELS = {"awaiting_review": "Awaiting review", "in_review": "In review",
                   "changes_requested": "Changes requested", "approved": "Approved", "rejected": "Rejected"}


class UseCaseBody(BaseModel):
    name: str = Field(min_length=3, max_length=200)
    purpose: str = Field(default="", max_length=5000)
    owner_name: str = Field(default="", max_length=160)
    owner_email: str = Field(default="", max_length=255)
    department: str = Field(default="", max_length=120)
    stage: str = "proposed"
    risk_class: str = "unassessed"
    ai_system: str = Field(default="", max_length=200)
    vendor: str = Field(default="", max_length=120)
    app_id: str | None = None
    audience: str = "internal"
    data_categories: list[str] = []
    pii_details: str = Field(default="", max_length=5000)
    automated_decisions: bool = False
    expected_users: str = Field(default="", max_length=40)
    human_oversight: str = Field(default="", max_length=5000)


class UseCasePatch(BaseModel):
    name: str | None = Field(default=None, min_length=3, max_length=200)
    purpose: str | None = Field(default=None, max_length=5000)
    owner_name: str | None = Field(default=None, max_length=160)
    owner_email: str | None = Field(default=None, max_length=255)
    department: str | None = Field(default=None, max_length=120)
    stage: str | None = None
    risk_class: str | None = None
    ai_system: str | None = Field(default=None, max_length=200)
    vendor: str | None = Field(default=None, max_length=120)
    app_id: str | None = None
    audience: str | None = None
    data_categories: list[str] | None = None
    pii_details: str | None = Field(default=None, max_length=5000)
    automated_decisions: bool | None = None
    expected_users: str | None = Field(default=None, max_length=40)
    human_oversight: str | None = Field(default=None, max_length=5000)


class ReviewBody(BaseModel):
    status: str
    note: str = Field(default="", max_length=5000)
    share_note: bool | None = None   # show the note to the requester; default: only when they must act


class CommentBody(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    team: str | None = None
    share: bool = False          # show the comment to the requester


def note_shared(r: UseCaseReview) -> bool:
    """Whether the requester sees this team's note."""
    if not r.note:
        return False
    if r.note_shared is None:   # decided before sharing was a choice
        return r.status in ("changes_requested", "rejected")
    return bool(r.note_shared)


def comment_shared(c: UseCaseComment) -> bool:
    return c.kind == "requester" or bool(c.shared)


def _validate(values: dict) -> None:
    if "stage" in values and values["stage"] not in STAGES:
        raise HTTPException(400, "Unknown stage")
    if "risk_class" in values and values["risk_class"] not in RISK_CLASSES:
        raise HTTPException(400, "Unknown risk class")
    if "audience" in values and values["audience"] not in AUDIENCES:
        raise HTTPException(400, "Unknown audience")
    if "data_categories" in values and any(c not in DATA_CATEGORIES for c in values["data_categories"] or []):
        raise HTTPException(400, "Unknown data category")


async def _check_app(session: AsyncSession, app_id: str | None) -> None:
    if app_id and (await session.execute(select(Application.id).where(Application.id == app_id))).first() is None:
        raise HTTPException(400, "The linked tool does not exist")


async def _ensure_reviews(session: AsyncSession, use_case_ids: list[str]) -> dict[str, list[UseCaseReview]]:
    """Reviews per use case, creating pending rows for teams added since the use case was registered."""
    rows = (await session.execute(select(UseCaseReview).where(UseCaseReview.use_case_id.in_(use_case_ids)))).scalars().all()
    by_case: dict[str, dict[str, UseCaseReview]] = {uid: {} for uid in use_case_ids}
    for r in rows:
        by_case[r.use_case_id][r.team] = r
    created = False
    for uid in use_case_ids:
        for team in teams():
            if team not in by_case[uid]:
                review = UseCaseReview(use_case_id=uid, team=team, status="pending")
                session.add(review)
                by_case[uid][team] = review
                created = True
    if created:
        await session.commit()
    order = {t: i for i, t in enumerate(teams())}
    return {uid: sorted((r for r in reviews.values() if r.team in order), key=lambda r: order[r.team])
            for uid, reviews in by_case.items()}


async def _usage(session: AsyncSession, app_ids: list[str]) -> dict[str, dict]:
    if not app_ids:
        return {}
    since = utcnow() - timedelta(days=30)
    rows = (await session.execute(select(
        RequestLog.app_id, func.count(RequestLog.id), func.count(func.distinct(RequestLog.user_id)),
        func.sum(case((RequestLog.new_finding_count > 0, 1), else_=0)),
        func.sum(case((RequestLog.action == "blocked", 1), else_=0)), func.max(RequestLog.ts),
    ).where(RequestLog.app_id.in_(app_ids), RequestLog.ts >= since).group_by(RequestLog.app_id))).all()
    alerts = dict((await session.execute(select(Alert.app_id, func.count(Alert.id)).where(
        Alert.app_id.in_(app_ids), Alert.status.in_(("open", "acknowledged"))).group_by(Alert.app_id))).all())
    out = {aid: {"interactions": 0, "users": 0, "flagged": 0, "blocked": 0, "last": None, "open_alerts": 0}
           for aid in app_ids}
    for aid, count, users, flagged, blocked, last in rows:
        out[aid].update(interactions=count, users=users, flagged=int(flagged or 0), blocked=int(blocked or 0),
                        last=iso(last))
    for aid, count in alerts.items():
        out[aid]["open_alerts"] = count
    impacts = (await session.execute(select(
        RequestLog.app_id, func.count(RequestImpact.request_id),
        func.sum(case((RequestImpact.method != "not_estimable", 1), else_=0)),
        func.sum(RequestImpact.gwp_kg_min), func.sum(RequestImpact.gwp_kg_max),
        func.sum(RequestImpact.energy_kwh_min), func.sum(RequestImpact.energy_kwh_max),
    ).join(RequestImpact, RequestImpact.request_id == RequestLog.id)
        .where(RequestLog.app_id.in_(app_ids), RequestLog.ts >= since).group_by(RequestLog.app_id))).all()
    for aid, assessed, with_figures, co2_min, co2_max, kwh_min, kwh_max in impacts:
        out[aid]["impact"] = {"requests": assessed, "with_figures": int(with_figures or 0),
                              "co2e_kg": {"min": co2_min or 0.0, "max": co2_max or 0.0},
                              "energy_kwh": {"min": kwh_min or 0.0, "max": kwh_max or 0.0}}
    for stats in out.values():
        stats["flag_rate"] = round(stats["flagged"] / stats["interactions"] * 100, 1) if stats["interactions"] else 0
    return out


def _review_public(r: UseCaseReview) -> dict:
    return {"team": r.team, "status": r.status, "reviewer": r.reviewer, "decided_at": iso(r.decided_at),
            "note": r.note, "note_shared": note_shared(r)}


def _public(u: UseCase, reviews: list[UseCaseReview], apps: dict, usage: dict) -> dict:
    statuses = [r.status for r in reviews]
    return {
        "id": u.id, "ref": u.ref, "name": u.name, "purpose": u.purpose, "owner_name": u.owner_name,
        "owner_email": u.owner_email, "department": u.department, "stage": u.stage, "risk_class": u.risk_class,
        "ai_system": u.ai_system, "vendor": u.vendor, "app_id": u.app_id, "app": app_brief(apps.get(u.app_id)),
        "audience": u.audience, "data_categories": u.data_categories or [], "pii_details": u.pii_details,
        "automated_decisions": u.automated_decisions, "expected_users": u.expected_users,
        "human_oversight": u.human_oversight, "source": u.source,
        "created_at": iso(u.created_at), "created_by": u.created_by, "updated_at": iso(u.updated_at),
        "updated_by": u.updated_by, "reviews": [_review_public(r) for r in reviews], "decision": decision(statuses),
        "usage": usage.get(u.app_id) if u.app_id else None,
    }


async def _next_ref(session: AsyncSession) -> str:
    refs = (await session.execute(select(UseCase.ref))).scalars().all()
    highest = max((int(r.split("-")[1]) for r in refs if r.startswith("AI-") and r[3:].isdigit()), default=0)
    return f"AI-{highest + 1:04d}"


@router.get("/meta")
async def meta(_: Admin = Depends(any_role)):
    return {"teams": teams(), "stages": STAGES, "risk_classes": RISK_CLASSES, "audiences": AUDIENCES,
            "review_statuses": REVIEW_STATUSES, "data_categories": DATA_CATEGORIES, "decisions": DECISION_LABELS}


@router.get("")
async def list_use_cases(q: str | None = None, stage: str | None = None, decision_filter: str | None = None,
                         risk: str | None = None, _: Admin = Depends(any_role),
                         session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(UseCase).order_by(UseCase.updated_at.desc()))).scalars().all()
    apps = {a.id: a for a in (await session.execute(select(Application))).scalars()}
    reviews = await _ensure_reviews(session, [u.id for u in rows])
    usage = await _usage(session, list({u.app_id for u in rows if u.app_id}))
    items = [_public(u, reviews[u.id], apps, usage) for u in rows]

    summary = {"total": len(items), "new_requests": sum(1 for i in items if i["source"] == "request_form"
                                                        and i["decision"] == "awaiting_review"),
               "awaiting": sum(1 for i in items if i["decision"] in ("awaiting_review", "in_review")),
               "changes_requested": sum(1 for i in items if i["decision"] == "changes_requested"),
               "approved": sum(1 for i in items if i["decision"] == "approved"),
               "rejected": sum(1 for i in items if i["decision"] == "rejected"),
               "production": sum(1 for i in items if i["stage"] == "production"),
               "high_risk": sum(1 for i in items if i["risk_class"] in ("high", "prohibited"))}
    pending_by_team = {t: sum(1 for i in items if i["stage"] != "retired" and any(
        r["team"] == t and r["status"] == "pending" for r in i["reviews"])) for t in teams()}

    # Tools that are being used but have no approved use case: unregistered or unapproved AI use.
    approved_apps = {i["app_id"] for i in items if i["app_id"] and i["decision"] == "approved"}
    since = utcnow() - timedelta(days=30)
    traffic = (await session.execute(select(RequestLog.app_id, func.count(RequestLog.id),
                                            func.count(func.distinct(RequestLog.user_id))).where(
        RequestLog.ts >= since, RequestLog.app_id.is_not(None)).group_by(RequestLog.app_id))).all()
    registered = {i["app_id"]: i for i in items if i["app_id"]}
    unapproved = []
    for aid, count, users in traffic:
        if aid in approved_apps or aid not in apps:
            continue
        linked = registered.get(aid)
        unapproved.append({"app": app_brief(apps[aid]), "interactions": count, "users": users,
                           "use_case": {"id": linked["id"], "ref": linked["ref"], "decision": linked["decision"]}
                           if linked else None})
    unapproved.sort(key=lambda x: -x["interactions"])

    needle = (q or "").strip().lower()
    if needle:
        items = [i for i in items if needle in " ".join(
            [i["ref"], i["name"], i["owner_name"], i["department"], i["ai_system"], i["vendor"]]).lower()]
    if stage:
        items = [i for i in items if i["stage"] == stage]
    if decision_filter:
        items = [i for i in items if i["decision"] == decision_filter]
    if risk:
        items = [i for i in items if i["risk_class"] == risk]
    return {"items": items, "summary": summary, "pending_by_team": pending_by_team, "unapproved_tools": unapproved,
            "teams": teams()}


async def _load(session: AsyncSession, use_case_id: str) -> UseCase:
    u = (await session.execute(select(UseCase).where(UseCase.id == use_case_id))).scalar_one_or_none()
    if u is None:
        raise HTTPException(404, "Use case not found")
    return u


async def _detail(session: AsyncSession, u: UseCase) -> dict:
    apps = {a.id: a for a in (await session.execute(select(Application))).scalars()}
    reviews = (await _ensure_reviews(session, [u.id]))[u.id]
    usage = await _usage(session, [u.app_id] if u.app_id else [])
    comments = (await session.execute(select(UseCaseComment).where(UseCaseComment.use_case_id == u.id)
                                      .order_by(UseCaseComment.ts, UseCaseComment.id))).scalars().all()
    return {**_public(u, reviews, apps, usage),
            "comments": [{"id": c.id, "ts": iso(c.ts), "author": c.author, "team": c.team, "kind": c.kind,
                          "text": c.text, "shared": comment_shared(c)} for c in comments]}


@router.get("/export")
async def export_inventory(actor: Admin = Depends(any_role), session: AsyncSession = Depends(get_session)):
    """The register as CSV, one row per use case with each team's decision."""
    rows = (await session.execute(select(UseCase).order_by(UseCase.ref))).scalars().all()
    apps = {a.id: a for a in (await session.execute(select(Application))).scalars()}
    reviews = await _ensure_reviews(session, [u.id for u in rows])
    usage = await _usage(session, list({u.app_id for u in rows if u.app_id}))
    buffer = io.StringIO()
    team_list = teams()
    fields = (["reference", "name", "purpose", "owner", "owner_email", "department", "stage", "risk_class",
               "ai_system", "vendor", "linked_tool", "audience", "data_categories", "personal_data_details",
               "decisions_about_people", "expected_users", "human_oversight", "source", "decision"]
              + [f"{t.lower()}_review" for t in team_list]
              + ["interactions_30d", "users_30d", "created_at", "updated_at"])
    writer = csv.DictWriter(buffer, fieldnames=fields)
    writer.writeheader()
    for u in rows:
        item = _public(u, reviews[u.id], apps, usage)
        by_team = {r["team"]: r["status"] for r in item["reviews"]}
        writer.writerow({
            "reference": u.ref, "name": u.name, "purpose": u.purpose, "owner": u.owner_name,
            "owner_email": u.owner_email, "department": u.department, "stage": STAGES.get(u.stage, u.stage),
            "risk_class": RISK_CLASSES.get(u.risk_class, u.risk_class), "ai_system": u.ai_system, "vendor": u.vendor,
            "linked_tool": item["app"]["name"] if item["app"] else "", "audience": AUDIENCES.get(u.audience, u.audience),
            "data_categories": "; ".join(DATA_CATEGORIES.get(c, c) for c in u.data_categories or []),
            "personal_data_details": u.pii_details, "decisions_about_people": "yes" if u.automated_decisions else "no",
            "expected_users": u.expected_users, "human_oversight": u.human_oversight,
            "source": "Request form" if u.source == "request_form" else "Dashboard",
            "decision": DECISION_LABELS[item["decision"]],
            **{f"{t.lower()}_review": REVIEW_STATUSES.get(by_team.get(t, "pending"), "") for t in team_list},
            "interactions_30d": item["usage"]["interactions"] if item["usage"] else "",
            "users_30d": item["usage"]["users"] if item["usage"] else "",
            "created_at": iso(u.created_at), "updated_at": iso(u.updated_at)})
    await audit(session, actor.email, "inventory.export", "", {"use_cases": len(rows)})
    await session.commit()
    stamp = utcnow().strftime("%Y%m%d-%H%M")
    return StreamingResponse(iter([buffer.getvalue()]), media_type="text/csv", headers={
        "content-disposition": f'attachment; filename="ai-inventory-{stamp}.csv"'})


async def register(session: AsyncSession, values: dict, actor: str, source: str = "dashboard",
                   note: str = "") -> UseCase:
    """Create a use case with a pending review for every team. Caller commits."""
    now = utcnow()
    u = UseCase(ref=await _next_ref(session), created_at=now, updated_at=now, created_by=actor, updated_by=actor,
                source=source, **values)
    session.add(u)
    await session.flush()
    for team in teams():
        session.add(UseCaseReview(use_case_id=u.id, team=team, status="pending"))
    how = "Submitted through the request form" if source == "request_form" else "Registered the use case"
    session.add(UseCaseComment(use_case_id=u.id, ts=now, author=actor, kind="change",
                               text=f"{how} and requested review from {', '.join(teams())}."))
    if note:
        session.add(UseCaseComment(use_case_id=u.id, ts=now, author=actor, kind="comment", text=note))
    await audit(session, actor, "inventory.created", u.ref, {"name": u.name, "source": source})
    return u


@router.post("")
async def create_use_case(body: UseCaseBody, actor: Admin = Depends(analyst_or_admin),
                          session: AsyncSession = Depends(get_session)):
    values = body.model_dump()
    _validate(values)
    await _check_app(session, body.app_id)
    u = await register(session, values, actor.email)
    await session.commit()
    return await _detail(session, u)


@router.get("/{use_case_id}")
async def get_use_case(use_case_id: str, _: Admin = Depends(any_role), session: AsyncSession = Depends(get_session)):
    return await _detail(session, await _load(session, use_case_id))


@router.patch("/{use_case_id}")
async def update_use_case(use_case_id: str, body: UseCasePatch, actor: Admin = Depends(analyst_or_admin),
                          session: AsyncSession = Depends(get_session)):
    u = await _load(session, use_case_id)
    values = body.model_dump(exclude_unset=True)
    _validate(values)
    if "app_id" in values:
        values["app_id"] = values["app_id"] or None
        await _check_app(session, values["app_id"])
    changed = []
    for key, value in values.items():
        if key in EDITABLE and getattr(u, key) != value:
            if key == "stage":
                changed.append(f"stage from {STAGES[u.stage]} to {STAGES[value]}")
            elif key == "risk_class":
                changed.append(f"risk class from {RISK_CLASSES[u.risk_class]} to {RISK_CLASSES[value]}")
            else:
                changed.append(FIELD_LABELS[key])
            setattr(u, key, value)
    if changed:
        u.updated_at, u.updated_by = utcnow(), actor.email
        session.add(UseCaseComment(use_case_id=u.id, author=actor.email, kind="change",
                                   text="Changed " + ", ".join(changed) + "."))
        await audit(session, actor.email, "inventory.updated", u.ref, {"changed": changed})
        await session.commit()
    return await _detail(session, u)


async def record_decision(session: AsyncSession, u: UseCase, team: str, status: str, note: str,
                          share: bool | None, actor: str, via: str = "") -> None:
    """Record one team's decision. Used by the console and the review portal. Caller commits."""
    if team not in teams():
        raise HTTPException(404, "Unknown review team")
    if status not in REVIEW_STATUSES:
        raise HTTPException(400, "Unknown review status")
    note = note.strip()
    if status in ("changes_requested", "rejected") and not note:
        raise HTTPException(400, "Explain what needs to change or why the use case is rejected")
    if share is None:
        share = status in ("changes_requested", "rejected")
    await _ensure_reviews(session, [u.id])
    review = (await session.execute(select(UseCaseReview).where(
        UseCaseReview.use_case_id == u.id, UseCaseReview.team == team))).scalar_one()
    now = utcnow()
    review.status, review.note, review.note_shared = status, note, bool(share and note)
    review.reviewer = None if status == "pending" else actor
    review.decided_at = None if status == "pending" else now
    text = f"{team}: {REVIEW_STATUSES[status]}."
    if note:
        text += " " + note
    session.add(UseCaseComment(use_case_id=u.id, ts=now, author=actor, team=team, kind="decision", text=text,
                               shared=bool(share and note)))
    u.updated_at, u.updated_by = now, actor
    await audit(session, actor + via, "inventory.review", u.ref, {"team": team, "status": status})


async def add_comment(session: AsyncSession, u: UseCase, text: str, author: str, team: str | None = None,
                      share: bool = False, kind: str = "comment") -> None:
    """Add a comment. Used by the console, the review portal and the requester. Caller commits."""
    if team and team not in teams():
        raise HTTPException(400, "Unknown review team")
    session.add(UseCaseComment(use_case_id=u.id, author=author, team=team or None, kind=kind, text=text.strip(),
                               shared=True if kind == "requester" else share))
    u.updated_at, u.updated_by = utcnow(), author


def notify_requester(u: UseCase, headline: str) -> None:
    """Email the requester that something changed, with their private link. Needs SMTP."""
    if not u.owner_email or not notifications.email_enabled():
        return
    body = (f"{headline}\n\nRequest: {u.ref} {u.name}\n\n"
            f"See each team's status and any notes, and reply, at your private link:\n"
            f"{links.requester_link(u.id, u.ref)}\n\nKeep this link to yourself. Anyone with it can see the request.\n")
    asyncio.create_task(notifications.email([u.owner_email], f"Update on your AI request {u.ref}", body))


@router.post("/{use_case_id}/reviews/{team}")
async def review_use_case(use_case_id: str, team: str, body: ReviewBody, actor: Admin = Depends(analyst_or_admin),
                          session: AsyncSession = Depends(get_session)):
    u = await _load(session, use_case_id)
    await record_decision(session, u, team, body.status, body.note, body.share_note, actor.email)
    await session.commit()
    if body.status != "pending":
        notify_requester(u, f"{team}: {REVIEW_STATUSES[body.status]}.")
    return await _detail(session, u)


@router.post("/{use_case_id}/comments")
async def comment_use_case(use_case_id: str, body: CommentBody, actor: Admin = Depends(analyst_or_admin),
                           session: AsyncSession = Depends(get_session)):
    u = await _load(session, use_case_id)
    await add_comment(session, u, body.text, actor.email, body.team, body.share)
    await session.commit()
    if body.share:
        notify_requester(u, "The AI governance team added a comment to your request.")
    return await _detail(session, u)


@router.get("/{use_case_id}/requester-link")
async def requester_link(use_case_id: str, actor: Admin = Depends(analyst_or_admin),
                         session: AsyncSession = Depends(get_session)):
    """The requester's private link, to send to them when email is not configured."""
    u = await _load(session, use_case_id)
    await audit(session, actor.email, "inventory.requester_link", u.ref, {})
    await session.commit()
    return {"link": links.requester_link(u.id, u.ref), "email": u.owner_email}
