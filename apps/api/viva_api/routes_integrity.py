"""Integrity monitoring: camera and browser signals measured on the candidate's device.

Detection runs in the candidate's browser (MediaPipe face landmarks + object detection). No
video is uploaded. The browser posts time counters every few seconds, plus a small still image
when a signal starts (capped per session). The recruiter sees totals, a timeline and the
stills, labelled "signals, not proof", and can mark the interview as suspected or cleared.
Nothing here changes the AI score or recommendation.
"""

from __future__ import annotations

import base64
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.db import ENDED_STATUSES, AuditLog, SessionEvent, User, get_db

from .integrity import INCIDENT_KINDS
from .routes_public import _auth_session
from .routes_review import _session_for
from .security import RateLimiter, current_user

public_router = APIRouter(prefix="/api/public", tags=["candidate"])
router = APIRouter(prefix="/api", tags=["review"])

MAX_SNAPSHOTS = 12
MAX_SNAPSHOT_BYTES = 40_000
proctor_limiter = RateLimiter(limit=30, window_s=60)



class Counters(BaseModel):
    sampled_ms: int = Field(0, ge=0, le=120_000)
    face_ms: int = Field(0, ge=0, le=120_000)
    no_face_ms: int = Field(0, ge=0, le=120_000)
    multi_ms: int = Field(0, ge=0, le=120_000)
    away_ms: int = Field(0, ge=0, le=120_000)
    phone_ms: int = Field(0, ge=0, le=120_000)
    hidden_ms: int = Field(0, ge=0, le=120_000)
    tab_hidden: int = Field(0, ge=0, le=500)
    window_blur: int = Field(0, ge=0, le=500)


class Incident(BaseModel):
    kind: str = Field(pattern="^(" + "|".join(INCIDENT_KINDS) + ")$")
    at_ms: int = Field(ge=0, le=10**13)  # epoch ms on the candidate device
    dur_ms: int = Field(0, ge=0, le=6 * 3600_000)
    image: str | None = Field(None, max_length=MAX_SNAPSHOT_BYTES * 2)


class ProctorIn(BaseModel):
    camera: str = Field(pattern="^(on|denied|unavailable|error)$")
    counters: Counters
    incidents: list[Incident] = Field(default_factory=list, max_length=50)


def _valid_jpeg(data_url: str) -> bool:
    prefix = "data:image/jpeg;base64,"
    if not data_url.startswith(prefix):
        return False
    try:
        raw = base64.b64decode(data_url[len(prefix):], validate=True)
    except ValueError:
        return False
    return len(raw) <= MAX_SNAPSHOT_BYTES and raw[:3] == b"\xff\xd8\xff"


@public_router.post("/sessions/{sid}/proctor")
async def ingest(sid: UUID, body: ProctorIn, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    s = await _auth_session(db, sid, request)
    proctor_limiter.check(str(s.id))
    if s.status in ENDED_STATUSES:
        return {"ok": True, "ignored": "ended"}
    snaps = (await db.execute(
        select(func.count(SessionEvent.id)).where(SessionEvent.session_id == s.id, SessionEvent.type == "proctor_snapshot")
    )).scalar_one()
    incidents = []
    for inc in body.incidents:
        if inc.image and snaps < MAX_SNAPSHOTS and _valid_jpeg(inc.image):
            db.add(SessionEvent(session_id=s.id, type="proctor_snapshot", detail={"kind": inc.kind, "at_ms": inc.at_ms, "image": inc.image}))
            snaps += 1
        incidents.append({"kind": inc.kind, "at_ms": inc.at_ms, "dur_ms": inc.dur_ms})
    db.add(SessionEvent(session_id=s.id, type="proctor", detail={"camera": body.camera, "counters": body.counters.model_dump(), "incidents": incidents}))
    await db.commit()
    return {"ok": True}


class MarkIn(BaseModel):
    verdict: str = Field(pattern="^(suspected|cleared)$")
    note: str = Field(min_length=3, max_length=2000)


@router.post("/sessions/{sid}/integrity")
async def mark(sid: UUID, body: MarkIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    s, *_ = await _session_for(db, sid, user)
    detail = {"verdict": body.verdict, "note": body.note.strip(), "by": user.name}
    db.add(SessionEvent(session_id=s.id, type="integrity_mark", detail=detail))
    db.add(AuditLog(actor=str(user.id), action="integrity.mark", entity=f"session:{s.id}", after={"verdict": body.verdict}))
    await db.commit()
    return {"ok": True}
