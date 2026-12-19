"""Evaluation + housekeeping worker. Pulls jobs with SELECT ... FOR UPDATE SKIP LOCKED.

Job types:
  evaluate_session   run the evaluation pipeline for a finished session (idempotent per prompt version)
  recover_orphans    (self-scheduled every 5 s) live sessions whose agent lease is stale -> re-dispatch
  expire_sessions    (self-scheduled every 60 s) paused sessions past the grace window -> abandoned
  retention          (self-scheduled hourly) delete transcripts older than the retention window

Run: python -m viva_worker.main
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from viva_core.config import get_settings
from viva_core.db import (
    AgentLease,
    Candidate,
    CompetencyScore,
    Evaluation,
    Evidence,
    Flag,
    InterviewPlan,
    InterviewSession,
    Invite,
    SessionEvent,
    SessionStatus,
    Turn,
    WorkerHeartbeat,
    get_sessionmaker,
)
from viva_core.evaluation.pipeline import PROMPT_VERSION, EvalCompetency, EvalTurn, run_evaluation
from viva_core.jobs import claim, enqueue, finish, log_event, now, request_recovery
from viva_core.logging import setup_logging, worker_id_var
from viva_core.orchestrator import Orchestrator, OrchestratorState, PlanSpec

setup_logging("worker")
log = logging.getLogger("viva.worker")
WORKER_ID = f"eval:{socket.gethostname()}:{os.getpid()}"
worker_id_var.set(WORKER_ID)
stop = asyncio.Event()


def coverage_by_competency(snapshot: dict[str, Any], orch_state: dict[str, Any] | None) -> dict[str, str]:
    plan = PlanSpec.from_snapshot(snapshot)
    if not orch_state:
        return {i.competency_id: "not_covered" for i in plan.items}
    o = Orchestrator(plan, OrchestratorState.from_json(orch_state))
    return {v["competency_id"]: v["coverage"] for v in o.coverage_report().values()}


async def evaluate_session(payload: dict[str, Any]) -> None:
    sid = uuid.UUID(payload["session_id"])
    sm = get_sessionmaker()
    async with sm() as db:
        s = await db.get(InterviewSession, sid)
        if s is None:
            return
        if s.status not in (SessionStatus.completed, SessionStatus.abandoned, SessionStatus.eval_failed, SessionStatus.evaluated, SessionStatus.evaluating):
            raise RuntimeError(f"session not finished ({s.status})")
        existing = (await db.execute(select(Evaluation).where(Evaluation.session_id == sid, Evaluation.prompt_version == PROMPT_VERSION))).scalar_one_or_none()
        if existing and existing.status == "done" and not payload.get("force"):
            log.info("already evaluated", extra={"session_id": str(sid)})
            return
        if existing:
            await db.delete(existing)
            await db.flush()
        plan = await db.get(InterviewPlan, s.plan_id)
        inv = await db.get(Invite, s.invite_id)
        cand = await db.get(Candidate, inv.candidate_id) if inv else None
        from viva_core.db import SessionState
        st = await db.get(SessionState, sid)
        assert plan and plan.snapshot
        snap = plan.snapshot
        ev = Evaluation(session_id=sid, status="running", prompt_version=PROMPT_VERSION, rubric_version=plan.rubric_version, plan_hash=s.plan_hash)
        db.add(ev)
        s.status = SessionStatus.evaluating
        await db.commit()
        ev_id = ev.id
        turns = (await db.execute(select(Turn).where(Turn.session_id == sid).order_by(Turn.seq))).scalars().all()
        eturns = [EvalTurn(str(t.id), t.seq, t.speaker, t.text, t.kind, str(t.plan_item_id) if t.plan_item_id else None,
                           t.started_at.timestamp() if t.started_at else None, t.ended_at.timestamp() if t.ended_at else None) for t in turns]
        comps = [EvalCompetency(c["id"], c["name"], c.get("description", ""), float(c["weight"]), bool(c["must_have"]), c["anchors"]) for c in snap["competencies"]]
        cov = coverage_by_competency(snap, st.orchestrator if st else None)
        cand_name, cand_email, partial = (cand.name if cand else None), (cand.email if cand else None), s.is_partial

    try:
        if not any(t.speaker == "candidate" for t in eturns):
            raise RuntimeError("no candidate speech in transcript")
        out = await run_evaluation(comps, eturns, cov, candidate_name=cand_name, candidate_email=cand_email,
                                   is_partial=partial, second_model=get_settings().eval_llm_second_model or None)
    except Exception as e:
        async with sm() as db:
            ev2 = await db.get(Evaluation, ev_id)
            s2 = await db.get(InterviewSession, sid)
            if ev2:
                ev2.status, ev2.error, ev2.finished_at = "failed", str(e)[:1000], now()
            if s2:
                s2.status = SessionStatus.eval_failed
            await db.commit()
        raise

    async with sm() as db:
        ev2 = await db.get(Evaluation, ev_id)
        assert ev2
        for sc in out.scores:
            cs = CompetencyScore(evaluation_id=ev_id, competency_id=uuid.UUID(sc.competency_id), score=sc.score, confidence=sc.confidence,
                                 rationale=sc.rationale, sample_scores=sc.samples, coverage=sc.coverage)
            db.add(cs)
            await db.flush()
            for e in sc.evidence:
                db.add(Evidence(competency_score_id=cs.id, turn_id=uuid.UUID(e.turn_id), char_start=e.char_start, char_end=e.char_end,
                                quote=e.quote, verified=True, supports=e.supports, match=e.match))
        for f in out.flags:
            db.add(Flag(evaluation_id=ev_id, type=f.type, severity=f.severity, detail=f.detail, turn_id=uuid.UUID(f.turn_id) if f.turn_id else None))
        ev2.status = "done"
        ev2.model_ids = out.model_ids
        ev2.overall_recommendation = str(out.recommendation["recommendation"])
        ev2.recommendation_detail = out.recommendation
        ev2.confidence = float(out.recommendation["confidence"])  # type: ignore[arg-type]
        ev2.quotes_proposed, ev2.quotes_rejected = out.quotes_proposed, out.quotes_rejected
        ev2.finished_at = now()
        s2 = await db.get(InterviewSession, sid)
        if s2:
            s2.status = SessionStatus.evaluated
        await db.commit()
    log.info("evaluated", extra={"session_id": str(sid)})


async def recover_orphans() -> None:
    """Live sessions with an expired lease and a connected candidate get a new agent."""
    from viva_api import livekit_svc as lk  # shares the dispatch helper with the API

    if not lk.lk_configured():
        return
    sm = get_sessionmaker()
    async with sm() as db:
        rows = (await db.execute(
            select(InterviewSession.id).join(AgentLease, AgentLease.session_id == InterviewSession.id)
            .where(InterviewSession.status == SessionStatus.live, AgentLease.lease_expires_at < now())
        )).scalars().all()
    for sid in rows:
        async with sm() as db:
            state, gen = await request_recovery(db, sid, get_settings().agent_lease_ttl_s, "orphan_sweep")
            if state == "dispatch":
                await log_event(db, sid, "agent_restart", source="sweep", generation=gen)
                await db.commit()
        if state == "dispatch":
            try:
                await lk.dispatch_agent(sid, gen, "recover")
                log.info("re-dispatched orphan", extra={"session_id": str(sid)})
            except Exception:
                log.exception("orphan dispatch failed")


async def expire_sessions() -> None:
    sm = get_sessionmaker()
    grace = get_settings().reconnect_grace_s
    async with sm() as db:
        rows = (await db.execute(
            select(InterviewSession).where(
                InterviewSession.status == SessionStatus.paused_disconnected,
                InterviewSession.disconnected_at < now() - timedelta(seconds=grace + 30),
            )
        )).scalars().all()
        for s in rows:
            s.status = SessionStatus.abandoned
            s.end_reason = "abandoned"
            s.is_partial = True
            s.ended_at = now()
            db.add(SessionEvent(session_id=s.id, type="abandoned", detail={"by": "expire_sweep"}))
            await enqueue(db, "evaluate_session", {"session_id": str(s.id)}, dedupe_key=f"eval:{s.id}")
        # never-started sessions waiting > 30 min drop out of the waiting room
        await db.commit()


async def retention() -> None:
    days = get_settings().retention_days
    async with get_sessionmaker()() as db:
        old = select(InterviewSession.id).where(InterviewSession.ended_at < now() - timedelta(days=days))
        n = (await db.execute(delete(Turn).where(Turn.session_id.in_(old)))).rowcount
        # camera stills are personal data too: same retention window as the transcript
        await db.execute(delete(SessionEvent).where(SessionEvent.session_id.in_(old), SessionEvent.type == "proctor_snapshot"))
        await db.commit()
        if n:
            log.info("retention deleted %s turns", n)


HANDLERS = {"evaluate_session": evaluate_session}


async def job_loop() -> None:
    sm = get_sessionmaker()
    while not stop.is_set():
        try:
            async with sm() as db:
                job = await claim(db, WORKER_ID, list(HANDLERS))
            if job is None:
                await asyncio.wait_for(stop.wait(), timeout=1.5)
                continue
            try:
                await HANDLERS[job.type](job.payload)
                async with sm() as db:
                    await finish(db, job.id, True)
            except Exception as e:
                log.exception("job %s failed", job.type)
                async with sm() as db:
                    await finish(db, job.id, False, repr(e))
        except TimeoutError:
            continue
        except Exception:
            log.exception("job loop error")
            await asyncio.sleep(2)


async def every(seconds: float, fn: Any) -> None:
    while not stop.is_set():
        try:
            await fn()
        except Exception:
            log.exception("periodic %s failed", fn.__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
        except TimeoutError:
            pass


async def beat() -> None:
    async with get_sessionmaker()() as db:
        busy = (await db.execute(select(func.count()).select_from(Evaluation).where(Evaluation.status == "running"))).scalar_one()
        await db.execute(
            insert(WorkerHeartbeat).values(worker_id=WORKER_ID, kind="eval", active_jobs=busy, info={"prompt_version": PROMPT_VERSION})
            .on_conflict_do_update(index_elements=["worker_id"], set_={"heartbeat_at": func.now(), "active_jobs": busy})
        )
        await db.commit()


async def run_loops() -> None:
    """All worker loops. Also embedded in the API process when VIVA_EMBED_WORKER=1 (single-service hosting)."""
    log.info("worker started")
    await asyncio.gather(job_loop(), job_loop(), every(5, recover_orphans), every(60, expire_sessions), every(3600, retention), every(10, beat))


async def main() -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await run_loops()


if __name__ == "__main__":
    asyncio.run(main())
