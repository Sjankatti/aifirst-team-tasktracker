from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.exc import DataError, IntegrityError, StatementError

from .config import BASE_DIR, settings
from .db import SessionLocal, engine, init_db
from .models import User
from .routers import ai, ai_settings, analysis, audit, auth, completion, extras, knowledge, profile, reminders, reports, tasks, users
from .services.reminders import reminder_loop, run_reminders

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("tasktracker")
STATIC = BASE_DIR / "static"


_init_lock = threading.Lock()
_initialized = False
_last_reminder_run = 0.0


def ensure_initialized() -> None:
    """Create tables and demo data once per process (idempotent; safe on serverless cold starts)."""
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        if engine.dialect.name == "postgresql":
            # Several serverless instances may start at once: serialise schema creation and seeding.
            with engine.connect() as lock_conn:
                lock_conn.execute(text("SELECT pg_advisory_lock(7310421)"))
                try:
                    _create_and_seed()
                finally:
                    lock_conn.execute(text("SELECT pg_advisory_unlock(7310421)"))
                    lock_conn.commit()
        else:
            _create_and_seed()
        _initialized = True


def _create_and_seed() -> None:
    init_db()
    with SessionLocal() as db:
        if db.scalar(select(func.count(User.id))):
            return
        from .team_seed import seed_team
        seed_team(db)
        log.info("Loaded the AI FIRST Team roster")


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not os.getenv("VERCEL"):  # on Vercel the first request initialises (start-up time is capped there)
        ensure_initialized()
    log.info("LLM provider: %s", settings.llm_provider if settings.llm_enabled else "builtin fallback")
    stop = asyncio.Event()
    task = asyncio.create_task(reminder_loop(stop)) if settings.scheduler_enabled else None
    yield
    stop.set()
    if task:
        await task


app = FastAPI(title=settings.app_name, lifespan=lifespan,
              docs_url="/api/docs" if settings.env != "production" else None, redoc_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    global _last_reminder_run
    if not _initialized:
        await asyncio.to_thread(ensure_initialized)
    if settings.reminders_on_request and request.url.path.startswith("/api/") \
            and time.monotonic() - _last_reminder_run > settings.reminder_interval_seconds:
        _last_reminder_run = time.monotonic()
        def _run():
            with SessionLocal() as db:
                run_reminders(db)
        try:
            await asyncio.to_thread(_run)
        except Exception:
            log.exception("Opportunistic reminder run failed")
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not request.url.path.startswith("/api/docs") and request.url.path != "/openapi.json":
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    if settings.cookie_secure:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return resp


@app.exception_handler(IntegrityError)
async def _integrity(_request: Request, _exc: IntegrityError):
    return JSONResponse({"detail": "That record already exists or conflicts with existing data (for example, the email is already in use)."},
                        status_code=409)


def _out_of_range(_request: Request, _exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": "A number in the request is out of range."}, status_code=422)


# IDs or counts larger than the database integer type (e.g. 9223372036854775808) raise OverflowError on SQLite and
# DataError on PostgreSQL. They are client errors, not server errors.
app.add_exception_handler(OverflowError, _out_of_range)
app.add_exception_handler(DataError, _out_of_range)


@app.exception_handler(StatementError)
async def _statement_error(request: Request, exc: StatementError):
    if isinstance(exc.orig, (OverflowError, ValueError)):
        return _out_of_range(request, exc)
    raise exc


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        field = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query"))
        msg = str(e.get("msg", "Invalid value")).removeprefix("Value error, ")
        msgs.append(f"{field}: {msg}" if field else msg)
    return JSONResponse(status_code=422, content={"detail": "; ".join(msgs[:6]), "errors": msgs})


for r in (auth.router, profile.router, users.router, completion.router, analysis.router, extras.router, tasks.router, reminders.router, reports.router,
          ai_settings.router, ai.router, knowledge.router, audit.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    with engine.connect() as c:
        c.execute(text("SELECT 1"))
    return {"ok": True, "database": engine.dialect.name, "llm": settings.llm_provider if settings.llm_enabled else "builtin"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return FileResponse(STATIC / "index.html")
