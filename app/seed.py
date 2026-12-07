"""Demo data for development. Run: python -m app.seed  (use --reset to wipe first)."""
from __future__ import annotations

import random
import sys
from datetime import date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .db import Base, SessionLocal, engine, init_db
from .models import Approval, Notification, Role, Task, TaskComment, TaskEvent, User, utcnow
from .schemas import AssignIn, CommentIn, ReviewIn, StatusChange, SubmitIn, TaskCreate
from .security import hash_password
from .services import tasks as svc

DEMO_PASSWORDS = {"manager": "Manager123!", "employee": "Employee123!"}


def _user(db, email, name, role, title, manager=None):
    u = User(email=email, full_name=name, role=role.value, job_title=title,
             password_hash=hash_password(DEMO_PASSWORDS[role.value]), manager_id=manager.id if manager else None)
    db.add(u)
    db.flush()
    return u


def _backdate(db: Session, task: Task, created: datetime, completed: datetime | None = None, submitted: datetime | None = None):
    db.execute(update(Task).where(Task.id == task.id).values(created_at=created, updated_at=completed or submitted or created,
                                                              completed_at=completed, submitted_at=submitted))
    events = db.scalars(select(TaskEvent).where(TaskEvent.task_id == task.id).order_by(TaskEvent.id)).all()
    end = completed or submitted or created + timedelta(days=1)
    span = max((end - created).total_seconds(), 3600)
    for i, ev in enumerate(events):
        ev.created_at = created + timedelta(seconds=span * i / max(1, len(events)))
    for c in db.scalars(select(TaskComment).where(TaskComment.task_id == task.id)):
        c.created_at = created + timedelta(seconds=span * 0.6)
    for a in db.scalars(select(Approval).where(Approval.task_id == task.id)):
        a.submitted_at = submitted or end
        if a.decided_at:
            a.decided_at = completed or end
    db.commit()


