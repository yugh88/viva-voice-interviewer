from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.config import get_settings
from viva_core.db import (
    AuditLog,
    Candidate,
    CompetencyScore,
    Decision,
    Evaluation,
    Evidence,
    Flag,
    InterviewPlan,
    InterviewSession,
    Invite,
    Role,
    SessionEvent,
    Turn,
    TurnMetric,
    User,
    get_db,
)
from viva_core.evaluation.recommend import FORMULA
from viva_core.jobs import enqueue
from viva_core.speech_filter import tidy

from . import livekit_svc as lk
from .integrity import PROCTOR_EVENT_TYPES, summarize
from .security import current_user, org_guard

router = APIRouter(prefix="/api", tags=["review"])


async def _session_for(db: AsyncSession, sid: UUID, user: User) -> tuple[InterviewSession, Invite, Role, Candidate]:
    s = await db.get(InterviewSession, sid)
    if s is None:
        raise HTTPException(404, "Interview not found.")
    inv = await db.get(Invite, s.invite_id)
    role = await db.get(Role, inv.role_id) if inv else None
    cand = await db.get(Candidate, inv.candidate_id) if inv else None
    if not inv or not role or not cand:
        raise HTTPException(404, "Interview not found.")
    org_guard(role.org_id, user)
    return s, inv, role, cand


