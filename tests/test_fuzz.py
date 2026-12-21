"""Fuzz tests.

1. API fuzzing (schemathesis): every endpoint in the OpenAPI schema gets generated valid and invalid inputs,
   signed in as a manager and as an employee. No request may cause a server error (5xx).
2. Property-based tests (hypothesis) for parsers and date maths.
3. Stateful fuzzing: random sequences of workflow actions; the workflow invariants must hold after every step.

Examples per endpoint default to 30; raise with FUZZ_EXAMPLES=200 for a deeper run.
"""
import os
import uuid
from datetime import date, timedelta

import pytest
import schemathesis
from fastapi import HTTPException
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, Phase, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule
from pydantic import ValidationError
from schemathesis.checks import not_a_server_error
from sqlalchemy import func, select

from app.db import SessionLocal
from app.main import app
from app.models import Approval, Status, Task, TaskRecurrence, TaskTimeLog, User
from app.routers.extras import _fold
from app.schemas import AssignIn, ReviewIn, StatusChange, SubmitIn, TaskCreate
from app.services import recurrence as rec
from app.services import tasks as svc
from app.services import worklog
from app.services.tasks import find_mentions

pytestmark = pytest.mark.fuzz
EXAMPLES = int(os.getenv("FUZZ_EXAMPLES", "30"))

# ------------------------------------------------------------------ 1. API fuzzing

schema = schemathesis.openapi.from_asgi("/openapi.json", app).exclude(
    path=["/api/auth/logout"],   # would end the fuzzing session itself
)
_SESSIONS: dict[str, tuple[dict, dict]] = {}


def _session(email: str, password: str) -> tuple[dict, dict]:
    """Sign in once; the token stays valid across the per-test database reset (same ids, same key)."""
    if email not in _SESSIONS:
        c = TestClient(app)
        r = c.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        _SESSIONS[email] = ({"tt_session": c.cookies.get("tt_session")}, {"X-CSRF-Token": r.json()["csrf_token"]})
    return _SESSIONS[email]


FUZZ_SETTINGS = settings(max_examples=EXAMPLES, deadline=None, suppress_health_check=list(HealthCheck),
                         phases=[Phase.explicit, Phase.generate], derandomize=True)


@schema.parametrize()
@FUZZ_SETTINGS
def test_api_fuzz_as_manager(case):
    cookies, headers = _session("manager@example.com", "Manager123!")
    case.call_and_validate(cookies=cookies, headers=headers, checks=[not_a_server_error])


@schema.parametrize()
@FUZZ_SETTINGS
def test_api_fuzz_as_employee(case):
    cookies, headers = _session("priya@example.com", "Employee123!")
    case.call_and_validate(cookies=cookies, headers=headers, checks=[not_a_server_error])


