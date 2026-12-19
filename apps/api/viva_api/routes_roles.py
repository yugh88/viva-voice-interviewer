from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from viva_core.config import get_settings
from viva_core.db import (
    AuditLog,
    Candidate,
    Competency,
    Evaluation,
    Flag,
    InterviewPlan,
    InterviewSession,
    Invite,
    PlanItem,
    Role,
    Rubric,
    User,
    get_db,
)
from viva_core.jobs import now
from viva_core.llm import LLMUnavailable
from viva_core.orchestrator import PlanItemSpec, PlanSpec, budget_problem
from viva_core.plans import build_snapshot, content_hash, draft_rubric_from_jd, template_rubric

from .security import current_user, new_token, org_guard, sha256

log = logging.getLogger("viva.roles")
router = APIRouter(prefix="/api", tags=["roles"])


class RoleIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    level: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=20000)
    target_duration_min: int = Field(default=15)


class CompetencyIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(default="", max_length=400)
    weight: float = Field(ge=0.1, le=3.0)
    must_have: bool = False
    anchors: dict[str, str]
    core_question: str = Field(min_length=10, max_length=400)
    probe_guidance: str = Field(default="", max_length=400)
    time_budget_s: int = Field(ge=30, le=600)


class DraftIn(BaseModel):
    competencies: list[CompetencyIn] = Field(min_length=1, max_length=8)


class InviteIn(BaseModel):
    candidate_name: str = Field(default="", max_length=200)
    candidate_email: str | None = Field(default=None, max_length=320)
    expires_in_hours: int = Field(default=72, ge=1, le=24 * 30)


async def _role(db: AsyncSession, role_id: UUID, user: User) -> Role:
    r = await db.get(Role, role_id)
    if r is None:
        raise HTTPException(404, "Role not found.")
    org_guard(r.org_id, user)
    return r


async def _latest(db: AsyncSession, role_id: UUID) -> tuple[Rubric | None, InterviewPlan | None]:
    rub = (
        await db.execute(
            select(Rubric).where(Rubric.role_id == role_id).order_by(Rubric.version.desc()).limit(1)
            .options(selectinload(Rubric.competencies))
        )
    ).scalar_one_or_none()
    plan = (
        await db.execute(
            select(InterviewPlan).where(InterviewPlan.role_id == role_id).order_by(InterviewPlan.version.desc()).limit(1)
            .options(selectinload(InterviewPlan.items))
        )
    ).scalar_one_or_none()
    return rub, plan


async def _latest_locked_plan(db: AsyncSession, role_id: UUID) -> InterviewPlan | None:
    return (
        await db.execute(
            select(InterviewPlan).where(InterviewPlan.role_id == role_id, InterviewPlan.locked_at.is_not(None))
            .order_by(InterviewPlan.version.desc()).limit(1)
        )
    ).scalar_one_or_none()


def _draft_out(role: Role, rub: Rubric | None, plan: InterviewPlan | None) -> dict[str, Any]:
    items = {i.competency_id: i for i in (plan.items if plan else [])}
    comps = []
    for c in sorted(rub.competencies if rub else [], key=lambda c: c.order):
        it = items.get(c.id)
        comps.append({
            "id": str(c.id), "name": c.name, "description": c.description, "weight": c.weight,
            "must_have": c.must_have, "anchors": c.anchors,
            "core_question": it.core_question if it else "", "probe_guidance": it.probe_guidance if it else "",
            "time_budget_s": it.time_budget_s if it else 150,
        })
    return {
        "rubric_version": rub.version if rub else None,
        "rubric_status": rub.status if rub else None,
        "rubric_source": rub.source if rub else None,
        "plan_version": plan.version if plan else None,
        "plan_hash": plan.content_hash if plan else None,
        "locked_at": plan.locked_at.isoformat() if plan and plan.locked_at else None,
        "intro_s": plan.intro_s if plan else 60,
        "outro_s": plan.outro_s if plan else 90,
        "duration_s": role.target_duration_min * 60,
        "competencies": comps,
    }


def _role_out(r: Role) -> dict[str, Any]:
    return {
        "id": str(r.id), "title": r.title, "level": r.level, "description": r.description,
        "language": r.language, "target_duration_min": r.target_duration_min,
        "created_at": r.created_at.isoformat(),
    }