@router.get("/sessions/{sid}/review")
async def review(sid: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    s, inv, role, cand = await _session_for(db, sid, user)
    plan = await db.get(InterviewPlan, s.plan_id)
    snap = plan.snapshot if plan and plan.snapshot else {}
    turns = (await db.execute(select(Turn).where(Turn.session_id == s.id).order_by(Turn.seq))).scalars().all()
    metrics = {m.turn_seq: m for m in (await db.execute(select(TurnMetric).where(TurnMetric.session_id == s.id))).scalars().all()}
    ev = (await db.execute(
        select(Evaluation).where(Evaluation.session_id == s.id).order_by(Evaluation.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    scores_out: list[dict[str, Any]] = []
    flags_out: list[dict[str, Any]] = []
    if ev and ev.status == "done":
        comps = {c["id"]: c for c in snap.get("competencies", [])}
        scores = (await db.execute(select(CompetencyScore).where(CompetencyScore.evaluation_id == ev.id))).scalars().all()
        for cs in scores:
            evs = (await db.execute(select(Evidence).where(Evidence.competency_score_id == cs.id, Evidence.verified.is_(True)))).scalars().all()
            c = comps.get(str(cs.competency_id), {})
            scores_out.append({
                "competency_id": str(cs.competency_id), "name": c.get("name"), "weight": c.get("weight"),
                "must_have": c.get("must_have"), "anchors": c.get("anchors", {}), "score": cs.score,
                "confidence": cs.confidence, "rationale": cs.rationale, "sample_scores": cs.sample_scores,
                "coverage": cs.coverage,
                "evidence": [{"id": str(e.id), "turn_id": str(e.turn_id), "char_start": e.char_start, "char_end": e.char_end,
                              "quote": e.quote, "supports": e.supports, "match": e.match} for e in evs],
            })
        order = [c["id"] for c in snap.get("competencies", [])]
        scores_out.sort(key=lambda x: order.index(x["competency_id"]) if x["competency_id"] in order else 99)
        flags_out = [{"type": f.type, "severity": f.severity, "detail": f.detail, "turn_id": str(f.turn_id) if f.turn_id else None}
                     for f in (await db.execute(select(Flag).where(Flag.evaluation_id == ev.id))).scalars().all()]
    decisions = (await db.execute(select(Decision, User).join(User, User.id == Decision.user_id).where(Decision.session_id == s.id).order_by(Decision.created_at.desc()))).all()
    events = (await db.execute(select(SessionEvent).where(SessionEvent.session_id == s.id).order_by(SessionEvent.created_at))).scalars().all()
    return {
        "session": {
            "id": str(s.id), "status": s.status.value, "started_at": s.started_at.isoformat() if s.started_at else None,
            "ended_at": s.ended_at.isoformat() if s.ended_at else None, "duration_s": s.elapsed_active_ms // 1000,
            "end_reason": s.end_reason, "plan_hash": s.plan_hash, "is_partial": s.is_partial,
        },
        "candidate": {"name": cand.name or "Unnamed candidate", "email": cand.email, "is_simulated": cand.is_simulated},
        "role": {"id": str(role.id), "title": role.title, "level": role.level},
        "plan": {"version": plan.version if plan else None, "rubric_version": plan.rubric_version if plan else None},
        "evaluation": None if ev is None else {
            "status": ev.status, "recommendation": ev.overall_recommendation, "confidence": ev.confidence,
            "detail": ev.recommendation_detail, "model_ids": ev.model_ids, "prompt_version": ev.prompt_version,
            "rubric_version": ev.rubric_version, "plan_hash": ev.plan_hash, "quotes_proposed": ev.quotes_proposed,
            "quotes_rejected": ev.quotes_rejected, "error": ev.error, "formula": FORMULA,
            "finished_at": ev.finished_at.isoformat() if ev.finished_at else None,
        },
        "scores": scores_out,
        "flags": flags_out,
        "turns": [{
            "id": str(t.id), "seq": t.seq, "speaker": t.speaker,
            "text": tidy(t.text) if t.speaker == "agent" else t.text,
            "spoken_text": tidy(t.spoken_text) if t.speaker == "agent" else t.spoken_text,
            "interrupted": t.interrupted, "kind": t.kind, "started_at": t.started_at.isoformat() if t.started_at else None,
            "elapsed_ms": t.elapsed_active_ms, "plan_item_id": str(t.plan_item_id) if t.plan_item_id else None,
            "latency": None if t.seq not in metrics else {
                "voice_to_voice_ms": metrics[t.seq].voice_to_voice_ms, "llm_ttft_ms": metrics[t.seq].llm_ttft_ms,
                "tts_ttfb_ms": metrics[t.seq].tts_ttfb_ms, "eou_delay_ms": metrics[t.seq].eou_delay_ms,
            },
        } for t in turns],
        "metrics": [{
            "turn_seq": m.turn_seq, "voice_to_voice_ms": m.voice_to_voice_ms, "llm_ttft_ms": m.llm_ttft_ms,
            "tts_ttfb_ms": m.tts_ttfb_ms, "eou_delay_ms": m.eou_delay_ms, "stt_latency_ms": m.stt_latency_ms,
            "interrupted": m.interrupted, "at": m.created_at.isoformat(),
        } for m in sorted(metrics.values(), key=lambda m: m.turn_seq)],
        "events": [{"type": e.type, "detail": e.detail, "at": e.created_at.isoformat()} for e in events if e.type not in PROCTOR_EVENT_TYPES],
        "integrity": summarize([e for e in events if e.type in PROCTOR_EVENT_TYPES]),
        "decisions": [{"decision": d.decision, "note": d.note, "by": u.name, "overridden": d.overridden,
                       "ai_recommendation": d.ai_recommendation_at_time, "at": d.created_at.isoformat()} for d, u in decisions],
    }


class DecisionIn(BaseModel):
    decision: str = Field(pattern="^(advance|hold|reject)$")
    note: str = Field(min_length=3, max_length=4000)


AI_TO_DECISION = {"advance": "advance", "hold": "hold", "do_not_advance": "reject", "do_not_advance_must_have_gap": "reject", "needs_human_review": None}


@router.post("/sessions/{sid}/decision")
async def decide(sid: UUID, body: DecisionIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s, *_ = await _session_for(db, sid, user)
    ev = (await db.execute(select(Evaluation).where(Evaluation.session_id == s.id, Evaluation.status == "done").order_by(Evaluation.created_at.desc()).limit(1))).scalar_one_or_none()
    ai = ev.overall_recommendation if ev else None
    mapped = AI_TO_DECISION.get(ai or "", None)
    overridden = bool(ai) and mapped is not None and mapped != body.decision
    db.add(Decision(session_id=s.id, user_id=user.id, decision=body.decision, note=body.note.strip(), ai_recommendation_at_time=ai, overridden=overridden))
    db.add(AuditLog(actor=str(user.id), action="decision", entity=f"session:{s.id}", after={"decision": body.decision, "overridden": overridden}))
    await db.commit()
    return {"ok": True, "overridden": overridden}


@router.post("/sessions/{sid}/reevaluate")
async def reevaluate(sid: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s, *_ = await _session_for(db, sid, user)
    await db.execute(delete(Evaluation).where(Evaluation.session_id == s.id, Evaluation.status != "done"))
    await enqueue(db, "evaluate_session", {"session_id": str(s.id), "force": True})
    await db.commit()
    return {"queued": True}


@router.delete("/sessions/{sid}/data")
async def delete_candidate_data(sid: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Deletes transcript, evaluation and metrics for this candidate session."""
    s, inv, _role, cand = await _session_for(db, sid, user)
    db.add(AuditLog(actor=str(user.id), action="candidate.delete_data", entity=f"session:{s.id}", before={"candidate": str(cand.id)}))
    await db.delete(s)
    cand.name = "Deleted candidate"
    cand.email = None
    await db.commit()
    return {"deleted": True}


@router.post("/sessions/{sid}/chaos/kill-agent")
async def chaos_kill(sid: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    if not get_settings().enable_chaos:
        raise HTTPException(404, "Not found.")
    s, *_ = await _session_for(db, sid, user)
    n = await lk.remove_agent(s.id)
    db.add(SessionEvent(session_id=s.id, type="chaos_kill_agent", detail={"removed": n, "by": str(user.id)}))
    await db.commit()
    return {"removed": n}
