"""Chaos test against a running deployment: during a live interview, remove the agent from the room
via the recruiter chaos endpoint, then poll status until a new agent has resumed. Prints recovery time.

usage: python scripts/chaos_agent_kill.py <api_base> <session_id>
(needs ENABLE_CHAOS=true on the API and DEMO_RECRUITER_* in .env)"""

from __future__ import annotations

import asyncio
import sys
import time

import httpx
from viva_core.config import get_settings


async def main(base: str, sid: str) -> int:
    s = get_settings()
    async with httpx.AsyncClient(base_url=base, timeout=15) as c:
        r = await c.post("/api/auth/login", json={"email": s.demo_recruiter_email, "password": s.demo_recruiter_password})
        r.raise_for_status()
        def resumes(payload: dict) -> int:
            return sum(1 for e in payload.get("events", []) if e.get("type") == "agent_resumed")
        before = resumes((await c.get(f"/api/sessions/{sid}")).json())
        t0 = time.perf_counter()
        print("kill:", (await c.post(f"/api/sessions/{sid}/chaos/kill-agent")).json())
        for _ in range(120):
            await asyncio.sleep(1)
            if resumes((await c.get(f"/api/sessions/{sid}")).json()) > before:
                print(f"agent resumed after {time.perf_counter() - t0:.1f} s")
                return 0
        print("no resume within 120 s")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1], sys.argv[2])))
