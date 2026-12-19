from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from viva_core.config import get_settings
from viva_core.db import AuthSession, Org, User, get_db
from viva_core.jobs import now

from .security import (
    SESSION_COOKIE,
    SESSION_TTL,
    auth_limiter,
    current_user,
    hash_password,
    ip_hash,
    new_token,
    sha256,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)


class SignupIn(LoginIn):
    name: str = Field(min_length=1, max_length=200)
    org_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=8, max_length=200)


def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(
        SESSION_COOKIE, token, httponly=True, samesite="lax", secure=get_settings().is_prod,
        max_age=int(SESSION_TTL.total_seconds()), path="/",
    )


async def _start_session(db: AsyncSession, user: User, resp: Response) -> None:
    token = new_token()
    db.add(AuthSession(user_id=user.id, token_hash=sha256(token), expires_at=now() + SESSION_TTL))
    await db.commit()
    _set_cookie(resp, token)


def user_out(u: User) -> dict[str, str]:
    return {"id": str(u.id), "email": u.email, "name": u.name, "org_id": str(u.org_id)}


@router.post("/login")
async def login(body: LoginIn, request: Request, resp: Response, db: AsyncSession = Depends(get_db)) -> dict:
    auth_limiter.check(ip_hash(request))
    u = (await db.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    if u is None or not verify_password(body.password, u.password_hash):
        raise HTTPException(401, "That email and password don't match.")
    await _start_session(db, u, resp)
    return user_out(u)


@router.post("/signup")
async def signup(body: SignupIn, request: Request, resp: Response, db: AsyncSession = Depends(get_db)) -> dict:
    auth_limiter.check(ip_hash(request))
    exists = (await db.execute(select(User).where(User.email == body.email.lower()))).scalar_one_or_none()
    if exists:
        raise HTTPException(409, "An account with this email already exists.")
    org = Org(name=body.org_name)
    db.add(org)
    await db.flush()
    u = User(org_id=org.id, email=body.email.lower(), name=body.name, password_hash=hash_password(body.password))
    db.add(u)
    await db.flush()
    await _start_session(db, u, resp)
    return user_out(u)


@router.post("/logout")
async def logout(request: Request, resp: Response, db: AsyncSession = Depends(get_db)) -> dict:
    tok = request.cookies.get(SESSION_COOKIE)
    if tok:
        row = (await db.execute(select(AuthSession).where(AuthSession.token_hash == sha256(tok)))).scalar_one_or_none()
        if row:
            await db.delete(row)
            await db.commit()
    resp.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: User = Depends(current_user)) -> dict:
    return user_out(user)
