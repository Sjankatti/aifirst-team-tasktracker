import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ.update({
    # Set TEST_DATABASE_URL to run the suite against PostgreSQL instead of a temp SQLite file
    "DATABASE_URL": os.getenv("TEST_DATABASE_URL", f"sqlite:///{Path(_tmp) / 'test.db'}"),
    "SCHEDULER_ENABLED": "false",
    "SEED_DEMO_DATA": "true",
    "LLM_PROVIDER": "none",
    "SECRET_KEY": "test-secret-key",
    "REMINDER_MAX_PER_USER_PER_HOUR": "50",
})
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.ai.llm import set_provider_override  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed(db)
    set_provider_override(None)
    yield
    set_provider_override(None)


def _client(email: str, password: str) -> TestClient:
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return c


@pytest.fixture
def manager():
    return _client("manager@example.com", "Manager123!")


@pytest.fixture
def manager2():
    return _client("manager2@example.com", "Manager123!")


@pytest.fixture
def priya():
    return _client("priya@example.com", "Employee123!")


@pytest.fixture
def rahul():
    return _client("rahul@example.com", "Employee123!")


@pytest.fixture
def db():
    with SessionLocal() as s:
        yield s
