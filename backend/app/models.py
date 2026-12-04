"""Database schema."""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, UTCDateTime, utcnow


def new_id() -> str:
    return uuid.uuid4().hex[:20]


class User(Base):
    """A monitored end user of AI tools (not a dashboard account)."""

    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    external_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(255))
    team: Mapped[str | None] = mapped_column(String(120), index=True)
    title: Mapped[str | None] = mapped_column(String(160))
    github_login: Mapped[str | None] = mapped_column(String(120), index=True)
    source: Mapped[str] = mapped_column(String(20), default="app")
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Policy(Base):
    __tablename__ = "policies"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    mode: Mapped[str] = mapped_column(String(10), default="monitor")  # monitor | enforce
    rules: Mapped[dict] = mapped_column(JSON, default=dict)  # category -> allow|log|mask|block
    custom_terms: Mapped[list] = mapped_column(JSON, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(255))


class Application(Base):
    """An AI tool. kind=gateway is governed inline, kind=connector is observed from vendor logs."""

    __tablename__ = "applications"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(12), default="gateway")
    vendor: Mapped[str] = mapped_column(String(80), default="Internal")
    description: Mapped[str] = mapped_column(Text, default="")
    owner: Mapped[str] = mapped_column(String(160), default="")
    policy_id: Mapped[str | None] = mapped_column(ForeignKey("policies.id"))
    trust_end_user: Mapped[bool] = mapped_column(Boolean, default=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ApiKey(Base):
    __tablename__ = "api_keys"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    app_id: Mapped[str] = mapped_column(ForeignKey("applications.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(160), default="")
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str | None] = mapped_column(String(255))
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class RequestLog(Base):
    """One AI interaction: a governed gateway request or an observed vendor interaction."""

    __tablename__ = "requests"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, index=True, default=utcnow)
    source: Mapped[str] = mapped_column(String(20), default="gateway", index=True)
    external_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    app_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id"), index=True)
    protocol: Mapped[str] = mapped_column(String(24), default="")
    provider: Mapped[str] = mapped_column(String(24), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    host_app: Mapped[str | None] = mapped_column(String(60))
    stream: Mapped[bool] = mapped_column(Boolean, default=False)
    mode: Mapped[str] = mapped_column(String(10), default="monitor")
    action: Mapped[str] = mapped_column(String(12), default="allowed", index=True)
    would_action: Mapped[str | None] = mapped_column(String(12))
    severity: Mapped[int] = mapped_column(Integer, default=0, index=True)
    finding_count: Mapped[int] = mapped_column(Integer, default=0)
    new_finding_count: Mapped[int] = mapped_column(Integer, default=0)
    categories: Mapped[str] = mapped_column(String(255), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    usage_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[float] = mapped_column(Float, default=0.0)
    overhead_ms: Mapped[float] = mapped_column(Float, default=0.0)
    upstream_ms: Mapped[float] = mapped_column(Float, default=0.0)
    upstream_status: Mapped[int | None] = mapped_column(Integer)
    prompt_chars: Mapped[int] = mapped_column(Integer, default=0)
    prompt_text: Mapped[str | None] = mapped_column(Text)
    response_text: Mapped[str | None] = mapped_column(Text)
    prompt_sha256: Mapped[str] = mapped_column(String(64), default="")
    response_sha256: Mapped[str] = mapped_column(String(64), default="")
    policy_id: Mapped[str | None] = mapped_column(String(20))
    policy_version: Mapped[int | None] = mapped_column(Integer)
    token_jti: Mapped[str | None] = mapped_column(String(40))
    trace_id: Mapped[str | None] = mapped_column(String(32), index=True)
    span_id: Mapped[str | None] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (Index("ix_requests_user_ts", "user_id", "ts"), Index("ix_requests_app_ts", "app_id", "ts"))


class Finding(Base):
    __tablename__ = "findings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("requests.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    user_id: Mapped[str | None] = mapped_column(String(20), index=True)
    app_id: Mapped[str | None] = mapped_column(String(20), index=True)
    direction: Mapped[str] = mapped_column(String(10), default="prompt")
    detector: Mapped[str] = mapped_column(String(24))
    category: Mapped[str] = mapped_column(String(32), index=True)
    entity_type: Mapped[str] = mapped_column(String(48))
    severity: Mapped[int] = mapped_column(Integer, default=1)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    action: Mapped[str] = mapped_column(String(8), default="log")
    preview: Mapped[str] = mapped_column(String(80), default="")
    fingerprint: Mapped[str] = mapped_column(String(32), default="")
    is_new: Mapped[bool] = mapped_column(Boolean, default=True, index=True)


class SeenFingerprint(Base):
    """Keyed hashes of sensitive values already seen per user. Used to separate new exposure from repeats."""

    __tablename__ = "seen_fingerprints"
    user_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(32), primary_key=True)
    first_seen: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    count: Mapped[int] = mapped_column(Integer, default=1)


class AlertRule(Base):
    __tablename__ = "alert_rules"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16))  # finding | volume
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    position: Mapped[int] = mapped_column(Integer, default=0)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    rule_id: Mapped[str] = mapped_column(String(40), index=True)
    severity: Mapped[int] = mapped_column(Integer, default=2, index=True)
    title: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(20), default="gateway")
    user_id: Mapped[str | None] = mapped_column(String(20), index=True)
    app_id: Mapped[str | None] = mapped_column(String(20), index=True)
    request_id: Mapped[str | None] = mapped_column(String(20))
    last_request_id: Mapped[str | None] = mapped_column(String(20))
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    entity_types: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    assignee: Mapped[str | None] = mapped_column(String(255))
    dedupe_key: Mapped[str] = mapped_column(String(40), index=True)


