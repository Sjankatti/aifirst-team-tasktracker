from __future__ import annotations

import asyncio
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from .config import BASE_DIR, settings
from .db import DuplicateKeyError, SessionLocal, get_database, init_db
from .models import User
from .routers import ai, audit, auth, reminders, reports, tasks, users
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
        if settings.mongodb_uri.startswith("mongomock://"):
            log.warning("MONGODB_URI is not set: using an in-memory database (data is lost on restart "
                        "and is NOT shared between server instances).")
        init_db()
        if settings.seed_demo_data:
            _seed_once()
        _initialized = True


def _seed_once() -> None:
    """Seed demo data exactly once, even when several serverless instances start together."""
    mdb = get_database()
    with SessionLocal() as db:
        if db.count(User):
            return
        try:  # whoever inserts the lock document seeds; the others wait for it to finish
            mdb["locks"].insert_one({"_id": "seed", "at": time.time()})
        except DuplicateKeyError:
            lock = mdb["locks"].find_one({"_id": "seed"}) or {}
            if time.time() - lock.get("at", 0) > 120:  # stale lock from a crashed instance
                mdb["locks"].delete_one({"_id": "seed"})
                return _seed_once()
            for _ in range(60):
                if db.count(User) >= 7 and mdb["locks"].find_one({"_id": "seed", "done": True}):
                    return
                time.sleep(0.5)
            return
        from .seed import seed
        seed(db)
        mdb["locks"].update_one({"_id": "seed"}, {"$set": {"done": True}})
        log.info("Seeded demo data (SEED_DEMO_DATA=true)")


@asynccontextmanager
async def lifespan(app: FastAPI):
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


@app.exception_handler(DuplicateKeyError)
async def _duplicate(_request: Request, _exc: DuplicateKeyError):
    return JSONResponse({"detail": "That record already exists (for example, the email is already in use)."}, status_code=409)


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        field = ".".join(str(x) for x in e.get("loc", []) if x not in ("body", "query"))
        msg = str(e.get("msg", "Invalid value")).removeprefix("Value error, ")
        msgs.append(f"{field}: {msg}" if field else msg)
    return JSONResponse(status_code=422, content={"detail": "; ".join(msgs[:6]), "errors": msgs})


for r in (auth.router, users.router, tasks.router, reminders.router, reports.router, ai.router, audit.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    get_database().command("ping")
    return {"ok": True, "database": "in-memory (not persistent)" if settings.mongodb_uri.startswith("mongomock://") else "mongodb",
            "llm": settings.llm_provider if settings.llm_enabled else "builtin"}


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return FileResponse(STATIC / "index.html")
