from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from viva_core.config import get_settings
from viva_core.db import get_sessionmaker
from viva_core.logging import setup_logging

from . import livekit_svc as lk
from .routes_auth import router as auth_router
from .routes_integrity import public_router as integrity_public_router
from .routes_integrity import router as integrity_router
from .routes_ops import router as ops_router
from .routes_public import router as public_router
from .routes_review import router as review_router
from .routes_roles import router as roles_router

setup_logging("api")
log = logging.getLogger("viva.api")

@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = None
    if os.environ.get("VIVA_EMBED_WORKER") == "1":
        from viva_worker.main import run_loops

        task = asyncio.create_task(run_loops())
        log.info("embedded eval worker started")
    yield
    if task:
        task.cancel()


app = FastAPI(title="Viva API", version="0.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
for r in (auth_router, roles_router, public_router, review_router, ops_router, integrity_public_router, integrity_router):
    app.include_router(r)


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(x) for x in first.get("loc", [])[1:])
    msg = first.get("msg", "Invalid input")
    return JSONResponse(status_code=422, content={"detail": f"{field}: {msg}" if field else msg})


@app.middleware("http")
async def secure_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Cache-Control"] = resp.headers.get("Cache-Control", "no-store")
    return resp


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/readyz")
async def readyz() -> JSONResponse:
    checks: dict[str, object] = {}
    try:
        async with get_sessionmaker()() as s:
            await s.execute(text("select 1"))
        checks["db"] = True
    except Exception as e:
        checks["db"] = f"error: {str(e)[:120]}"
    checks["livekit_configured"] = lk.lk_configured()
    s = get_settings()
    checks["gnani_configured"] = bool(s.gnani_api_key)
    checks["llm_configured"] = bool(s.llm_api_key)
    ok = checks["db"] is True
    return JSONResponse(status_code=200 if ok else 503, content={"ok": ok, **checks})


@app.get("/api/config")
async def public_config() -> dict:
    s = get_settings()
    return {"company": s.company_name, "chaos_enabled": s.enable_chaos, "livekit_url": s.livekit_url}
