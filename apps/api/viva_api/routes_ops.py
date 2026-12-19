from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.config import get_settings
from viva_core.db import (
    AgentLease,
    Evaluation,
    InterviewSession,
    Invite,
    Role,
    SessionEvent,
    SessionStatus,
    TurnMetric,
    User,
    WorkerHeartbeat,
    get_db,
)
from viva_core.jobs import now

from .security import current_user

router = APIRouter(prefix="/api/ops", tags=["ops"])

TARGETS = {"voice_to_voice_p50_ms": 1200, "voice_to_voice_p95_ms": 2000}


def _pct(col: Any, p: float) -> Any:
    return func.percentile_cont(p).within_group(col)


@router.get("/summary")
async def summary(window: str = "24h", user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    since = now() - (timedelta(days=7) if window == "7d" else timedelta(hours=24))
    org_sessions = (
        select(InterviewSession.id).join(Invite, Invite.id == InterviewSession.invite_id).join(Role, Role.id == Invite.role_id)
        .where(Role.org_id == user.org_id)
    )
    m = TurnMetric
    q = select(
        func.count(m.id),
        _pct(m.voice_to_voice_ms, 0.5), _pct(m.voice_to_voice_ms, 0.95),
        _pct(m.stt_latency_ms, 0.5), _pct(m.stt_latency_ms, 0.95),
        _pct(m.llm_ttft_ms, 0.5), _pct(m.llm_ttft_ms, 0.95),
        _pct(m.tts_ttfb_ms, 0.5), _pct(m.tts_ttfb_ms, 0.95),
        _pct(m.eou_delay_ms, 0.5), _pct(m.eou_delay_ms, 0.95),
        func.count(m.id).filter(m.interrupted.is_(True)),
    ).where(m.created_at >= since, m.session_id.in_(org_sessions))
    row = (await db.execute(q)).one()

    def r(v: Any) -> float | None:
        return round(float(v), 1) if v is not None else None

    ev_counts = dict((await db.execute(
        select(SessionEvent.type, func.count(SessionEvent.id)).where(SessionEvent.created_at >= since, SessionEvent.session_id.in_(org_sessions)).group_by(SessionEvent.type)
    )).all())
    n_sessions = (await db.execute(select(func.count(InterviewSession.id)).where(InterviewSession.started_at >= since, InterviewSession.id.in_(org_sessions)))).scalar_one()
    evals = dict((await db.execute(select(Evaluation.status, func.count(Evaluation.id)).where(Evaluation.created_at >= since, Evaluation.session_id.in_(org_sessions)).group_by(Evaluation.status))).all())
    quotes = (await db.execute(select(func.sum(Evaluation.quotes_proposed), func.sum(Evaluation.quotes_rejected)).where(Evaluation.created_at >= since, Evaluation.session_id.in_(org_sessions)))).one()
    done, failed = evals.get("done", 0), evals.get("failed", 0)
    active = (await db.execute(select(func.count(InterviewSession.id)).where(InterviewSession.status.in_([SessionStatus.live, SessionStatus.paused_disconnected])))).scalar_one()
    waiting = (await db.execute(select(func.count(InterviewSession.id)).where(InterviewSession.status == SessionStatus.waiting))).scalar_one()
    workers = (await db.execute(select(WorkerHeartbeat).where(WorkerHeartbeat.heartbeat_at >= now() - timedelta(minutes=10)))).scalars().all()
    leases = (await db.execute(select(AgentLease).where(AgentLease.lease_expires_at >= now()))).scalars().all()
    t = now()
    return {
        "window": window,
        "targets": TARGETS,
        "live": {
            "active_interviews": active, "capacity": get_settings().admission_capacity, "waiting": waiting,
            "workers": [{"id": w.worker_id, "kind": w.kind, "heartbeat_age_s": round((t - w.heartbeat_at).total_seconds(), 1),
                         "active_jobs": w.active_jobs, "cpu_pct": w.cpu_pct, "info": w.info} for w in workers],
            "leases": [{"session_id": str(lz.session_id), "worker_id": lz.worker_id, "heartbeat_age_s": round((t - lz.heartbeat_at).total_seconds(), 1)} for lz in leases],
        },
        "quality": {
            "turns": row[0],
            "voice_to_voice_ms": {"p50": r(row[1]), "p95": r(row[2])},
            "stt_latency_ms": {"p50": r(row[3]), "p95": r(row[4])},
            "llm_ttft_ms": {"p50": r(row[5]), "p95": r(row[6])},
            "tts_ttfb_ms": {"p50": r(row[7]), "p95": r(row[8])},
            "eou_delay_ms": {"p50": r(row[9]), "p95": r(row[10])},
            "interruptions": int(row[11] or 0),
            "sessions": n_sessions,
            "interruptions_per_interview": round(int(row[11] or 0) / n_sessions, 2) if n_sessions else None,
            "reconnects": ev_counts.get("reconnect", 0),
            "disconnects": ev_counts.get("disconnect", 0),
            "agent_recoveries": ev_counts.get("agent_resumed", 0),
            "gnani_429": ev_counts.get("gnani_429", 0),
            "stt_rotations": ev_counts.get("stt_rotate", 0),
            "injection_attempts": ev_counts.get("injection_attempt", 0),
            "evaluations": {"done": done, "failed": failed, "success_rate": round(done / (done + failed), 3) if (done + failed) else None},
            "quotes": {"proposed": int(quotes[0] or 0), "rejected": int(quotes[1] or 0),
                       "hallucination_rate": round(int(quotes[1] or 0) / int(quotes[0]), 3) if quotes[0] else None},
        },
    }


@router.get("/sessions")
async def sessions(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    m = TurnMetric
    rows = (await db.execute(
        select(InterviewSession.id, InterviewSession.status, InterviewSession.started_at, Role.title,
               func.count(m.id), _pct(m.voice_to_voice_ms, 0.5), _pct(m.voice_to_voice_ms, 0.95),
               func.count(m.id).filter(m.interrupted.is_(True)))
        .join(Invite, Invite.id == InterviewSession.invite_id).join(Role, Role.id == Invite.role_id)
        .outerjoin(m, m.session_id == InterviewSession.id)
        .where(Role.org_id == user.org_id, InterviewSession.started_at.is_not(None))
        .group_by(InterviewSession.id, Role.title).order_by(InterviewSession.started_at.desc()).limit(50)
    )).all()
    return [{"session_id": str(r[0]), "status": r[1].value, "started_at": r[2].isoformat() if r[2] else None, "role": r[3],
             "turns": r[4], "v2v_p50": round(r[5], 1) if r[5] else None, "v2v_p95": round(r[6], 1) if r[6] else None,
             "interruptions": int(r[7] or 0)} for r in rows]