def seed(db: Session) -> None:
    rnd = random.Random(42)
    today = date.today()
    now = utcnow()
    asha = _user(db, "manager@example.com", "Asha Rao", Role.MANAGER, "Engineering Manager")
    priya = _user(db, "priya@example.com", "Priya Sharma", Role.EMPLOYEE, "Software Engineer", asha)
    rahul = _user(db, "rahul@example.com", "Rahul Verma", Role.EMPLOYEE, "QA Analyst", asha)
    meera = _user(db, "meera@example.com", "Meera Nair", Role.EMPLOYEE, "Data Analyst", asha)
    arjun = _user(db, "arjun@example.com", "Arjun Patel", Role.EMPLOYEE, "UX Designer", asha)
    vikram = _user(db, "manager2@example.com", "Vikram Iyer", Role.MANAGER, "Operations Manager")
    neha = _user(db, "neha@example.com", "Neha Gupta", Role.EMPLOYEE, "Operations Associate", vikram)
    db.commit()

    def mk(actor, title, assignee, *, prio="medium", cat="Development", est=None, due=None, desc="", mode="auto"):
        return svc.create_task(db, actor, TaskCreate(title=title, description=desc, priority=prio, category=cat,
                                                      estimated_hours=est, due_date=due, assignee_id=assignee.id if assignee else None,
                                                      mode=mode))

    # --- Completed history over the last ~8 weeks (for reports) --------------------------
    history = [
        (priya, "Implement login rate limiting", "Development", 6, 7), (priya, "Fix CSV export encoding bug", "Development", 3, 2.5),
        (priya, "Refactor notification service", "Development", 10, 14), (rahul, "Regression test plan for v2.3", "QA", 8, 9),
        (rahul, "Automate smoke tests for checkout", "QA", 12, 11), (rahul, "Verify accessibility fixes", "QA", 4, 6),
        (meera, "Monthly KPI dashboard refresh", "Reporting", 5, 4), (meera, "Clean customer churn dataset", "Data", 8, 12),
        (meera, "Quarterly usage report", "Reporting", 10, 9), (arjun, "Onboarding flow wireframes", "Design", 8, 7),
        (arjun, "Design system colour tokens", "Design", 6, 8), (arjun, "Usability test synthesis", "Research", 5, 5),
        (priya, "API pagination for task list", "Development", 5, 6), (meera, "A/B test analysis: pricing page", "Data", 6, 5),
    ]
    for i, (who, title, cat, est, act) in enumerate(history):
        created = now - timedelta(days=56 - i * 3.5)
        due_d = (created + timedelta(days=rnd.choice([3, 4, 5, 7]))).date()
        t = mk(asha, title, who, cat=cat, est=est, due=due_d, prio=rnd.choice(["medium", "high", "low"]))
        svc.change_status(db, who, t, StatusChange(status="in_progress"))
        if i % 4 == 1:
            svc.change_status(db, who, t, StatusChange(status="blocked", note=rnd.choice([
                "Waiting for staging environment access from IT", "Waiting on vendor API credentials",
                "Waiting for staging access — ticket still open", "Need sign-off on requirements from product"])))
            svc.change_status(db, who, t, StatusChange(status="in_progress", note="Unblocked, resuming."))
        svc.submit(db, who, t, SubmitIn(note="Done — see linked notes.", actual_hours=act))
        svc.review(db, asha, t, ReviewIn(decision="approve", comment="Thanks, looks good."))
        finished = created + timedelta(days=rnd.choice([2, 3, 4, 6, 8]))
        _backdate(db, t, created, completed=finished, submitted=finished - timedelta(hours=5))

    # --- Current work ---------------------------------------------------------------
    t = mk(asha, "Migrate reminder jobs to new scheduler", priya, prio="high", est=8, due=today - timedelta(days=2),
           desc="Move cron-based reminders to the in-app scheduler and remove the legacy job.")
    svc.change_status(db, priya, t, StatusChange(status="in_progress"))
    svc.add_comment(db, priya, t, CommentIn(body="About 60% done; legacy job removal pending.", kind="progress"))
    _backdate(db, t, now - timedelta(days=8))

    t = mk(asha, "Security review of file upload endpoint", priya, prio="urgent", cat="Security", est=5, due=today)
    svc.change_status(db, priya, t, StatusChange(status="in_progress"))
    _backdate(db, t, now - timedelta(days=3))

    t = mk(asha, "Load test the reports API", rahul, prio="high", cat="QA", est=6, due=today + timedelta(days=1))
    svc.change_status(db, rahul, t, StatusChange(status="blocked", note="Waiting for staging environment access from IT"))
    _backdate(db, t, now - timedelta(days=4))

    t = mk(asha, "Write test cases for approval workflow", rahul, cat="QA", est=4, due=today + timedelta(days=3))
    _backdate(db, t, now - timedelta(days=1))

    t = mk(asha, "Build weekly team trends chart", meera, cat="Reporting", est=6, due=today + timedelta(days=2),
           desc="Line chart of created vs completed per week with filters.")
    svc.change_status(db, meera, t, StatusChange(status="in_progress"))
    svc.submit(db, meera, t, SubmitIn(note="Chart done with filters for date range and person. Screenshots in the PR.", actual_hours=7))
    _backdate(db, t, now - timedelta(days=5), submitted=now - timedelta(hours=20))

    t = mk(asha, "Investigate data gaps in March export", meera, cat="Data", est=3, due=today - timedelta(days=1))
    svc.change_status(db, meera, t, StatusChange(status="blocked", note="Waiting on vendor API credentials for the export"))
    _backdate(db, t, now - timedelta(days=6))

    t = mk(asha, "Redesign task detail page", arjun, prio="high", cat="Design", est=10, due=today + timedelta(days=4),
           desc="Improve hierarchy of status, history and comments; must meet WCAG 2.2 AA.")
    svc.change_status(db, arjun, t, StatusChange(status="in_progress"))
    svc.submit(db, arjun, t, SubmitIn(note="First version ready for review.", actual_hours=9))
    svc.review(db, asha, t, ReviewIn(decision="request_changes", comment="Please check colour contrast on status chips and add keyboard focus styles."))
    _backdate(db, t, now - timedelta(days=7), submitted=now - timedelta(days=2))

    t = mk(asha, "Prepare quarterly planning slides", arjun, cat="Reporting", est=4, due=today + timedelta(days=9))
    _backdate(db, t, now - timedelta(hours=10))

    # Employee-identified and proposed work
    t = mk(priya, "Document local dev setup for new joiners", priya, cat="Documentation", est=3,
           due=today + timedelta(days=5), mode="self")
    _backdate(db, t, now - timedelta(days=1))
    t = mk(rahul, "Set up flaky-test dashboard", None, cat="QA", est=6, mode="proposed",
           desc="We keep losing time to flaky tests; a dashboard would help spot them. Needs an owner.")
    _backdate(db, t, now - timedelta(hours=30))

    # Other team (to demonstrate isolation)
    t = mk(vikram, "Renew facilities contracts", neha, cat="Admin", est=5, due=today + timedelta(days=6))
    _backdate(db, t, now - timedelta(days=2))

    # Start with a clean notification inbox for the demo
    db.query(Notification).delete()
    db.commit()


def main() -> None:
    if "--reset" in sys.argv:
        Base.metadata.drop_all(engine)
    init_db()
    with SessionLocal() as db:
        if db.scalar(select(User.id).limit(1)):
            print("Database already has users; use --reset to recreate demo data.")
            return
        seed(db)
    print("Demo data created. Sign in as manager@example.com / Manager123! or priya@example.com / Employee123!")


if __name__ == "__main__":
    main()