@router.get("/roles")
async def list_roles(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> list[dict]:
    roles = (await db.execute(select(Role).where(Role.org_id == user.org_id).order_by(Role.created_at.desc()))).scalars().all()
    out = []
    for r in roles:
        n = (await db.execute(
            select(func.count(InterviewSession.id)).join(Invite, Invite.id == InterviewSession.invite_id).where(Invite.role_id == r.id)
        )).scalar_one()
        locked = await _latest_locked_plan(db, r.id)
        out.append({**_role_out(r), "sessions": n, "locked_plan_version": locked.version if locked else None})
    return out


@router.post("/roles")
async def create_role(body: RoleIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    if body.target_duration_min not in (10, 15, 20):
        raise HTTPException(422, "Duration must be 10, 15 or 20 minutes.")
    r = Role(org_id=user.org_id, title=body.title, level=body.level, description=body.description, target_duration_min=body.target_duration_min)
    db.add(r)
    await db.flush()
    rub = Rubric(role_id=r.id, version=1, status="draft", source="manual")
    db.add(rub)
    await db.flush()
    db.add(InterviewPlan(role_id=r.id, rubric_id=rub.id, rubric_version=1, version=1))
    db.add(AuditLog(actor=str(user.id), action="role.create", entity=f"role:{r.id}", after=_role_out(r)))
    await db.commit()
    return _role_out(r)


@router.get("/roles/{role_id}")
async def get_role(role_id: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = await _role(db, role_id, user)
    rub, plan = await _latest(db, r.id)
    locked = await _latest_locked_plan(db, r.id)
    return {**_role_out(r), "draft": _draft_out(r, rub, plan), "locked_plan_version": locked.version if locked else None}


async def _editable(db: AsyncSession, r: Role) -> tuple[Rubric, InterviewPlan]:
    """Returns the current draft, creating a new version if the latest is locked."""
    rub, plan = await _latest(db, r.id)
    if rub is not None and plan is not None and rub.status == "draft" and plan.locked_at is None:
        return rub, plan
    v = (rub.version if rub else 0) + 1
    pv = (plan.version if plan else 0) + 1
    nrub = Rubric(role_id=r.id, version=v, status="draft", source="manual")
    db.add(nrub)
    await db.flush()
    nplan = InterviewPlan(role_id=r.id, rubric_id=nrub.id, rubric_version=v, version=pv,
                          intro_s=plan.intro_s if plan else 60, outro_s=plan.outro_s if plan else 90)
    db.add(nplan)
    await db.flush()
    return nrub, nplan


async def _replace_draft(db: AsyncSession, rub: Rubric, plan: InterviewPlan, comps: list[dict[str, Any]], source: str) -> None:
    for it in list(plan.items) if "items" in plan.__dict__ else []:
        await db.delete(it)
    for c in list(rub.competencies) if "competencies" in rub.__dict__ else []:
        await db.delete(c)
    await db.flush()
    rub.source = source
    for i, c in enumerate(comps):
        comp = Competency(rubric_id=rub.id, order=i, name=c["name"], description=c.get("description", ""),
                          weight=c["weight"], must_have=c["must_have"], anchors=c["anchors"])
        db.add(comp)
        await db.flush()
        db.add(PlanItem(plan_id=plan.id, competency_id=comp.id, order=i, core_question=c["core_question"],
                        probe_guidance=c.get("probe_guidance", ""), time_budget_s=c["time_budget_s"], variants=[]))
    await db.flush()


@router.post("/roles/{role_id}/draft-rubric")
async def draft_rubric(role_id: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = await _role(db, role_id, user)
    rub, plan = await _editable(db, r)
    await db.refresh(rub, ["competencies"])
    await db.refresh(plan, ["items"])
    fallback_reason = None
    try:
        if len(r.description.strip()) < 40:
            raise LLMUnavailable("Paste a longer job description to draft a rubric.")
        d = await draft_rubric_from_jd(r.title, r.level, r.description, r.target_duration_min)
        comps = [{**c.model_dump(exclude={"anchors"}), "anchors": c.anchors.as_dict()} for c in d.competencies]
        source = "llm"
    except Exception as e:
        log.warning("rubric draft failed, using template: %s", str(e)[:300])
        comps = template_rubric()
        source = "template"
        fallback_reason = str(e)[:200] if isinstance(e, LLMUnavailable) else "The AI draft was not valid twice."
    await _replace_draft(db, rub, plan, comps, source)
    await db.commit()
    rub2, plan2 = await _latest(db, r.id)
    return {"draft": _draft_out(r, rub2, plan2), "source": source, "fallback_reason": fallback_reason}


@router.put("/roles/{role_id}/draft")
async def save_draft(role_id: UUID, body: DraftIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = await _role(db, role_id, user)
    rub, plan = await _editable(db, r)
    await db.refresh(rub, ["competencies"])
    await db.refresh(plan, ["items"])
    for c in body.competencies:
        if set(c.anchors) != {"1", "2", "3", "4"} or any(not v.strip() for v in c.anchors.values()):
            raise HTTPException(422, f"'{c.name}' needs a behavioural anchor for every level 1-4.")
    await _replace_draft(db, rub, plan, [c.model_dump() for c in body.competencies], "manual" if rub.source != "llm" else "llm")
    await db.commit()
    rub2, plan2 = await _latest(db, r.id)
    return {"draft": _draft_out(r, rub2, plan2)}


@router.post("/roles/{role_id}/lock")
async def lock_plan(role_id: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = await _role(db, role_id, user)
    rub, plan = await _latest(db, r.id)
    if rub is None or plan is None or plan.locked_at is not None:
        raise HTTPException(409, "There is no draft to lock. Edit the plan to create a new version.")
    if not any(c.must_have for c in rub.competencies):
        raise HTTPException(422, "Mark at least one competency as must-have before locking.")
    comps = {c.id: c for c in rub.competencies}
    spec = PlanSpec(
        items=tuple(PlanItemSpec(str(i.id), str(i.competency_id), comps[i.competency_id].name, i.core_question, i.probe_guidance, i.time_budget_s) for i in plan.items),
        duration_s=r.target_duration_min * 60, intro_s=plan.intro_s, outro_s=plan.outro_s,
    )
    problem = budget_problem(spec)
    if problem:
        raise HTTPException(422, problem)
    snap = build_snapshot(r, rub, plan)
    plan.snapshot = snap
    plan.content_hash = content_hash(snap)
    plan.locked_at = now()
    rub.status = "locked"
    db.add(AuditLog(actor=str(user.id), action="plan.lock", entity=f"plan:{plan.id}", after={"version": plan.version, "hash": plan.content_hash}))
    await db.commit()
    return {"plan_version": plan.version, "plan_hash": plan.content_hash, "locked_at": plan.locked_at.isoformat()}


@router.post("/roles/{role_id}/invites")
async def create_invite(role_id: UUID, body: InviteIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> dict:
    r = await _role(db, role_id, user)
    plan = await _latest_locked_plan(db, r.id)
    if plan is None:
        raise HTTPException(409, "Lock the interview plan before sharing a link.")
    email = (body.candidate_email or "").strip().lower() or None
    dup = False
    if email:
        dup = (await db.execute(
            select(func.count(Invite.id)).join(Candidate, Candidate.id == Invite.candidate_id)
            .where(Invite.role_id == r.id, Candidate.email == email)
        )).scalar_one() > 0
    cand = Candidate(org_id=user.org_id, name=body.candidate_name.strip(), email=email)
    db.add(cand)
    await db.flush()
    token = new_token(32)
    inv = Invite(role_id=r.id, plan_id=plan.id, candidate_id=cand.id, token_hash=sha256(token),
                 expires_at=now() + timedelta(hours=body.expires_in_hours), created_by=user.id)
    db.add(inv)
    await db.commit()
    return {
        "id": str(inv.id), "url": f"{get_settings().public_web_url}/i/{token}", "token": token,
        "expires_at": inv.expires_at.isoformat(), "duplicate_email": dup, "plan_version": plan.version,
    }


@router.get("/roles/{role_id}/invites")
async def list_invites(role_id: UUID, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> list[dict]:
    r = await _role(db, role_id, user)
    rows = (await db.execute(
        select(Invite, Candidate, InterviewSession).join(Candidate, Candidate.id == Invite.candidate_id)
        .outerjoin(InterviewSession, InterviewSession.invite_id == Invite.id)
        .where(Invite.role_id == r.id).order_by(Invite.created_at.desc())
    )).all()
    return [{
        "id": str(i.id), "candidate_name": c.name, "candidate_email": c.email, "expires_at": i.expires_at.isoformat(),
        "used": i.used_at is not None, "session_status": s.status.value if s else None, "session_id": str(s.id) if s else None,
    } for i, c, s in rows]


@router.get("/candidates")
async def candidates(status: str | None = None, role_id: UUID | None = None, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)) -> list[dict]:
    q = (
        select(InterviewSession, Invite, Candidate, Role)
        .join(Invite, Invite.id == InterviewSession.invite_id)
        .join(Candidate, Candidate.id == Invite.candidate_id)
        .join(Role, Role.id == Invite.role_id)
        .where(Role.org_id == user.org_id)
        .order_by(InterviewSession.created_at.desc())
    )
    if status:
        q = q.where(InterviewSession.status == status)
    if role_id:
        q = q.where(Role.id == role_id)
    rows = (await db.execute(q)).all()
    out = []
    from viva_core.db import Decision  # local import keeps the module header readable
    for s, inv, c, r in rows:
        ev = (await db.execute(
            select(Evaluation).where(Evaluation.session_id == s.id, Evaluation.status == "done").order_by(Evaluation.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        nflags = 0
        if ev:
            nflags = (await db.execute(select(func.count(Flag.id)).where(Flag.evaluation_id == ev.id))).scalar_one()
        dec = (await db.execute(select(Decision).where(Decision.session_id == s.id).order_by(Decision.created_at.desc()).limit(1))).scalar_one_or_none()
        out.append({
            "session_id": str(s.id), "candidate_name": c.name or "Unnamed candidate", "candidate_email": c.email,
            "is_simulated": c.is_simulated, "role_title": r.title, "role_id": str(r.id), "status": s.status.value,
            "duration_s": s.elapsed_active_ms // 1000, "started_at": s.started_at.isoformat() if s.started_at else None,
            "recommendation": ev.overall_recommendation if ev else None, "confidence": ev.confidence if ev else None,
            "flags": nflags, "decision": dec.decision if dec else None, "end_reason": s.end_reason,
        })
    return out
