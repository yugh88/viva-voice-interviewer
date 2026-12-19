"""Postgres schema (SQLAlchemy 2, async). Alembic migrations live in /migrations."""

from __future__ import annotations

import enum
import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from uuid6 import uuid7

from .config import get_settings


def new_id() -> uuid.UUID:
    return uuid.UUID(str(uuid7()))


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


def pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=new_id)


class SessionStatus(enum.StrEnum):
    created = "created"
    consented = "consented"
    checking = "checking"
    waiting = "waiting"  # admission-control waiting room
    live = "live"
    paused_disconnected = "paused_disconnected"
    completed = "completed"
    abandoned = "abandoned"
    failed = "failed"
    evaluating = "evaluating"
    evaluated = "evaluated"
    eval_failed = "eval_failed"


ENDED_STATUSES = {
    SessionStatus.completed,
    SessionStatus.abandoned,
    SessionStatus.failed,
    SessionStatus.evaluating,
    SessionStatus.evaluated,
    SessionStatus.eval_failed,
}


class Org(TimestampMixin, Base):
    __tablename__ = "orgs"
    id: Mapped[uuid.UUID] = pk()
    name: Mapped[str] = mapped_column(String(200))


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(300))


class AuthSession(TimestampMixin, Base):
    __tablename__ = "auth_sessions"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Role(TimestampMixin, Base):
    __tablename__ = "roles"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    level: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(20), default="en-IN")
    target_duration_min: Mapped[int] = mapped_column(Integer, default=15)


class Rubric(TimestampMixin, Base):
    __tablename__ = "rubrics"
    __table_args__ = (UniqueConstraint("role_id", "version"),)
    id: Mapped[uuid.UUID] = pk()
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="draft")  # draft | locked
    source: Mapped[str] = mapped_column(String(20), default="template")  # llm | template | manual
    competencies: Mapped[list[Competency]] = relationship(
        back_populates="rubric", order_by="Competency.order", cascade="all, delete-orphan"
    )


class Competency(TimestampMixin, Base):
    __tablename__ = "competencies"
    id: Mapped[uuid.UUID] = pk()
    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rubrics.id", ondelete="CASCADE"), index=True)
    order: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    weight: Mapped[float] = mapped_column(Float, default=1.0)
    must_have: Mapped[bool] = mapped_column(Boolean, default=False)
    # {"1": "...", "2": "...", "3": "...", "4": "..."}
    anchors: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    rubric: Mapped[Rubric] = relationship(back_populates="competencies")


class InterviewPlan(TimestampMixin, Base):
    __tablename__ = "interview_plans"
    __table_args__ = (UniqueConstraint("role_id", "version"),)
    id: Mapped[uuid.UUID] = pk()
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
    rubric_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rubrics.id", ondelete="CASCADE"))
    rubric_version: Mapped[int] = mapped_column(Integer)
    version: Mapped[int] = mapped_column(Integer)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    intro_s: Mapped[int] = mapped_column(Integer, default=60)
    outro_s: Mapped[int] = mapped_column(Integer, default=90)
    # Immutable JSON snapshot of the full plan + rubric written at lock time.
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    items: Mapped[list[PlanItem]] = relationship(
        back_populates="plan", order_by="PlanItem.order", cascade="all, delete-orphan"
    )


class PlanItem(TimestampMixin, Base):
    __tablename__ = "plan_items"
    id: Mapped[uuid.UUID] = pk()
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_plans.id", ondelete="CASCADE"), index=True)
    competency_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("competencies.id", ondelete="CASCADE"))
    order: Mapped[int] = mapped_column(Integer, default=0)
    core_question: Mapped[str] = mapped_column(Text)
    variants: Mapped[list[Any]] = mapped_column(JSONB, default=list)  # [{"text":..,"difficulty":..}]
    probe_guidance: Mapped[str] = mapped_column(Text, default="")
    time_budget_s: Mapped[int] = mapped_column(Integer, default=150)
    plan: Mapped[InterviewPlan] = relationship(back_populates="items")


class Candidate(TimestampMixin, Base):
    __tablename__ = "candidates"
    id: Mapped[uuid.UUID] = pk()
    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orgs.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)


class Invite(TimestampMixin, Base):
    __tablename__ = "invites"
    id: Mapped[uuid.UUID] = pk()
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_plans.id", ondelete="CASCADE"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("candidates.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    max_uses: Mapped[int] = mapped_column(Integer, default=1)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class InterviewSession(TimestampMixin, Base):
    __tablename__ = "interview_sessions"
    id: Mapped[uuid.UUID] = pk()
    invite_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("invites.id", ondelete="CASCADE"), unique=True)
    plan_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_plans.id", ondelete="CASCADE"))
    plan_hash: Mapped[str] = mapped_column(String(64))
    status: Mapped[SessionStatus] = mapped_column(
        Enum(SessionStatus, name="session_status"), default=SessionStatus.created, index=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_active_ms: Mapped[int] = mapped_column(BigInteger, default=0)
    end_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resume_secret_hash: Mapped[str] = mapped_column(String(64))
    disconnected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_partial: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(Integer, default=1)
    __mapper_args__ = {"version_id_col": version}


class Consent(TimestampMixin, Base):
    __tablename__ = "consents"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    consent_text_version: Mapped[str] = mapped_column(String(20))
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ip_hash: Mapped[str] = mapped_column(String(64))
    user_agent: Mapped[str] = mapped_column(String(500), default="")


class SessionState(TimestampMixin, Base):
    __tablename__ = "session_state"
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    phase: Mapped[str] = mapped_column(String(40), default="GREETING_DISCLOSURE")
    current_item_idx: Mapped[int] = mapped_column(Integer, default=0)
    probes_used: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    coverage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    item_elapsed_ms: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    pending_question_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_agent_utterance: Mapped[str | None] = mapped_column(Text, nullable=True)
    orchestrator: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)  # full serialized state
    snapshot_seq: Mapped[int] = mapped_column(Integer, default=0)