class AlertEvent(Base):
    __tablename__ = "alert_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_id: Mapped[str] = mapped_column(ForeignKey("alerts.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(255), default="system")
    action: Mapped[str] = mapped_column(String(40))
    note: Mapped[str] = mapped_column(Text, default="")


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    channel: Mapped[str] = mapped_column(String(20))
    alert_id: Mapped[str | None] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(10))
    detail: Mapped[str] = mapped_column(Text, default="")


class LedgerEntry(Base):
    """Append-only hash chain over request records and administrative actions."""

    __tablename__ = "ledger"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    record_type: Mapped[str] = mapped_column(String(16))
    record_id: Mapped[str] = mapped_column(String(40), index=True)
    payload_hash: Mapped[str] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))
    signature: Mapped[str] = mapped_column(String(200), default="")
    key_id: Mapped[str] = mapped_column(String(32), default="")


class LedgerHead(Base):
    __tablename__ = "ledger_head"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    entry_hash: Mapped[str] = mapped_column(String(64))


class AuditLog(Base):
    """Administrative actions taken in the dashboard."""

    __tablename__ = "audit_log"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(60))
    target: Mapped[str] = mapped_column(String(255), default="")
    details: Mapped[dict] = mapped_column(JSON, default=dict)


class Admin(Base):
    """Dashboard account."""

    __tablename__ = "admins"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160), default="")
    role: Mapped[str] = mapped_column(String(12), default="analyst")  # admin | analyst | auditor
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class Connector(Base):
    __tablename__ = "connectors"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    app_id: Mapped[str | None] = mapped_column(String(20))
    mode: Mapped[str] = mapped_column(String(10), default="disabled")  # disabled | demo | live
    cursor: Mapped[dict] = mapped_column(JSON, default=dict)
    last_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_status: Mapped[str] = mapped_column(String(12), default="never")
    last_error: Mapped[str] = mapped_column(Text, default="")
    items_synced: Mapped[int] = mapped_column(Integer, default=0)


class CopilotSeat(Base):
    __tablename__ = "copilot_seats"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    connector_id: Mapped[str] = mapped_column(String(40), index=True)
    login: Mapped[str] = mapped_column(String(120))
    user_id: Mapped[str | None] = mapped_column(String(20))
    plan: Mapped[str] = mapped_column(String(40), default="")
    assigned_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_activity_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_activity_editor: Mapped[str] = mapped_column(String(160), default="")

    __table_args__ = (UniqueConstraint("connector_id", "login"),)


class CopilotUsageDaily(Base):
    __tablename__ = "copilot_usage_daily"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    connector_id: Mapped[str] = mapped_column(String(40), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    login: Mapped[str] = mapped_column(String(120))
    user_id: Mapped[str | None] = mapped_column(String(20))
    interactions: Mapped[int] = mapped_column(Integer, default=0)
    code_generations: Mapped[int] = mapped_column(Integer, default=0)
    code_acceptances: Mapped[int] = mapped_column(Integer, default=0)
    loc_suggested: Mapped[int] = mapped_column(Integer, default=0)
    loc_accepted: Mapped[int] = mapped_column(Integer, default=0)
    used_chat: Mapped[bool] = mapped_column(Boolean, default=False)
    used_agent: Mapped[bool] = mapped_column(Boolean, default=False)
    top_ide: Mapped[str] = mapped_column(String(60), default="")
    top_language: Mapped[str] = mapped_column(String(60), default="")
    top_model: Mapped[str] = mapped_column(String(80), default="")

    __table_args__ = (UniqueConstraint("connector_id", "day", "login"),)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)


