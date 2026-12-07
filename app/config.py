"""Application settings, read from environment variables (and an optional .env file)."""
from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader (no external dependency). Existing env vars win."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if value[:1] in {'"', "'"}:
            value = value[1:].split(value[0], 1)[0]
        elif value.startswith("#"):
            value = ""
        else:
            value = value.split(" #", 1)[0].split("\t#", 1)[0].strip()
        os.environ.setdefault(key, value)


BASE_DIR = Path(__file__).resolve().parent.parent
_load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _database_url() -> str:
    """Prefer any PostgreSQL URL provided by the host (e.g. Vercel + Neon sets DATABASE_URL / POSTGRES_URL).

    Falls back to SQLite: a temp file on serverless hosts, a local file otherwise.
    """
    candidates = [os.getenv(k, "") for k in ("DATABASE_URL", "POSTGRES_URL", "POSTGRES_PRISMA_URL", "DATABASE_URL_UNPOOLED")]
    for url in candidates:
        if url.startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
            # SQLAlchemy needs an explicit driver; drop params psycopg does not understand
            url = re.sub(r"^postgres(ql)?(\+psycopg)?://", "postgresql+psycopg://", url)
            url = re.sub(r"([?&])(pgbouncer|connection_limit|pool_timeout)=[^&]*&?", r"\1", url).rstrip("?&")
            return url
    if "://" in candidates[0]:  # another explicit SQLAlchemy URL (e.g. sqlite:///...); placeholders are ignored
        return candidates[0]
    if os.getenv("VERCEL"):
        return "sqlite:////tmp/tasktracker.db"
    return f"sqlite:///{BASE_DIR / 'tasktracker.db'}"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    app_name: str = os.getenv("APP_NAME", "TaskTracker")
    env: str = os.getenv("APP_ENV", "development")
    secret_key: str = os.getenv("SECRET_KEY", "")
    database_url: str = field(default_factory=_database_url)
    session_hours: int = _int("SESSION_HOURS", 12)
    cookie_secure: bool = _bool("COOKIE_SECURE", False)
    login_max_attempts: int = _int("LOGIN_MAX_ATTEMPTS", 5)
    login_lockout_minutes: int = _int("LOGIN_LOCKOUT_MINUTES", 15)

    # Reminders / notifications
    reminder_interval_seconds: int = _int("REMINDER_INTERVAL_SECONDS", 60)
    reminder_max_per_user_per_hour: int = _int("REMINDER_MAX_PER_USER_PER_HOUR", 6)
    scheduler_enabled: bool = _bool("SCHEDULER_ENABLED", True)
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = _int("SMTP_PORT", 587)
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_from: str = os.getenv("SMTP_FROM", "tasktracker@example.com")
    smtp_starttls: bool = _bool("SMTP_STARTTLS", True)
    webhook_url: str = os.getenv("NOTIFY_WEBHOOK_URL", "")  # e.g. Slack/Teams incoming webhook

    # LLM
    llm_provider: str = os.getenv("LLM_PROVIDER", "none").lower()  # none | openai | anthropic | ollama
    llm_model: str = os.getenv("LLM_MODEL", "")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_base_url: str = os.getenv("LLM_BASE_URL", "")
    llm_timeout_seconds: int = _int("LLM_TIMEOUT_SECONDS", 30)
    llm_max_tool_steps: int = _int("LLM_MAX_TOOL_STEPS", 6)
    llm_max_output_tokens: int = _int("LLM_MAX_OUTPUT_TOKENS", 1200)
    ai_rate_limit_per_hour: int = _int("AI_RATE_LIMIT_PER_HOUR", 60)

    seed_demo_data: bool = _bool("SEED_DEMO_DATA", False)  # false: load the AI FIRST Team roster
    # Serverless hosts (e.g. Vercel) cannot run a background loop: run the reminder engine
    # opportunistically on incoming requests instead (at most once per interval).
    reminders_on_request: bool = _bool("REMINDERS_ON_REQUEST", False)

    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.env == "production" and self.secret_key.startswith("change-me"):
            raise RuntimeError("Set a real SECRET_KEY in production")
        if not self.secret_key:
            if self.env == "production":
                raise RuntimeError("SECRET_KEY must be set in production")
            # Ephemeral key for development: sessions reset on restart.
            self.secret_key = secrets.token_urlsafe(48)

    @property
    def llm_enabled(self) -> bool:
        if self.llm_provider == "none":
            return False
        if self.llm_provider == "ollama":
            return True
        return bool(self.llm_api_key)

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host)


settings = Settings()
