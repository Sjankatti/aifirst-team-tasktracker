from fastapi.testclient import TestClient

from app.main import app
from app.models import Task, User


def _login(email, pw):
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": email, "password": pw})
    return c, r


def test_employee_and_manager_can_change_password():
    for email, old in (("priya@example.com", "Employee123!"), ("manager@example.com", "Manager123!")):
        c, r = _login(email, old)
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
        other, r2 = _login(email, old)  # a second device
        assert c.post("/api/auth/password", json={"current_password": "wrong", "new_password": "NewPassw0rd!"}).status_code == 400
        assert c.post("/api/auth/password", json={"current_password": old, "new_password": old}).status_code == 422
        res = c.post("/api/auth/password", json={"current_password": old, "new_password": "NewPassw0rd!"})
        assert res.status_code == 200
        c.headers["X-CSRF-Token"] = res.json()["csrf_token"]
        assert c.get("/api/auth/me").status_code == 200           # this device stays signed in
        assert other.get("/api/auth/me").status_code == 401       # other sessions revoked
        assert _login(email, old)[1].status_code == 401
        assert _login(email, "NewPassw0rd!")[1].status_code == 200


def test_manager_resets_team_member_password(manager, priya, db):
    rahul = db.find_one(User, {"email": "rahul@example.com"}).id
    neha = db.find_one(User, {"email": "neha@example.com"}).id
    assert priya.post(f"/api/users/{rahul}/reset-password", json={"temporary_password": "TempPass123"}).status_code == 403
    assert manager.post(f"/api/users/{neha}/reset-password", json={"temporary_password": "TempPass123"}).status_code == 404
    assert manager.post(f"/api/users/{rahul}/reset-password", json={"temporary_password": "TempPass123"}).status_code == 200
    c, r = _login("rahul@example.com", "TempPass123")
    assert r.status_code == 200 and r.json()["user"]["must_change_password"] is True
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    res = c.post("/api/auth/password", json={"current_password": "TempPass123", "new_password": "MyOwnPass99"})
    assert res.json()["user"]["must_change_password"] is False


def test_tampered_session_cookie_rejected(priya):
    tok = priya.cookies.get("tt_session")
    payload, sig = tok.split(".")
    priya.cookies.set("tt_session", payload + "." + sig[::-1])
    assert priya.get("/api/tasks").status_code == 401


def test_employee_tasks_need_manager_acceptance(priya, manager, rahul, db):
    t = priya.post("/api/tasks", json={"title": "Write onboarding checklist", "mode": "self"}).json()
    assert t["intake_status"] == "pending"
    appr = manager.get("/api/tasks/approvals").json()
    assert any(x["id"] == t["id"] for x in appr["intake_pending"])
    assert manager.get("/api/tasks/daily?team=true").json()["intake_queue"]
    # employees cannot accept their own (or others') tasks
    assert priya.post(f"/api/tasks/{t['id']}/intake", json={"decision": "accept"}).status_code == 403
    r = manager.post(f"/api/tasks/{t['id']}/intake", json={"decision": "accept", "comment": "Good idea"}).json()
    assert r["intake_status"] == "accepted" and r["intake_reviewed_by_name"] == "Asha Rao"
    assert any(e["event_type"] == "task_accepted" for e in r["history"])
    assert manager.post(f"/api/tasks/{t['id']}/intake", json={"decision": "accept"}).status_code == 409


def test_declined_task_is_closed(priya, manager):
    t = priya.post("/api/tasks", json={"title": "Reorganise shared drive", "mode": "self"}).json()
    assert manager.post(f"/api/tasks/{t['id']}/intake", json={"decision": "decline"}).status_code == 422  # reason needed
    r = manager.post(f"/api/tasks/{t['id']}/intake", json={"decision": "decline", "comment": "Not a priority this quarter"}).json()
    assert r["intake_status"] == "declined" and r["can"]["transitions"] == []
    assert priya.post(f"/api/tasks/{t['id']}/status", json={"status": "in_progress"}).status_code == 409
    daily = priya.get("/api/tasks/daily").json()["sections"]
    assert all(x["id"] != t["id"] for sec in daily.values() for x in sec)


def test_proposed_task_accept_assigns_owner(manager, db):
    t = db.find_one(Task, {"title": "Set up flaky-test dashboard"})
    rahul = db.find_one(User, {"email": "rahul@example.com"}).id
    assert t.intake_status == "pending" and t.assignee_id is None
    r = manager.post(f"/api/tasks/{t.id}/intake", json={"decision": "accept", "assignee_id": rahul}).json()
    assert r["assignee_name"] == "Rahul Verma" and r["source"] == "assigned"


def test_employee_submitted_self_task_reaches_manager(priya, manager):
    t = priya.post("/api/tasks", json={"title": "Fix flaky login test", "mode": "self"}).json()
    priya.post(f"/api/tasks/{t['id']}/submit", json={"note": "done"})
    assert any(x["id"] == t["id"] for x in manager.get("/api/tasks/approvals").json()["pending"])
    assert manager.post(f"/api/tasks/{t['id']}/review", json={"decision": "approve"}).json()["status"] == "approved"


def test_manager_creates_employee_who_can_sign_in(manager, db):
    r = manager.post("/api/users", json={"email": "Asha@Example.com", "full_name": "Asha Rao", "job_title": "Analyst",
                                         "password": "Welcome123!", "role": "employee"})
    assert r.status_code == 201, r.text
    assert manager.post("/api/users", json={"email": "asha@example.com", "full_name": "Dup", "password": "Welcome123!",
                                            "role": "employee"}).status_code == 409
    c, login = _login("asha@example.com", "Welcome123!")
    assert login.status_code == 200 and login.json()["user"]["must_change_password"] is True
    c.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert c.post("/api/auth/password", json={"current_password": "Welcome123!", "new_password": "MyOwnPass9!"}).status_code == 200
    stored = db.find_one(User, {"email": "asha@example.com"})
    assert stored.manager_id == db.find_one(User, {"email": "manager@example.com"}).id and not stored.must_change_password
    # an employee cannot create accounts
    emp, lr = _login("priya@example.com", "Employee123!")
    emp.headers["X-CSRF-Token"] = lr.json()["csrf_token"]
    assert emp.post("/api/users", json={"email": "x@example.com", "full_name": "X", "password": "Welcome123!",
                                        "role": "employee"}).status_code == 403


def test_password_change_survives_new_server_instance():
    """Simulates Vercel routing the next request to a different instance: only the database is shared."""
    from app import db as dbmod
    c, r = _login("rahul@example.com", "Employee123!")
    c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    assert c.post("/api/auth/password", json={"current_password": "Employee123!", "new_password": "Changed123!"}).status_code == 200
    with dbmod.SessionLocal() as fresh:
        u = fresh.find_one(User, {"email": "rahul@example.com"})
        from app.security import verify_password
        assert verify_password("Changed123!", u.password_hash)
    assert _login("rahul@example.com", "Changed123!")[1].status_code == 200
