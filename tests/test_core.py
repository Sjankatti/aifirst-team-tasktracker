from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import Task, User, utcnow
from app.services.reminders import run_reminders


def task_id(db, title):
    return db.scalar(select(Task.id).where(Task.title == title))


# ------------------------------------------------------------------ auth

def test_login_rejects_bad_password_and_locks_out():
    c = TestClient(app)
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "rahul@example.com", "password": "wrong"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "rahul@example.com", "password": "Employee123!"})
    assert r.status_code == 429


def test_requires_login_and_csrf(manager):
    anon = TestClient(app)
    assert anon.get("/api/tasks").status_code == 401
    token = manager.headers.pop("X-CSRF-Token")
    r = manager.post("/api/tasks", json={"title": "No CSRF"})
    assert r.status_code == 403
    manager.headers["X-CSRF-Token"] = token
    assert manager.post("/api/tasks", json={"title": "With CSRF"}).status_code == 201


def test_logout_invalidates_session(priya):
    assert priya.post("/api/auth/logout").status_code == 200
    assert priya.get("/api/tasks").status_code == 401


def test_security_headers():
    r = TestClient(app).get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"


# ------------------------------------------------------------------ access control

def test_employee_sees_only_own_tasks(priya, db):
    priya_id = db.scalar(select(User.id).where(User.email == "priya@example.com"))
    tasks = priya.get("/api/tasks").json()["tasks"]
    assert tasks and all(t["assignee_id"] == priya_id or t["creator_id"] == priya_id for t in tasks)
    other = task_id(db, "Load test the reports API")  # Rahul's
    assert priya.get(f"/api/tasks/{other}").status_code == 404


def test_manager_cannot_see_other_team(manager, manager2, db):
    neha_task = task_id(db, "Renew facilities contracts")
    assert manager.get(f"/api/tasks/{neha_task}").status_code == 404
    assert manager2.get(f"/api/tasks/{neha_task}").status_code == 200
    assert all(t["id"] != neha_task for t in manager.get("/api/tasks").json()["tasks"])


def test_employee_cannot_assign_or_manage_users(priya, db):
    rahul_id = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    assert priya.post("/api/tasks", json={"title": "Do this Rahul", "assignee_id": rahul_id}).status_code == 403
    assert priya.post("/api/users", json={"email": "x@example.com", "full_name": "X Y", "password": "Abcdefgh12"}).status_code == 403


def test_employee_self_and_proposed_tasks(priya, manager):
    r = priya.post("/api/tasks", json={"title": "Self found task", "mode": "self"}).json()
    assert r["source"] == "self" and r["assignee_name"] == "Priya Sharma"
    r2 = priya.post("/api/tasks", json={"title": "Somebody should do this", "mode": "proposed"}).json()
    assert r2["source"] == "proposed" and r2["assignee_id"] is None
    # visible to manager, who can assign it
    assert manager.get(f"/api/tasks/{r2['id']}").status_code == 200
    users = manager.get("/api/users").json()
    rahul = next(u for u in users["people"] if u["full_name"] == "Rahul Verma")
    a = manager.post(f"/api/tasks/{r2['id']}/assign", json={"assignee_id": rahul["id"]}).json()
    assert a["assignee_name"] == "Rahul Verma" and a["source"] == "assigned"


def test_employee_cannot_edit_core_fields_of_assigned_task(priya, db):
    tid = task_id(db, "Security review of file upload endpoint")
    assert priya.patch(f"/api/tasks/{tid}", json={"due_date": "2030-01-01"}).status_code == 403
    assert priya.patch(f"/api/tasks/{tid}", json={"actual_hours": 2}).status_code == 200


# ------------------------------------------------------------------ workflow

def test_status_rules(priya, db):
    tid = task_id(db, "Document local dev setup for new joiners")
    assert priya.post(f"/api/tasks/{tid}/status", json={"status": "approved"}).status_code == 422
    assert priya.post(f"/api/tasks/{tid}/status", json={"status": "blocked"}).status_code == 422  # note required
    assert priya.post(f"/api/tasks/{tid}/status", json={"status": "blocked", "note": "Waiting on docs access"}).status_code == 200
    r = priya.get(f"/api/tasks/{tid}").json()
    assert r["status"] == "blocked" and any(e["to"] == "Blocked" for e in r["history"])


