"""Runs against the real Postgres in DATABASE_URL (docker compose / local)."""

import asyncio
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import select, text
from viva_core.db import (
    AgentLease,
    Candidate,
    InterviewPlan,
    InterviewSession,
    Invite,
    Org,
    Role,
    Rubric,
    get_sessionmaker,
)
from viva_core.jobs import claim_lease, heartbeat, now, request_recovery

pytestmark = pytest.mark.db


async def _db_up() -> bool:
    try:
        async with get_sessionmaker()() as db:
            await db.execute(text("select 1"))
        return True
    except Exception:
        return False


@pytest.fixture
async def session_id():
    if not await _db_up():
        pytest.skip("no database")
    async with get_sessionmaker()() as db:
        org = Org(name="lease-test")
        db.add(org)
        await db.flush()
        role = Role(org_id=org.id, title="t", level="l")
        db.add(role)
        await db.flush()
        rub = Rubric(role_id=role.id, version=1)
        db.add(rub)
        await db.flush()
        plan = InterviewPlan(role_id=role.id, rubric_id=rub.id, rubric_version=1, version=1, content_hash="x")
        cand = Candidate(org_id=org.id, name="c")
        db.add_all([plan, cand])
        await db.flush()
        inv = Invite(role_id=role.id, plan_id=plan.id, candidate_id=cand.id, token_hash=uuid.uuid4().hex, expires_at=now() + timedelta(hours=1))
        db.add(inv)
        await db.flush()
        s = InterviewSession(invite_id=inv.id, plan_id=plan.id, plan_hash="x", resume_secret_hash="y")
        db.add(s)
        await db.commit()
        sid, org_id = s.id, org.id
    yield sid
    async with get_sessionmaker()() as db:
        await db.execute(text("delete from orgs where id = :id"), {"id": org_id})
        await db.commit()


async def _recover(sid):
    async with get_sessionmaker()() as db:
        return await request_recovery(db, sid, 10, "test")


async def test_twenty_parallel_recovers_one_winner(session_id):
    results = await asyncio.gather(*[_recover(session_id) for _ in range(20)])
    winners = [r for r in results if r[0] == "dispatch"]
    assert len(winners) == 1, results
    assert all(r[0] == "in_progress" for r in results if r[0] != "dispatch")


async def test_stale_generation_cannot_claim(session_id):
    state, gen = await _recover(session_id)
    assert state == "dispatch"
    async with get_sessionmaker()() as db:
        assert not await claim_lease(db, session_id, "w-old", "job-old", gen - 1, 10)
        assert await claim_lease(db, session_id, "w-new", "job-new", gen, 10)
        assert await heartbeat(db, session_id, "job-new", 10)
        assert not await heartbeat(db, session_id, "job-old", 10)
    # healthy lease: recover does nothing
    assert (await _recover(session_id))[0] == "healthy"
    # expire it: the next recover dispatches a new generation
    async with get_sessionmaker()() as db:
        lease = (await db.execute(select(AgentLease).where(AgentLease.session_id == session_id))).scalar_one()
        lease.lease_expires_at = now() - timedelta(seconds=1)
        await db.commit()
    state2, gen2 = await _recover(session_id)
    assert state2 == "dispatch" and gen2 == gen + 1
