"""Seeds a demo org, demo recruiter (DEMO_RECRUITER_EMAIL / DEMO_RECRUITER_PASSWORD) and one
role ("Backend Engineer, SDE-1") with a locked plan. Idempotent."""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from viva_api.security import hash_password
from viva_core.config import get_settings
from viva_core.db import (
    Competency,
    InterviewPlan,
    Org,
    PlanItem,
    Role,
    Rubric,
    User,
    get_sessionmaker,
)
from viva_core.jobs import now
from viva_core.orchestrator import PlanItemSpec, PlanSpec, budget_problem
from viva_core.plans import build_snapshot, content_hash, template_rubric

JD = """We're hiring a Backend Engineer (SDE-1) to build and run the Python services behind our
voice AI platform. You'll design REST and streaming APIs, work with PostgreSQL and queues, debug
production issues, and collaborate with ML and frontend engineers. You should be comfortable with
one backend language (Python preferred), SQL, HTTP, and basic distributed-systems ideas such as
retries, idempotency and caching. 0-2 years of experience."""


async def main() -> None:
    s = get_settings()
    if not s.demo_recruiter_password:
        print("DEMO_RECRUITER_PASSWORD is not set", file=sys.stderr)
        sys.exit(1)
    async with get_sessionmaker()() as db:
        user = (await db.execute(select(User).where(User.email == s.demo_recruiter_email))).scalar_one_or_none()
        if user is None:
            org = Org(name=f"{s.company_name} (demo)")
            db.add(org)
            await db.flush()
            user = User(org_id=org.id, email=s.demo_recruiter_email, name="Demo Recruiter", password_hash=hash_password(s.demo_recruiter_password))
            db.add(user)
            await db.flush()
            print("created demo recruiter", s.demo_recruiter_email)
        else:
            user.password_hash = hash_password(s.demo_recruiter_password)
        role = (await db.execute(select(Role).where(Role.org_id == user.org_id, Role.title == "Backend Engineer, SDE-1"))).scalar_one_or_none()
        if role is None:
            role = Role(org_id=user.org_id, title="Backend Engineer, SDE-1", level="SDE-1", description=JD, target_duration_min=15)
            db.add(role)
            await db.flush()
            rub = Rubric(role_id=role.id, version=1, status="draft", source="template")
            db.add(rub)
            await db.flush()
            plan = InterviewPlan(role_id=role.id, rubric_id=rub.id, rubric_version=1, version=1)
            db.add(plan)
            await db.flush()
            for i, c in enumerate(template_rubric()):
                comp = Competency(rubric_id=rub.id, order=i, name=c["name"], description=c["description"], weight=c["weight"], must_have=c["must_have"], anchors=c["anchors"])
                db.add(comp)
                await db.flush()
                db.add(PlanItem(plan_id=plan.id, competency_id=comp.id, order=i, core_question=c["core_question"], probe_guidance=c["probe_guidance"], time_budget_s=c["time_budget_s"]))
            await db.flush()
            rub = (await db.execute(select(Rubric).where(Rubric.id == rub.id).options(selectinload(Rubric.competencies)))).scalar_one()
            plan = (await db.execute(select(InterviewPlan).where(InterviewPlan.id == plan.id).options(selectinload(InterviewPlan.items)))).scalar_one()
            comps = {c.id: c for c in rub.competencies}
            spec = PlanSpec(tuple(PlanItemSpec(str(i.id), str(i.competency_id), comps[i.competency_id].name, i.core_question, "", i.time_budget_s) for i in plan.items), role.target_duration_min * 60)
            assert budget_problem(spec) is None, budget_problem(spec)
            snap = build_snapshot(role, rub, plan)
            plan.snapshot, plan.content_hash, plan.locked_at = snap, content_hash(snap), now()
            rub.status = "locked"
            print("created role with locked plan", plan.content_hash[:12])
        await db.commit()


if __name__ == "__main__":
    asyncio.run(main())
