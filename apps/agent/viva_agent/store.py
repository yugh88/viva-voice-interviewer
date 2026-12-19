"""Agent-side persistence. Writes go through one ordered async queue so the audio loop never
waits on the database, and each turn is committed in the same transaction as the orchestrator
snapshot (so a crash can never leave a turn without its state, or the reverse)."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from viva_core.db import (
    Candidate,
    InterviewPlan,
    InterviewSession,
    Invite,
    Role,
    SessionEvent,
    SessionState,
    SessionStatus,
    Turn,
    TurnMetric,
    WorkerHeartbeat,
    get_sessionmaker,
)
from viva_core.jobs import enqueue

log = logging.getLogger("viva.agent.store")


def ts(t: float | None) -> datetime | None:
    return datetime.fromtimestamp(t, UTC) if t else None


async def load_context(session_id: uuid.UUID) -> dict[str, Any]:
    async with get_sessionmaker()() as db:
        s = await db.get(InterviewSession, session_id)
        if s is None:
            raise RuntimeError("session not found")
        plan = await db.get(InterviewPlan, s.plan_id)
        inv = await db.get(Invite, s.invite_id)
        cand = await db.get(Candidate, inv.candidate_id) if inv else None
        role = await db.get(Role, inv.role_id) if inv else None
        st = await db.get(SessionState, session_id)
        turns = (await db.execute(select(Turn).where(Turn.session_id == session_id).order_by(Turn.seq.desc()).limit(8))).scalars().all()
        max_seq = (await db.execute(select(func.max(Turn.seq)).where(Turn.session_id == session_id))).scalar_one()
        assert plan and plan.snapshot and role
        return {
            "status": s.status,
            "elapsed_ms": s.elapsed_active_ms,
            "snapshot": plan.snapshot,
            "plan_hash": s.plan_hash,
            "candidate_name": (cand.name if cand else "") or "",
            "role_title": role.title,
            "role_level": role.level,
            "orchestrator": st.orchestrator if st and st.orchestrator else None,
            "last_turns": [{"speaker": t.speaker, "text": t.text} for t in reversed(turns)],
            "next_seq": (max_seq + 1) if max_seq is not None else 0,
        }


class Store:
    def __init__(self, session_id: uuid.UUID) -> None:
        self.session_id = session_id
        self.q: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def close(self, timeout: float = 8.0) -> None:
        await self.q.put(("stop", {}))
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout)
            except TimeoutError:
                log.error("store flush timed out")

    def turn(self, **kw: Any) -> None:
        self.q.put_nowait(("turn", kw))

    def metric(self, **kw: Any) -> None:
        self.q.put_nowait(("metric", kw))

    def event(self, type_: str, **detail: Any) -> None:
        self.q.put_nowait(("event", {"type": type_, "detail": detail}))

    def snapshot(self, **kw: Any) -> None:
        self.q.put_nowait(("snapshot", kw))

    def status(self, **kw: Any) -> None:
        self.q.put_nowait(("status", kw))

    async def _run(self) -> None:
        sm = get_sessionmaker()
        while True:
            kind, kw = await self.q.get()
            if kind == "stop":
                return
            for attempt in range(3):
                try:
                    async with sm() as db:
                        await self._apply(db, kind, kw)
                        await db.commit()
                    break
                except Exception:
                    log.exception("store write failed (%s, attempt %s)", kind, attempt + 1)
                    await asyncio.sleep(0.5 * (attempt + 1))

    async def _write_state(self, db: Any, orch: dict[str, Any], elapsed_ms: int) -> None:
        cur = orch.get("current_item")
        vals = dict(
            phase=orch["phase"], current_item_idx=len(orch.get("asked", [])) - 1 if cur else -1,
            probes_used=orch.get("probes_used", {}), coverage=orch.get("coverage", {}),
            item_elapsed_ms=orch.get("item_elapsed_ms", {}), pending_question_text=orch.get("pending_question"),
            orchestrator=orch,
        )
        await db.execute(
            insert(SessionState).values(session_id=self.session_id, snapshot_seq=1, **vals)
            .on_conflict_do_update(index_elements=["session_id"], set_={**vals, "snapshot_seq": SessionState.snapshot_seq + 1, "updated_at": func.now()})
        )
        await db.execute(update(InterviewSession).where(InterviewSession.id == self.session_id).values(elapsed_active_ms=elapsed_ms))

    async def _apply(self, db: Any, kind: str, kw: dict[str, Any]) -> None:
        sid = self.session_id
        if kind == "turn":
            orch = kw.pop("orch")
            elapsed = kw.pop("elapsed_ms")
            last_agent = kw.pop("last_agent_utterance", None)
            db.add(Turn(session_id=sid, started_at=ts(kw.pop("started_at", None)), ended_at=ts(kw.pop("ended_at", None)), elapsed_active_ms=elapsed, **kw))
            await self._write_state(db, orch, elapsed)
            if last_agent is not None:
                await db.execute(update(SessionState).where(SessionState.session_id == sid).values(last_agent_utterance=last_agent))
        elif kind == "snapshot":
            await self._write_state(db, kw["orch"], kw["elapsed_ms"])
        elif kind == "metric":
            db.add(TurnMetric(session_id=sid, **kw))
        elif kind == "event":
            db.add(SessionEvent(session_id=sid, type=kw["type"], detail=kw["detail"]))
        elif kind == "status":
            vals: dict[str, Any] = {"status": SessionStatus(kw["status"])}
            for k in ("end_reason", "is_partial", "elapsed_active_ms"):
                if k in kw:
                    vals[k] = kw[k]
            if kw.get("ended"):
                vals["ended_at"] = func.now()
            if kw.get("disconnected") is True:
                vals["disconnected_at"] = func.now()
            elif kw.get("disconnected") is False:
                vals["disconnected_at"] = None
            await db.execute(update(InterviewSession).where(InterviewSession.id == sid).values(**vals))
            if kw.get("evaluate"):
                await enqueue(db, "evaluate_session", {"session_id": str(sid)}, dedupe_key=f"eval:{sid}")


async def worker_heartbeat(worker_id: str, active_jobs: int, cpu_pct: float | None, info: dict[str, Any]) -> None:
    async with get_sessionmaker()() as db:
        await db.execute(
            insert(WorkerHeartbeat).values(worker_id=worker_id, kind="agent", active_jobs=active_jobs, cpu_pct=cpu_pct, info=info)
            .on_conflict_do_update(index_elements=["worker_id"], set_={"heartbeat_at": func.now(), "active_jobs": active_jobs, "cpu_pct": cpu_pct, "info": info})
        )
        await db.commit()