def test_submit_and_approve_flow(priya, rahul, manager, db):
    tid = task_id(db, "Security review of file upload endpoint")
    assert rahul.post(f"/api/tasks/{tid}/submit", json={}).status_code == 404  # not visible to Rahul
    r = priya.post(f"/api/tasks/{tid}/submit", json={"note": "All checks done", "actual_hours": 4})
    assert r.status_code == 200 and r.json()["status"] == "submitted"
    assert priya.post(f"/api/tasks/{tid}/review", json={"decision": "approve"}).status_code == 403
    assert manager.post(f"/api/tasks/{tid}/review", json={"decision": "request_changes", "comment": ""}).status_code == 422
    r = manager.post(f"/api/tasks/{tid}/review", json={"decision": "approve", "comment": "Great"}).json()
    assert r["status"] == "approved" and r["reviewed_by_name"] == "Asha Rao"
    appr = r["approvals"][-1]
    assert appr["decision"] == "approved" and appr["reviewer"] == "Asha Rao" and appr["decided_at"]
    assert any(e["event_type"] == "approved" for e in r["history"])


def test_manager_cannot_approve_own_task(manager):
    t = manager.post("/api/tasks", json={"title": "My own work", "assignee_id": None}).json()
    me = manager.get("/api/auth/me").json()["user"]["id"]
    manager.post(f"/api/tasks/{t['id']}/assign", json={"assignee_id": me})
    r = manager.post(f"/api/tasks/{t['id']}/submit", json={}).json()
    # Top-level manager: recorded as self-completed (no one above to review), never via the review endpoint
    assert r["status"] == "approved" and "Self-completed" in r["approvals"][-1]["comment"]
    assert manager.post(f"/api/tasks/{t['id']}/review", json={"decision": "approve"}).status_code == 403


def test_employee_submission_waits_for_manager(priya, db):
    t = priya.post("/api/tasks", json={"title": "Self task to submit", "mode": "self"}).json()
    r = priya.post(f"/api/tasks/{t['id']}/submit", json={}).json()
    assert r["status"] == "submitted"


def test_validation_messages(manager):
    r = manager.post("/api/tasks", json={"title": "ab", "start_date": "2030-01-05", "due_date": "2030-01-01"})
    assert r.status_code == 422 and "title" in r.json()["detail"]


# ------------------------------------------------------------------ reminders

def test_reminders_are_not_duplicated(db, priya):
    first = run_reminders(db)
    assert first["overdue"] >= 1
    again = run_reminders(db)
    assert again == {"custom": 0, "due_soon": 0, "overdue": 0}


def test_custom_reminder_fires_once(db, priya):
    tid = task_id(db, "Security review of file upload endpoint")
    when = (utcnow() - timedelta(minutes=1)).isoformat() + "Z"
    assert priya.post("/api/reminders", json={"task_id": tid, "remind_at": when, "note": "check"}).status_code == 201
    assert priya.post("/api/reminders", json={"task_id": tid, "remind_at": when}).status_code == 409
    assert run_reminders(db)["custom"] == 1
    assert run_reminders(db)["custom"] == 0
    notes = priya.get("/api/notifications").json()["notifications"]
    assert sum(1 for n in notes if n["kind"] == "reminder") == 1


# ------------------------------------------------------------------ reports

def test_reports_scope_and_order(manager, priya):
    r = manager.get("/api/reports").json()
    names = [w["name"] for w in r["workload"]]
    assert names == sorted(names, key=str.lower)  # alphabetical, not ranked
    assert r["completed_in_range"]["count"] >= 1 and r["range"]["start"]
    mine = priya.get("/api/reports").json()
    assert [w["name"] for w in mine["workload"]] == ["Priya Sharma"]
    # Drill-down never leaks other people's tasks
    ids = r["completed_in_range"]["task_ids"]
    shown = priya.get("/api/reports/tasks", params=[("ids", i) for i in ids]).json()["tasks"]
    assert all(t["assignee_name"] == "Priya Sharma" for t in shown)


def test_report_date_validation(manager):
    assert manager.get("/api/reports", params={"start": "2026-02-01", "end": "2026-01-01"}).status_code == 422
    assert manager.get("/api/reports/export.csv").status_code == 200
