"""Candidate-facing endpoints. No recruiter auth; every call after invite lookup is bound to
the session by its resume secret (httpOnly cookie, or x-resume-secret header from
sessionStorage as fallback)."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import Response as RawResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.config import get_settings
from viva_core.db import (
    ENDED_STATUSES,
    Candidate,
    Consent,
    InterviewPlan,
    InterviewSession,
    Invite,
    Role,
    SessionState,
    SessionStatus,
    get_db,
)
from viva_core.gnani import GnaniError, stt_rest, tts_rest
from viva_core.jobs import enqueue, log_event, now, request_recovery

from . import livekit_svc as lk
from .security import ip_hash, new_token, public_limiter, sha256

log = logging.getLogger("viva.public")
router = APIRouter(prefix="/api/public", tags=["candidate"])

CONSENT_VERSION = "2026-12-v2"  # v2 adds camera integrity monitoring
LIVE_STATUSES = (SessionStatus.live, SessionStatus.paused_disconnected)


def _cookie_name(sid: UUID) -> str:
    return f"viva_resume_{str(sid).replace('-', '')[:16]}"


async def _invite_by_token(db: AsyncSession, token: str) -> Invite | None:
    if len(token) < 20 or len(token) > 100:
        return None
    return (await db.execute(select(Invite).where(Invite.token_hash == sha256(token)))).scalar_one_or_none()


async def _auth_session(db: AsyncSession, sid: UUID, request: Request) -> InterviewSession:
    s = await db.get(InterviewSession, sid)
    secret = request.cookies.get(_cookie_name(sid)) or request.headers.get("x-resume-secret")
    if s is None or not secret or sha256(secret) != s.resume_secret_hash:
        raise HTTPException(403, "This interview link can't be resumed from this browser.")
    return s


def _phase_sections(snapshot: dict) -> list[dict]:
    return [{"id": i["id"], "label": i["competency_name"]} for i in snapshot.get("items", [])]


@router.get("/invites/{token}")
async def invite_info(token: str, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    public_limiter.check(ip_hash(request))
    inv = await _invite_by_token(db, token)
    if inv is None:
        return {"state": "invalid"}
    sess = (await db.execute(select(InterviewSession).where(InterviewSession.invite_id == inv.id))).scalar_one_or_none()
    if sess and sess.status in ENDED_STATUSES:
        return {"state": "completed"}
    if inv.expires_at < now() and sess is None:
        return {"state": "expired"}
    role = await db.get(Role, inv.role_id)
    cand = await db.get(Candidate, inv.candidate_id)
    assert role and cand
    has_secret = bool(sess and (request.cookies.get(_cookie_name(sess.id)) or request.headers.get("x-resume-secret")))
    return {
        "state": "valid",
        "company": get_settings().company_name,
        "role_title": role.title,
        "role_level": role.level,
        "duration_min": role.target_duration_min,
        "candidate_first_name": (cand.name or "").split(" ")[0] or None,
        "session_id": str(sess.id) if sess else None,
        "session_status": sess.status.value if sess else None,
        "can_resume": has_secret,
        "consent_version": CONSENT_VERSION,
        "retention_days": get_settings().retention_days,
    }


@router.post("/invites/{token}/session")
async def start_session(token: str, request: Request, response: Response, db: AsyncSession = Depends(get_db)) -> dict:
    public_limiter.check(ip_hash(request))
    inv = await _invite_by_token(db, token)
    if inv is None:
        raise HTTPException(404, "This interview link isn't valid.")
    sess = (await db.execute(select(InterviewSession).where(InterviewSession.invite_id == inv.id).with_for_update())).scalar_one_or_none()
    if sess is not None:
        if sess.status in ENDED_STATUSES:
            raise HTTPException(410, "This interview has already been completed.")
        secret = request.cookies.get(_cookie_name(sess.id)) or request.headers.get("x-resume-secret")
        if not secret or sha256(secret) != sess.resume_secret_hash:
            raise HTTPException(409, "This interview was already started in another browser.")
        return {"session_id": str(sess.id), "status": sess.status.value, "resume_secret": secret}
    if inv.expires_at < now():
        raise HTTPException(410, "This interview link has expired.")
    plan = await db.get(InterviewPlan, inv.plan_id)
    assert plan and plan.content_hash
    secret = new_token(32)
    sess = InterviewSession(invite_id=inv.id, plan_id=plan.id, plan_hash=plan.content_hash, resume_secret_hash=sha256(secret))
    db.add(sess)
    inv.used_at = now()
    await db.flush()
    db.add(SessionState(session_id=sess.id))
    await db.commit()
    response.set_cookie(_cookie_name(sess.id), secret, httponly=True, samesite="lax", secure=get_settings().is_prod,
                        max_age=60 * 60 * 24 * 3, path="/api/public")
    return {"session_id": str(sess.id), "status": sess.status.value, "resume_secret": secret}


class ConsentIn(BaseModel):
    accepted: bool
    consent_text_version: str


@router.post("/sessions/{sid}/consent")
async def consent(sid: UUID, body: ConsentIn, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    s = await _auth_session(db, sid, request)
    if not body.accepted or body.consent_text_version != CONSENT_VERSION:
        raise HTTPException(422, "Please read and accept the consent to continue.")
    exists = (await db.execute(select(func.count(Consent.id)).where(Consent.session_id == s.id))).scalar_one()
    if not exists:
        db.add(Consent(session_id=s.id, consent_text_version=body.consent_text_version, ip_hash=ip_hash(request),
                       user_agent=request.headers.get("user-agent", "")[:500]))
    if s.status in (SessionStatus.created, SessionStatus.checking):
        s.status = SessionStatus.consented
    await db.commit()
    return {"ok": True, "status": s.status.value}


@router.post("/sessions/{sid}/stt-test")
async def stt_test(sid: UUID, request: Request, audio: UploadFile = File(...), db: AsyncSession = Depends(get_db)) -> dict:
    await _auth_session(db, sid, request)
    public_limiter.check("stt:" + ip_hash(request))
    data = await audio.read()
    if len(data) > 1_000_000:
        raise HTTPException(413, "That recording is too long. Say one short sentence.")
    try:
        r = await stt_rest(data)
    except GnaniError as e:
        log.warning("stt test failed: %s", e)
        raise HTTPException(502, "We couldn't reach speech recognition just now. Please try again.") from e
    return {"text": r["text"], "latency_ms": r["latency_ms"]}


_tts_cache: dict[str, bytes] = {}


@router.get("/tts-sample")
async def tts_sample(request: Request) -> RawResponse:
    public_limiter.check("tts:" + ip_hash(request))
    key = get_settings().gnani_tts_voice
    if key not in _tts_cache:
        try:
            _tts_cache[key] = await tts_rest("Hi, this is Viva. If you can hear me clearly, you're all set.")
        except GnaniError as e:
            raise HTTPException(502, "We couldn't load the sound test. Please try again.") from e
    return RawResponse(_tts_cache[key], media_type="audio/wav", headers={"Cache-Control": "public, max-age=3600"})


@router.post("/sessions/{sid}/net-test")
async def net_test(sid: UUID, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    await _auth_session(db, sid, request)
    if not lk.lk_configured():
        raise HTTPException(503, "Real-time audio isn't configured on this server.")
    tok, room = lk.test_token(f"net_{str(sid)[:8]}_{new_token(4)}")
    return {"token": tok, "url": get_settings().livekit_url, "room": room}


async def _admission(db: AsyncSession, s: InterviewSession) -> dict | None:
    """Returns a waiting-room payload when capacity is full, else None."""
    cap = get_settings().admission_capacity
    active = (await db.execute(select(func.count(InterviewSession.id)).where(InterviewSession.status.in_(LIVE_STATUSES), InterviewSession.id != s.id))).scalar_one()
    if active < cap:
        return None
    if s.status != SessionStatus.waiting:
        s.status = SessionStatus.waiting
        await log_event(db, s.id, "admission_wait", active=active, capacity=cap)
    ahead = (await db.execute(select(func.count(InterviewSession.id)).where(InterviewSession.status == SessionStatus.waiting, InterviewSession.updated_at < s.updated_at))).scalar_one()
    await db.commit()
    return {"waiting": True, "position": ahead + 1, "active": active, "capacity": cap}


@router.post("/sessions/{sid}/token")
async def join_token(sid: UUID, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    s = await _auth_session(db, sid, request)
    has_consent = (await db.execute(select(func.count(Consent.id)).where(Consent.session_id == s.id))).scalar_one()
    if not has_consent:
        raise HTTPException(403, "Consent is required before the interview can start.")
    if s.status in ENDED_STATUSES:
        raise HTTPException(410, "This interview has already ended.")
    if not lk.lk_configured():
        raise HTTPException(503, "Real-time audio isn't configured on this server.")
    first_join = s.status not in LIVE_STATUSES
    if first_join:
        wait = await _admission(db, s)
        if wait:
            return wait
        s.status = SessionStatus.live
        s.started_at = s.started_at or now()
        await log_event(db, s.id, "connect", first=True)
        await db.commit()
    inv = await db.get(Invite, s.invite_id)
    cand = await db.get(Candidate, inv.candidate_id) if inv else None
    token = lk.candidate_token(s.id, cand.name if cand else "Candidate")
    state, gen = await request_recovery(db, s.id, get_settings().agent_lease_ttl_s, "start" if first_join else "rejoin")
    if state == "dispatch":
        try:
            await lk.dispatch_agent(s.id, gen, "start" if first_join else "rejoin")
        except Exception as e:
            log.error("agent dispatch failed: %s", e)
            raise HTTPException(503, "We couldn't start your interviewer. Please try again in a moment.") from e
    return {"token": token, "url": get_settings().livekit_url, "room": lk.room_name(s.id), "agent": state}


@router.post("/sessions/{sid}/recover")
async def recover(sid: UUID, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    """Called by the candidate client when the agent participant leaves. Idempotent: the
    lease row lock guarantees at most one new agent per generation."""
    s = await _auth_session(db, sid, request)
    if s.status in ENDED_STATUSES:
        return {"state": "ended"}
    present = await lk.agent_in_room(s.id) if lk.lk_configured() else None
    if present is False:
        # agent is gone even if its last heartbeat is recent: expire a non-pending lease now
        from sqlalchemy import update
        from viva_core.db import AgentLease
        await db.execute(
            update(AgentLease).where(AgentLease.session_id == s.id, ~AgentLease.worker_id.startswith("pending:"))
            .values(lease_expires_at=now())
        )
        await db.commit()
    state, gen = await request_recovery(db, s.id, get_settings().agent_lease_ttl_s, "client_agent_left")
    if state == "dispatch":
        await log_event(db, s.id, "agent_restart", source="client", generation=gen)
        await db.commit()
        await lk.dispatch_agent(s.id, gen, "recover")
    return {"state": state, "generation": gen}


@router.get("/sessions/{sid}/status")
async def status(sid: UUID, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    s = await _auth_session(db, sid, request)
    st = await db.get(SessionState, s.id)
    plan = await db.get(InterviewPlan, s.plan_id)
    snap = plan.snapshot if plan and plan.snapshot else {"items": [], "duration_s": 0}
    orch = st.orchestrator if st else {}
    asked = orch.get("asked", [])
    return {
        "status": s.status.value,
        "phase": st.phase if st else None,
        "elapsed_ms": s.elapsed_active_ms,
        "duration_ms": snap.get("duration_s", 0) * 1000,
        "sections": _phase_sections(snap),
        "current_item": orch.get("current_item"),
        "asked": asked,
        "end_reason": s.end_reason,
    }


@router.post("/sessions/{sid}/end")
async def candidate_end(sid: UUID, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    """Fallback for the End button when the agent can't be reached over the data channel."""
    s = await _auth_session(db, sid, request)
    if s.status in ENDED_STATUSES:
        return {"status": s.status.value}
    if s.status not in LIVE_STATUSES:
        raise HTTPException(409, "The interview hasn't started.")
    s.status = SessionStatus.completed
    s.end_reason = "candidate_ended"
    s.ended_at = now()
    await log_event(db, s.id, "candidate_end", via="api")
    await enqueue(db, "evaluate_session", {"session_id": str(s.id)}, dedupe_key=f"eval:{s.id}")
    await db.commit()
    return {"status": s.status.value}
