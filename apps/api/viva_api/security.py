from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from uuid import UUID

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.config import get_settings
from viva_core.db import AuthSession, User, get_db
from viva_core.jobs import now

_ph = PasswordHasher()
SESSION_COOKIE = "viva_session"
SESSION_TTL = timedelta(days=7)


def sha256(v: str) -> str:
    return hashlib.sha256(v.encode()).hexdigest()


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, h: str) -> bool:
    try:
        return _ph.verify(h, pw)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def ip_hash(request: Request) -> str:
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "")
    return sha256(get_settings().session_secret + ip)


async def current_user(
    viva_session: str | None = Cookie(default=None), db: AsyncSession = Depends(get_db)
) -> User:
    if not viva_session:
        raise HTTPException(401, "Sign in to continue.")
    row = (
        await db.execute(select(AuthSession).where(AuthSession.token_hash == sha256(viva_session)))
    ).scalar_one_or_none()
    if row is None or row.expires_at < now():
        raise HTTPException(401, "Your session expired. Sign in again.")
    user = await db.get(User, row.user_id)
    if user is None:
        raise HTTPException(401, "Sign in to continue.")
    return user


class RateLimiter:
    """In-process sliding window per key. Good enough for one API instance; the architecture
    page explains moving this to Redis when the API scales out."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit = limit
        self.window = window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        t = time.monotonic()
        q = self.hits[key]
        while q and t - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, "Too many requests. Please wait a moment and try again.")
        q.append(t)


public_limiter = RateLimiter(60, 60)
auth_limiter = RateLimiter(10, 60)


def org_guard(entity_org: UUID, user: User) -> None:
    if entity_org != user.org_id:
        raise HTTPException(404, "Not found.")
