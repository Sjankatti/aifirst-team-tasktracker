import json

from sqlalchemy import select

from app.db import Base, SessionLocal, engine
from app.models import Task, User
from app.security import verify_password
from app.team_seed import DEFAULT_TASK_TITLE, load_roster, seed_team


def _fresh_team():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_team(db)


def test_ai_first_team_roster_loaded():
    _fresh_team()
    with SessionLocal() as db:
        users = db.scalars(select(User)).all()
        assert len(users) == 27
        assert not any("example.com" in u.email for u in users)          # no demo accounts
        mgr = db.scalar(select(User).where(User.role == "manager"))
        assert mgr.full_name == "Dr. Prakash S"
        staff = [u for u in users if u.id != mgr.id]
        assert all(u.manager_id == mgr.id and u.must_change_password for u in staff)
        titles = sorted({u.job_title for u in staff})
        assert titles == ["Intern", "Team Lead", "Team Member"]
        assert sum(u.job_title == "Team Lead" for u in staff) == 5
        assert sum(u.job_title == "Intern" for u in staff) == 9
        tasks = db.scalars(select(Task)).all()
        assert len(tasks) == len(users) == 27                             # everyone, the manager included
        assert {t.assignee_id for t in tasks} == {u.id for u in users}
        assert all(t.title == DEFAULT_TASK_TITLE and t.status == "not_started" and t.due_date for t in tasks)


def test_roster_stores_only_password_hashes():
    for r in load_roster():
        assert r["password_hash"].startswith("scrypt$")
        assert "password" not in {k for k in r if k != "password_hash"}
        assert not verify_password("Employee123!", r["password_hash"])


def test_manager_can_correct_an_employee_email(manager, db):
    rahul = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    r = manager.patch(f"/api/users/{rahul}", json={"email": "Rahul.Verma@DSU.edu.in"})
    assert r.status_code == 200 and r.json()["email"] == "rahul.verma@dsu.edu.in"
    assert manager.patch(f"/api/users/{rahul}", json={"email": "priya@example.com"}).status_code == 409