class UseCase(Base):
    """An AI use case in the company inventory."""

    __tablename__ = "use_cases"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    ref: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(Text, default="")
    owner_name: Mapped[str] = mapped_column(String(160), default="")
    owner_email: Mapped[str] = mapped_column(String(255), default="")
    department: Mapped[str] = mapped_column(String(120), default="")
    stage: Mapped[str] = mapped_column(String(16), default="proposed")       # proposed | pilot | production | retired
    risk_class: Mapped[str] = mapped_column(String(16), default="unassessed")  # unassessed | minimal | limited | high | prohibited
    ai_system: Mapped[str] = mapped_column(String(200), default="")
    vendor: Mapped[str] = mapped_column(String(120), default="")
    app_id: Mapped[str | None] = mapped_column(String(20), index=True)
    audience: Mapped[str] = mapped_column(String(16), default="internal")    # internal | customers | public
    data_categories: Mapped[list] = mapped_column(JSON, default=list)
    pii_details: Mapped[str] = mapped_column(Text, default="")
    automated_decisions: Mapped[bool] = mapped_column(Boolean, default=False)
    expected_users: Mapped[str] = mapped_column(String(40), default="")
    human_oversight: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16), default="dashboard")  # dashboard | request_form
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_by: Mapped[str] = mapped_column(String(255), default="")


class UseCaseReview(Base):
    """One review team's decision on a use case."""

    __tablename__ = "use_case_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    use_case_id: Mapped[str] = mapped_column(ForeignKey("use_cases.id", ondelete="CASCADE"), index=True)
    team: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer: Mapped[str | None] = mapped_column(String(255))
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    note: Mapped[str] = mapped_column(Text, default="")
    # Whether the requester sees the note. None (rows from before this column) means: shared
    # only when the requester has to act on it (changes requested, rejected).
    note_shared: Mapped[bool | None] = mapped_column(Boolean)

    __table_args__ = (UniqueConstraint("use_case_id", "team"),)


class UseCaseComment(Base):
    """Discussion and history of a use case: comments, review decisions and field changes."""

    __tablename__ = "use_case_comments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    use_case_id: Mapped[str] = mapped_column(ForeignKey("use_cases.id", ondelete="CASCADE"), index=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    author: Mapped[str] = mapped_column(String(255))
    team: Mapped[str | None] = mapped_column(String(60))
    kind: Mapped[str] = mapped_column(String(16), default="comment")  # comment | decision | change | requester
    text: Mapped[str] = mapped_column(Text, default="")
    # Comments are internal unless shared with the requester. Requester replies are always shared.
    shared: Mapped[bool | None] = mapped_column(Boolean)


class Reviewer(Base):
    """A member of a review team who reviews use cases through a personal link, without a console account."""

    __tablename__ = "reviewers"
    id: Mapped[str] = mapped_column(String(20), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(255), index=True)
    team: Mapped[str] = mapped_column(String(60))
    link_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(255), default="")
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)



