"""Unit tests: pure functions and single service calls, no HTTP."""
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select

from app import permissions as perm
from app.models import Status, Task, User
from app.routers.extras import BulkIn, RecurrenceIn, TimeLogIn, _fold, _ics_escape
from app.schemas import ReviewIn, StatusChange, TaskCreate, TaskUpdate, to_naive_utc
from app.security import _decode, _encode, SessionInfo, hash_password, validate_password_strength, verify_password
from app.services import recurrence as rec
from app.services import worklog
from app.services.completion import effective_progress
from app.services.tasks import TRANSITIONS, find_mentions, flags


def U(name, email, uid=1):
    return User(id=uid, full_name=name, email=email, role="employee", password_hash="x")


# ------------------------------------------------------------------ recurrence date maths

@pytest.mark.parametrize("d,months,expected", [
    (date(2026, 1, 31), 1, date(2026, 2, 28)),
    (date(2028, 1, 31), 1, date(2028, 2, 29)),       # leap year
    (date(2026, 12, 15), 1, date(2027, 1, 15)),      # year rollover
    (date(2026, 3, 31), 12, date(2027, 3, 31)),
    (date(2026, 5, 31), 1, date(2026, 6, 30)),
    (date(2026, 11, 30), 3, date(2027, 2, 28)),
])
def test_add_months(d, months, expected):
    assert rec.add_months(d, months) == expected


def test_shift_daily_weekly_and_unknown():
    assert rec.shift(date(2026, 12, 21), "daily", 3) == date(2026, 12, 24)
    assert rec.shift(date(2026, 12, 21), "weekly", 2) == date(2027, 1, 4)
    with pytest.raises(ValueError):
        rec.shift(date(2026, 1, 1), "yearly", 1)


def test_describe():
    from app.models import TaskRecurrence
    assert rec.describe(None) is None
    assert rec.describe(TaskRecurrence(frequency="weekly", interval=1, active=True)) == "Every week"
    assert rec.describe(TaskRecurrence(frequency="monthly", interval=3, until=date(2027, 6, 30), active=True)) == "Every 3 months until 2027-06-30"
    assert rec.describe(TaskRecurrence(frequency="daily", interval=1, active=False)) is None


# ------------------------------------------------------------------ mentions parser

PEOPLE = [U("Dr. Prakash S", "prakash.s@aifirst.dsu", 1), U("Priya Sharma", "psharma@example.com", 2),
          U("Priya Nair", "pnair@example.com", 3), U("Rahul Verma", "rahul@example.com", 4)]


@pytest.mark.parametrize("body,expected", [
    ("@Dr. Prakash S please review", [1]),
    ("@prakash s please review", [1]),                     # title dropped, case-insensitive
    ("@Prakash please review", [1]),                       # unique first name
    ("@Priya please review", []),                          # ambiguous first name: nobody
    ("@psharma please review", [2]),                       # e-mail handle
    ("@Priya Sharma and @pnair", [2, 3]),
    ("cc @rahul.", [4]),                                   # trailing punctuation
    ("email rahul@example.com", []),                       # an e-mail address is not a mention
    ("@rahulverma", []),                                   # prefix of a longer word does not match
    ("no mentions here", []),
    ("@", []),
])
def test_find_mentions(body, expected):
    assert sorted(u.id for u in find_mentions(body, PEOPLE)) == expected


# ------------------------------------------------------------------ calendar helpers

def test_ics_escape():
    assert _ics_escape("a;b,c\\d\ne\r\nf") == "a\\;b\\,c\\\\d\\ne\\nf"


@pytest.mark.parametrize("line", ["short", "x" * 75, "x" * 76, "y" * 300, "é" * 100, "SUMMARY:" + "日本語" * 40])
def test_fold_respects_75_octets_and_round_trips(line):
    folded = _fold(line)
    parts = folded.split("\r\n ")
    assert all(len(p.encode()) <= 75 for p in [parts[0]]) and all(len((" " + p).encode()) <= 75 for p in parts[1:])
    assert "".join(parts) == line


# ------------------------------------------------------------------ request models

def test_task_dates_validation():
    with pytest.raises(ValidationError):
        TaskCreate(title="abc", start_date=date(2026, 1, 2), due_date=date(2026, 1, 1))
    assert TaskCreate(title="  abc  ").title == "abc"           # whitespace stripped
    with pytest.raises(ValidationError):
        TaskCreate(title="ab")
    with pytest.raises(ValidationError):
        TaskCreate(title="abc", unknown=1)                      # extra fields forbidden


@pytest.mark.parametrize("model,kwargs", [
    (TaskCreate, {"title": "a\x00bc"}), (TaskUpdate, {"description": "\x00"}), (TimeLogIn, {"hours": 1, "note": "\x00"}),
])
def test_nul_rejected(model, kwargs):
    with pytest.raises(ValidationError, match="NUL"):
        model(**kwargs)


def test_status_change_rejects_review_states():
    for s in ("approved", "submitted", "needs_changes"):
        with pytest.raises(ValidationError):
            StatusChange(status=s)
    assert StatusChange(status="blocked", note="x").status == Status.BLOCKED


def test_review_requires_reason_for_changes():
    with pytest.raises(ValidationError):
        ReviewIn(decision="request_changes", comment=" ")
    assert ReviewIn(decision="approve").comment == ""