@schema.parametrize()
@settings(max_examples=max(5, EXAMPLES // 3), deadline=None, suppress_health_check=list(HealthCheck),
          phases=[Phase.explicit, Phase.generate], derandomize=True)
def test_api_fuzz_anonymous_never_succeeds(case):
    """Without a session every endpoint except login and health must refuse. 400 is a body that is not even
    valid JSON, rejected before authentication; it reveals nothing."""
    r = case.call()
    assert r.status_code < 500
    public = {"/api/auth/login", "/api/health", "/api/auth/me"}
    if case.path not in public and case.path != "/{path}":
        assert r.status_code in {400, 401, 403, 404, 405, 422}, (case.method, case.path, r.status_code)


# ------------------------------------------------------------------ 2. properties

NAMES = st.lists(st.tuples(st.text(min_size=1, max_size=30), st.from_regex(r"[a-z0-9._]{1,20}", fullmatch=True)),
                 min_size=0, max_size=6)


@given(body=st.text(max_size=500), people=NAMES)
@settings(max_examples=300, deadline=None)
def test_mentions_never_crash_and_only_return_candidates(body, people):
    users = [User(id=i + 1, full_name=n, email=f"{e}@x.org", role="employee", password_hash="") for i, (n, e) in enumerate(people)]
    found = find_mentions(body, users)
    assert all(u in users for u in found) and len({id(u) for u in found}) == len(found)
    if "@" not in body:
        assert found == []


@given(st.text(max_size=400))
@settings(max_examples=300, deadline=None)
def test_ics_fold_round_trips_and_limits_octets(line):
    line = line.replace("\r", "").replace("\n", "")
    parts = _fold(line).split("\r\n ")
    assert "".join(parts) == line
    assert len(parts[0].encode()) <= 75 and all(len(p.encode()) <= 74 for p in parts[1:])


@given(d=st.dates(min_value=date(1990, 1, 1), max_value=date(2200, 12, 31)), n=st.integers(1, 12),
       freq=st.sampled_from(["daily", "weekly", "monthly"]))
def test_recurrence_shift_moves_forward(d, n, freq):
    nxt = rec.shift(d, freq, n)
    assert nxt > d
    if freq == "monthly":
        assert nxt.day <= d.day and (nxt.year * 12 + nxt.month) - (d.year * 12 + d.month) == n


@given(q=st.text(max_size=100))
@settings(max_examples=60, deadline=None, suppress_health_check=list(HealthCheck))
def test_search_accepts_any_text(manager, q):
    r = manager.get("/api/tasks", params={"q": q})
    assert r.status_code in (200, 422)
    if r.status_code == 200 and q.strip() and "\x00" not in q:
        assert all(q.lower() in (t["title"] + " " + t["description"]).lower() for t in r.json()["tasks"])


# ------------------------------------------------------------------ 3. stateful workflow fuzzing

class WorkflowMachine(RuleBasedStateMachine):
    """Drives one task through random actions by random people. Rejections (HTTP 4xx) are fine; anything else,
    or a broken invariant, is a bug."""

    @initialize()
    def setup(self):
        self.db = SessionLocal()
        q = lambda e: self.db.scalar(select(User).where(User.email == e))  # noqa: E731
        self.mgr, self.priya, self.rahul = q("manager@example.com"), q("priya@example.com"), q("rahul@example.com")
        self.outsider = q("manager2@example.com")
        self.people = [self.mgr, self.priya, self.rahul, self.outsider]
        self.title = f"Fuzzed workflow task {uuid.uuid4().hex[:12]}"   # unique: runs share one database
        self.task = svc.create_task(self.db, self.mgr, TaskCreate(title=self.title, assignee_id=self.priya.id,
                                                                    due_date=date.today() + timedelta(days=3), estimated_hours=4))

    def teardown(self):
        self.db.close()

    def _try(self, fn, *a):
        try:
            fn(*a)
        except HTTPException as e:
            assert 400 <= e.status_code < 500, e.detail
            self.db.rollback()
        except ValidationError:
            self.db.rollback()
        self.db.refresh(self.task)

    @rule(who=st.integers(0, 3), status=st.sampled_from(["not_started", "in_progress", "blocked"]), note=st.sampled_from(["", "waiting on IT"]))
    def change_status(self, who, status, note):
        self._try(lambda: svc.change_status(self.db, self.people[who], self.task, StatusChange(status=status, note=note)))

    @rule(who=st.integers(0, 3))
    def submit(self, who):
        self._try(lambda: svc.submit(self.db, self.people[who], self.task, SubmitIn(note="done")))

    @rule(who=st.integers(0, 3), approve=st.booleans())
    def review(self, who, approve):
        data = ReviewIn(decision="approve" if approve else "request_changes", comment="please fix")
        self._try(lambda: svc.review(self.db, self.people[who], self.task, data))

    @rule(who=st.integers(0, 3), to=st.sampled_from([None, 0, 1, 2, 3]))
    def assign(self, who, to):
        self._try(lambda: svc.assign(self.db, self.people[who], self.task,
                                     AssignIn(assignee_id=None if to is None else self.people[to].id)))

    @rule(who=st.integers(0, 3), hours=st.floats(0.25, 8, allow_nan=False))
    def log_time(self, who, hours):
        self._try(lambda: worklog.add_entry(self.db, self.people[who], self.task, hours, None, ""))

    @rule(who=st.integers(0, 3))
    def delete_time(self, who):
        e = self.db.scalar(select(TaskTimeLog).where(TaskTimeLog.task_id == self.task.id))
        if e:
            self._try(lambda: worklog.delete_entry(self.db, self.people[who], self.task, e.id))

    @rule(who=st.integers(0, 3), freq=st.sampled_from(["daily", "weekly", "monthly"]))
    def set_repeat(self, who, freq):
        self._try(lambda: rec.set_rule(self.db, self.people[who], self.task, freq, 1, None))

    # ---- invariants
    @invariant()
    def status_is_valid_and_consistent(self):
        if not hasattr(self, "task"):
            return
        t = self.task
        assert t.status in {s.value for s in Status}
        if t.status == Status.APPROVED.value:
            assert t.completed_at is not None and t.reviewed_by_id is not None
        pending = self.db.scalar(select(func.count(Approval.id)).where(Approval.task_id == t.id, Approval.decision == "pending"))
        assert pending == (1 if t.status == Status.SUBMITTED.value else 0)

    @invariant()
    def nobody_reviews_their_own_work(self):
        if not hasattr(self, "task"):
            return
        for a in self.db.scalars(select(Approval).where(Approval.task_id == self.task.id, Approval.decision == "approved")):
            # Only a top-level manager with nobody above may self-complete
            if a.reviewer_id == a.submitted_by_id:
                assert self.db.get(User, a.reviewer_id).manager_id is None

    @invariant()
    def at_most_one_next_occurrence(self):
        if not hasattr(self, "task"):
            return
        rule_ = self.db.get(TaskRecurrence, self.task.id)
        copies = self.db.scalar(select(func.count(Task.id)).where(Task.title == self.title))
        assert copies <= 2 and (copies == 2) == bool(rule_ and rule_.next_task_id)

    @invariant()
    def outsider_never_changed_anything(self):
        if not hasattr(self, "task"):
            return
        from app.models import TaskEvent
        assert not self.db.scalar(select(TaskEvent.id).where(TaskEvent.task_id == self.task.id, TaskEvent.actor_id == self.outsider.id))


WorkflowMachine.TestCase.settings = settings(max_examples=max(15, EXAMPLES), stateful_step_count=25, deadline=None,
                                             suppress_health_check=list(HealthCheck))
test_workflow_state_machine = WorkflowMachine.TestCase
