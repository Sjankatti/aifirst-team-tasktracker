"""Initial data for the AI FIRST Team, Dayananda Sagar University.

Loaded once, into an empty database, when SEED_DEMO_DATA is false (the default).
* Dr. Prakash S is the manager; every team lead, team member and intern reports to him.
* Each person has their own temporary password (only its scrypt hash is stored in team_roster.json)
  and must choose a new password at first sign-in.
* Everyone except the manager gets the default task "Complete certificates", which needs evidence
  (the certificate file or a link) before it can be submitted.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from .models import STATUS_LABELS, Priority, Role, Status, Task, TaskCompletion, TaskEvent, User
from .services.audit import audit

ROSTER_FILE = Path(__file__).with_name("team_roster.json")
DEFAULT_TASK_TITLE = "Complete certificates"
DEFAULT_TASK_DESCRIPTION = (
    "Complete the certification courses assigned to you. When each certificate is issued, add a progress note "
    "with the course name, certificate ID or link and completion date. When all are done, submit this task for approval."
)
DEFAULT_TASK_DAYS = 30


def load_roster() -> list[dict]:
    return json.loads(ROSTER_FILE.read_text(encoding="utf-8"))


def seed_team(db: Session, today: date | None = None) -> User:
    roster = load_roster()
    managers = [r for r in roster if r["role"] == Role.MANAGER.value]
    assert len(managers) == 1, "team_roster.json must contain exactly one manager"
    m = managers[0]
    manager = User(email=m["email"], full_name=m["name"], role=Role.MANAGER.value, job_title=m["title"],
                   password_hash=m["password_hash"], must_change_password=True)
    db.add(manager)
    db.flush()
    people = []
    for r in roster:
        if r is m:
            continue
        u = User(email=r["email"], full_name=r["name"], role=Role.EMPLOYEE.value, job_title=r["title"],
                 password_hash=r["password_hash"], manager_id=manager.id, must_change_password=True)
        db.add(u)
        people.append(u)
    db.flush()
    due = (today or date.today()) + timedelta(days=DEFAULT_TASK_DAYS)
    for u in people:
        t = Task(title=DEFAULT_TASK_TITLE, description=DEFAULT_TASK_DESCRIPTION, priority=Priority.MEDIUM.value,
                 category="Certification", due_date=due, assignee_id=u.id, creator_id=manager.id,
                 source="assigned", status=Status.NOT_STARTED.value)
        db.add(t)
        db.flush()
        db.add(TaskEvent(task_id=t.id, actor_id=manager.id, event_type="created",
                         to_value=STATUS_LABELS[Status.NOT_STARTED], note="source=assigned"))
        db.add(TaskEvent(task_id=t.id, actor_id=manager.id, event_type="assigned", to_value=u.full_name))
        db.add(TaskCompletion(task_id=t.id, progress_pct=0, evidence_required=True, updated_by_id=manager.id))
    audit(db, manager.id, "team.seed", details={"people": len(people), "default_task": DEFAULT_TASK_TITLE})
    db.commit()  # one transaction: the team is loaded completely or not at all
    return manager