def test_bulk_model_rules():
    with pytest.raises(ValidationError):
        BulkIn(task_ids=[1, 1], action="priority", priority="low")
    with pytest.raises(ValidationError):
        BulkIn(task_ids=[1], action="status")
    assert BulkIn(task_ids=[1], action="assign").assignee_id is None   # assign with None = unassign


def test_recurrence_and_timelog_bounds():
    for kw in ({"frequency": "daily", "interval": 0}, {"frequency": "daily", "interval": 13}, {"frequency": "hourly"}):
        with pytest.raises(ValidationError):
            RecurrenceIn(**kw)
    for h in (0, -0.5, 24.01):
        with pytest.raises(ValidationError):
            TimeLogIn(hours=h)
    assert TimeLogIn(hours=24).hours == 24


def test_to_naive_utc():
    aware = datetime(2026, 12, 21, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert to_naive_utc(aware) == datetime(2026, 12, 21, 5, 30)
    assert to_naive_utc(None) is None


# ------------------------------------------------------------------ security primitives

def test_password_hash_roundtrip_and_garbage():
    h = hash_password("Correct-horse1")
    assert verify_password("Correct-horse1", h) and not verify_password("correct-horse1", h)
    for bad in ("", "plain", "bcrypt$1$2$3$4$5", "scrypt$x$y$z$a$b"):
        assert verify_password("anything", bad) is False


@pytest.mark.parametrize("pw", ["short1A", "alllowercase1", "ALLUPPERCASE1", "NoDigitsHere"])
def test_password_strength_rejects(pw):
    with pytest.raises(HTTPException):
        validate_password_strength(pw)


def test_session_token_tamper_and_expiry():
    import time
    info = SessionInfo(user_id=7, session_version=2, sid="abc", expires=int(time.time()) + 60)
    tok = _encode(info)
    assert _decode(tok).user_id == 7
    payload, sig = tok.split(".")
    assert _decode(payload + "." + sig[:-1] + ("A" if sig[-1] != "A" else "B")) is None
    assert _decode("garbage") is None and _decode("a.b.c") is None
    assert _decode(_encode(SessionInfo(7, 2, "abc", int(time.time()) - 1))) is None


# ------------------------------------------------------------------ workflow tables and flags

def test_transition_table_never_reaches_review_states_directly():
    for frm, tos in TRANSITIONS.items():
        assert not tos & {Status.APPROVED, Status.SUBMITTED, Status.NEEDS_CHANGES}, frm


def test_flags():
    today = date(2026, 12, 21)
    t = Task(status="in_progress", intake_status="not_required", due_date=today - timedelta(days=1))
    assert flags(t, today)["overdue"] and not flags(t, today)["due_soon"]
    t.due_date = today + timedelta(days=2)
    assert flags(t, today)["due_soon"]
    t.status = "submitted"
    assert flags(t, today) == {"overdue": False, "due_soon": False, "blocked": False, "awaiting_approval": True}
    t.status, t.due_date, t.intake_status = "in_progress", today - timedelta(days=5), "declined"
    assert not flags(t, today)["overdue"]


@pytest.mark.parametrize("status,manual,done,total,expected", [
    ("approved", 10, 0, 0, (100, "approved")), ("in_progress", 40, 1, 4, (25, "checklist")),
    ("in_progress", 40, 0, 0, (40, "manual")), ("in_progress", 150, 0, 0, (100, "manual")),
    ("in_progress", -5, 0, 0, (0, "manual")), ("in_progress", None, 0, 0, (0, "manual")),
])
def test_effective_progress(status, manual, done, total, expected):
    assert effective_progress(Task(status=status), manual, done, total) == expected


# ------------------------------------------------------------------ services against the test database

def _get(db, email):
    return db.scalar(select(User).where(User.email == email))


def test_worklog_service_rules(db):
    priya, rahul = _get(db, "priya@example.com"), _get(db, "rahul@example.com")
    task = db.scalar(select(Task).where(Task.title == "Security review of file upload endpoint"))
    assert worklog.can_log(db, priya, task) and not worklog.can_log(db, rahul, task)
    e = worklog.add_entry(db, priya, task, 1.333, None, "  trimmed  ")
    assert e.hours == 1.33 and e.note == "trimmed" and task.actual_hours == 1.33
    with pytest.raises(HTTPException) as exc:
        worklog.add_entry(db, rahul, task, 1, None, "")
    assert exc.value.status_code == 403
    worklog.delete_entry(db, priya, task, e.id)
    assert task.actual_hours is None and worklog.total_hours(db, task.id) == 0


def test_recurrence_reassigns_to_nobody_when_assignee_left(db):
    asha, priya = _get(db, "manager@example.com"), _get(db, "priya@example.com")
    task = db.scalar(select(Task).where(Task.title == "Security review of file upload endpoint"))
    rec.set_rule(db, asha, task, "weekly", 1, None)
    priya.is_active = False
    db.commit()
    task.status = Status.APPROVED.value
    nxt = rec.on_approved(db, asha, task)
    db.commit()
    assert nxt.assignee_id is None and nxt.source == "proposed"
    assert rec.on_approved(db, asha, task) is None              # idempotent


def test_visible_tasks_query_matches_can_view(db):
    """The list query and the per-task check must agree for every user and task."""
    users = db.scalars(select(User)).all()
    tasks = db.scalars(select(Task)).all()
    for u in users:
        listed = {t.id for t in db.scalars(perm.visible_tasks_query(db, u))}
        assert listed == {t.id for t in tasks if perm.can_view_task(db, u, t)}, u.email