class RequestImpact(Base):
    """Energy and location-based CO2e of one request, with the method behind the numbers.

    Kept apart from `requests` so it can be recomputed when EcoLogits or the factors change. Ranges are
    stored as min and max; a measured or company-provided figure has min equal to max.
    """

    __tablename__ = "request_impacts"
    request_id: Mapped[str] = mapped_column(ForeignKey("requests.id", ondelete="CASCADE"), primary_key=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    method: Mapped[str] = mapped_column(String(20), index=True)   # measured|estimated|company_provided|not_estimable
    method_detail: Mapped[str] = mapped_column(String(255), default="")
    reason: Mapped[str] = mapped_column(String(255), default="")
    deployment: Mapped[str] = mapped_column(String(160), default="")
    provider: Mapped[str] = mapped_column(String(40), default="")
    zone: Mapped[str | None] = mapped_column(String(8))
    zone_basis: Mapped[str] = mapped_column(String(24), default="")
    zone_note: Mapped[str] = mapped_column(String(255), default="")
    grid_basis: Mapped[str | None] = mapped_column(String(20))
    grid_gco2e_per_kwh: Mapped[float | None] = mapped_column(Float)
    grid_source: Mapped[str | None] = mapped_column(String(255))
    grid_year: Mapped[int | None] = mapped_column(Integer)
    grid_note: Mapped[str | None] = mapped_column(String(255))
    grid_time: Mapped[str | None] = mapped_column(String(40))
    energy_kwh_min: Mapped[float | None] = mapped_column(Float)
    energy_kwh_max: Mapped[float | None] = mapped_column(Float)
    gwp_usage_kg_min: Mapped[float | None] = mapped_column(Float)
    gwp_usage_kg_max: Mapped[float | None] = mapped_column(Float)
    gwp_embodied_kg_min: Mapped[float | None] = mapped_column(Float)
    gwp_embodied_kg_max: Mapped[float | None] = mapped_column(Float)
    gwp_kg_min: Mapped[float | None] = mapped_column(Float)
    gwp_kg_max: Mapped[float | None] = mapped_column(Float)
    water_l_min: Mapped[float | None] = mapped_column(Float)
    water_l_max: Mapped[float | None] = mapped_column(Float)
    adpe_kg_min: Mapped[float | None] = mapped_column(Float)
    adpe_kg_max: Mapped[float | None] = mapped_column(Float)
    pe_mj_min: Mapped[float | None] = mapped_column(Float)
    pe_mj_max: Mapped[float | None] = mapped_column(Float)
    # The installation's own energy by component before PUE (kWh), how each part was obtained, and the PUE.
    energy_gpu_kwh: Mapped[float | None] = mapped_column(Float)
    energy_cpu_kwh: Mapped[float | None] = mapped_column(Float)
    energy_ram_kwh: Mapped[float | None] = mapped_column(Float)
    gpu_energy_method: Mapped[str | None] = mapped_column(String(20))
    cpu_energy_method: Mapped[str | None] = mapped_column(String(20))
    ram_energy_method: Mapped[str | None] = mapped_column(String(20))
    pue: Mapped[float | None] = mapped_column(Float)
    embodied_method: Mapped[str | None] = mapped_column(String(255))
    # Market-based CO2e, only with a company-provided market-based factor.
    market_gco2e_per_kwh: Mapped[float | None] = mapped_column(Float)
    market_source: Mapped[str | None] = mapped_column(String(255))
    market_year: Mapped[int | None] = mapped_column(Integer)
    gwp_market_kg_min: Mapped[float | None] = mapped_column(Float)
    gwp_market_kg_max: Mapped[float | None] = mapped_column(Float)
    ecologits_version: Mapped[str | None] = mapped_column(String(20))
    model_key: Mapped[str | None] = mapped_column(String(160))
    size_source: Mapped[str | None] = mapped_column(String(255))
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    tokens_estimated: Mapped[bool] = mapped_column(Boolean, default=False)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PlatformFootprint(Base):
    """Energy and CO2e of the machine that runs Conformance itself (gateway, database, observability), per
    period, read by CodeCarbon (and NVML if the host has a GPU). Kept apart from request figures and never
    added to them."""

    __tablename__ = "platform_footprint"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    period_start: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
    period_end: Mapped[datetime] = mapped_column(UTCDateTime)
    cpu_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    ram_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    gpu_kwh: Mapped[float] = mapped_column(Float, default=0.0)
    pue: Mapped[float] = mapped_column(Float, default=1.0)
    energy_kwh: Mapped[float] = mapped_column(Float, default=0.0)     # (cpu + ram + gpu) x pue
    cpu_method: Mapped[str] = mapped_column(String(20), default="estimated")
    cpu_detail: Mapped[str] = mapped_column(String(255), default="")
    ram_detail: Mapped[str] = mapped_column(String(255), default="")
    zone: Mapped[str | None] = mapped_column(String(8))
    grid_gco2e_per_kwh: Mapped[float | None] = mapped_column(Float)
    grid_source: Mapped[str | None] = mapped_column(String(255))
    grid_year: Mapped[int | None] = mapped_column(Integer)
    co2e_kg: Mapped[float | None] = mapped_column(Float)
    market_gco2e_per_kwh: Mapped[float | None] = mapped_column(Float)
    market_source: Mapped[str | None] = mapped_column(String(255))
    co2e_market_kg: Mapped[float | None] = mapped_column(Float)
    computed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
