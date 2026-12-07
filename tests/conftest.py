import os
import sys
from pathlib import Path

os.environ.update({
    # Set TEST_MONGODB_URI to run the suite against a real MongoDB instead of the in-memory mock
    "MONGODB_URI": os.getenv("TEST_MONGODB_URI", "mongomock://"),
    "MONGODB_DB": "tasktracker_test",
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
from app.db import SessionLocal, drop_all, init_db  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    drop_all()
    init_db()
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
