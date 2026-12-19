"""Postgres job queue (SELECT ... FOR UPDATE SKIP LOCKED) and agent leases."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db import AgentLease, Job, SessionEvent


def now() -> datetime:
    return datetime.now(UTC)


async def enqueue(db: AsyncSession, type_: str, payload: dict[str, Any], *, dedupe_key: str | None = None, delay_s: float = 0) -> None:
    stmt = insert(Job).values(
        id=uuid.uuid4(), type=type_, payload=payload, status="queued",
        run_after=now() + timedelta(seconds=delay_s), dedupe_key=dedupe_key,
    )
    if dedupe_key:
        stmt = stmt.on_conflict_do_nothing(index_elements=["dedupe_key"])
    await db.execute(stmt)


async def claim(db: AsyncSession, worker_id: str, types: list[str], lock_s: int = 300) -> Job | None:
    row = (
        await db.execute(
            select(Job)
            .where(Job.status.in_(["queued", "running"]), Job.type.in_(types), Job.run_after <= now())
            .where((Job.locked_until.is_(None)) | (Job.locked_until < now()))
            .order_by(Job.run_after)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    row.status = "running"
    row.locked_by = worker_id
    row.locked_until = now() + timedelta(seconds=lock_s)
    row.attempts += 1
    await db.commit()
    return row


async def finish(db: AsyncSession, job_id: uuid.UUID, ok: bool, error: str | None = None, max_attempts: int = 3) -> None:
    job = await db.get(Job, job_id)
    if job is None:
        return
    if ok:
        job.status = "done"
        job.last_error = None
    else:
        job.last_error = (error or "")[:2000]
        if job.attempts >= max_attempts:
            job.status = "failed"
        else:
            job.status = "queued"
            job.run_after = now() + timedelta(seconds=10 * 2 ** job.attempts)
    job.locked_until = None
    job.locked_by = None
    await db.commit()


async def log_event(db: AsyncSession, session_id: uuid.UUID, type_: str, **detail: Any) -> None:
    db.add(SessionEvent(session_id=session_id, type=type_, detail=detail))


# ---------------- agent leases ----------------

async def request_recovery(db: AsyncSession, session_id: uuid.UUID, ttl_s: int, reason: str) -> tuple[str, int]:
    """Atomically decides whether a new agent must be dispatched.

    Returns ("dispatch", generation) for exactly one caller when the lease is stale; others get
    ("healthy"|"in_progress", generation). Row lock + expiry make this exclusive even under
    many concurrent callers.
    """
    await db.execute(
        insert(AgentLease)
        .values(session_id=session_id, worker_id="none", job_id="", lease_expires_at=now() - timedelta(seconds=1), generation=0)
        .on_conflict_do_nothing(index_elements=["session_id"])
    )
    lease = (
        await db.execute(select(AgentLease).where(AgentLease.session_id == session_id).with_for_update())
    ).scalar_one()
    t = now()
    if lease.lease_expires_at > t:
        state = "in_progress" if lease.worker_id.startswith("pending:") else "healthy"
        await db.commit()
        return state, lease.generation
    lease.generation += 1
    lease.worker_id = f"pending:{reason}"
    lease.job_id = ""
    lease.lease_expires_at = t + timedelta(seconds=max(ttl_s, 20))  # time for the new agent to boot
    gen = lease.generation
    await log_event(db, session_id, "agent_dispatch", reason=reason, generation=gen)
    await db.commit()
    return "dispatch", gen


async def claim_lease(db: AsyncSession, session_id: uuid.UUID, worker_id: str, job_id: str, generation: int, ttl_s: int) -> bool:
    """The dispatched agent claims the lease. A stale dispatch (older generation) loses."""
    res = await db.execute(
        update(AgentLease)
        .where(AgentLease.session_id == session_id, AgentLease.generation == generation)
        .values(worker_id=worker_id, job_id=job_id, heartbeat_at=now(), lease_expires_at=now() + timedelta(seconds=ttl_s))
    )
    await db.commit()
    return (res.rowcount or 0) == 1  # type: ignore[attr-defined]


async def heartbeat(db: AsyncSession, session_id: uuid.UUID, job_id: str, ttl_s: int) -> bool:
    res = await db.execute(
        update(AgentLease)
        .where(AgentLease.session_id == session_id, AgentLease.job_id == job_id)
        .values(heartbeat_at=now(), lease_expires_at=now() + timedelta(seconds=ttl_s))
    )
    await db.commit()
    return (res.rowcount or 0) == 1  # type: ignore[attr-defined]


async def release_lease(db: AsyncSession, session_id: uuid.UUID, job_id: str) -> None:
    await db.execute(
        update(AgentLease)
        .where(AgentLease.session_id == session_id, AgentLease.job_id == job_id)
        .values(lease_expires_at=now() - timedelta(seconds=1), worker_id="released")
    )
    await db.commit()


_ = text