class Turn(TimestampMixin, Base):
    __tablename__ = "turns"
    __table_args__ = (UniqueConstraint("session_id", "seq"),)
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(20))  # agent | candidate
    text: Mapped[str] = mapped_column(Text)
    spoken_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    stt_segment_ids: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    plan_item_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("plan_items.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(20), default="answer")  # question|probe|ack|meta|answer
    elapsed_active_ms: Mapped[int] = mapped_column(BigInteger, default=0)


class AgentLease(TimestampMixin, Base):
    __tablename__ = "agent_leases"
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("interview_sessions.id", ondelete="CASCADE"), primary_key=True
    )
    worker_id: Mapped[str] = mapped_column(String(200))
    job_id: Mapped[str] = mapped_column(String(200), default="")
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    generation: Mapped[int] = mapped_column(Integer, default=1)


class TurnMetric(TimestampMixin, Base):
    __tablename__ = "turn_metrics"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    turn_seq: Mapped[int] = mapped_column(Integer)
    eou_delay_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    stt_latency_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    llm_ttft_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    tts_ttfb_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    voice_to_voice_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    interrupted: Mapped[bool] = mapped_column(Boolean, default=False)
    tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    errors: Mapped[list[Any]] = mapped_column(JSONB, default=list)


class SessionEvent(TimestampMixin, Base):
    __tablename__ = "session_events"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(60), index=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class Evaluation(TimestampMixin, Base):
    __tablename__ = "evaluations"
    __table_args__ = (UniqueConstraint("session_id", "prompt_version"),)
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running|done|failed
    model_ids: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    prompt_version: Mapped[str] = mapped_column(String(40))
    rubric_version: Mapped[int] = mapped_column(Integer)
    plan_hash: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    overall_recommendation: Mapped[str | None] = mapped_column(String(60), nullable=True)
    recommendation_detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    quotes_proposed: Mapped[int] = mapped_column(Integer, default=0)
    quotes_rejected: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class CompetencyScore(TimestampMixin, Base):
    __tablename__ = "competency_scores"
    id: Mapped[uuid.UUID] = pk()
    evaluation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    competency_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("competencies.id", ondelete="CASCADE"))
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    rationale: Mapped[str] = mapped_column(Text, default="")
    sample_scores: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    coverage: Mapped[str] = mapped_column(String(20), default="none")


class Evidence(TimestampMixin, Base):
    __tablename__ = "evidence"
    id: Mapped[uuid.UUID] = pk()
    competency_score_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("competency_scores.id", ondelete="CASCADE"), index=True)
    turn_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("turns.id", ondelete="CASCADE"))
    char_start: Mapped[int] = mapped_column(Integer)
    char_end: Mapped[int] = mapped_column(Integer)
    quote: Mapped[str] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    supports: Mapped[str] = mapped_column(String(20))
    match: Mapped[str] = mapped_column(String(20), default="exact")  # exact | fuzzy


class Flag(TimestampMixin, Base):
    __tablename__ = "flags"
    id: Mapped[uuid.UUID] = pk()
    evaluation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluations.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(60))
    severity: Mapped[str] = mapped_column(String(20))  # info | warn | high
    detail: Mapped[str] = mapped_column(Text)
    turn_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("turns.id", ondelete="SET NULL"), nullable=True)


class Decision(TimestampMixin, Base):
    __tablename__ = "decisions"
    id: Mapped[uuid.UUID] = pk()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    decision: Mapped[str] = mapped_column(String(20))  # advance | reject | hold
    note: Mapped[str] = mapped_column(Text)
    ai_recommendation_at_time: Mapped[str | None] = mapped_column(String(60), nullable=True)
    overridden: Mapped[bool] = mapped_column(Boolean, default=False)


class Job(TimestampMixin, Base):
    __tablename__ = "jobs"
    id: Mapped[uuid.UUID] = pk()
    type: Mapped[str] = mapped_column(String(60), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)  # queued|running|done|failed
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    locked_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dedupe_key: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)


class AuditLog(TimestampMixin, Base):
    __tablename__ = "audit_log"
    id: Mapped[uuid.UUID] = pk()
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(100))
    entity: Mapped[str] = mapped_column(String(200))
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)


class WorkerHeartbeat(TimestampMixin, Base):
    __tablename__ = "worker_heartbeats"
    worker_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # agent | eval
    heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    active_jobs: Mapped[int] = mapped_column(Integer, default=0)
    cpu_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    info: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


_ = ARRAY  # keep import for migrations that may use arrays


def normalize_db_url(url: str) -> str:
    """Neon/Render give postgres:// or postgresql:// URLs; asyncpg needs the driver prefix.
    asyncpg also does not accept libpq's sslmode/channel_binding query params."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]
    if "?" in url:
        base, query = url.split("?", 1)
        keep = []
        ssl = False
        for part in query.split("&"):
            k = part.split("=", 1)[0]
            if k in ("sslmode", "channel_binding"):
                ssl = ssl or k == "sslmode"
                continue
            keep.append(part)
        if ssl:
            keep.append("ssl=require")
        url = base + ("?" + "&".join(keep) if keep else "")
    return url


_engine = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    global _engine, _sessionmaker
    if _sessionmaker is None:
        _engine = create_async_engine(
            normalize_db_url(get_settings().database_url),
            pool_size=5,
            max_overflow=10,
            pool_pre_ping=True,
        )
        _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _sessionmaker


async def get_db() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as s:
        yield s
