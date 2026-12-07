from fastapi.testclient import TestClient
from sqlalchemy import select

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
    rahul = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    neha = db.scalar(select(User.id).where(User.email == "neha@example.com"))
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
    t = db.scalar(select(Task).where(Task.title == "Set up flaky-test dashboard"))
    rahul = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    assert t.intake_status == "pending" and t.assignee_id is None
    r = manager.post(f"/api/tasks/{t.id}/intake", json={"decision": "accept", "assignee_id": rahul}).json()
    assert r["assignee_name"] == "Rahul Verma" and r["source"] == "assigned"


def test_employee_submitted_self_task_reaches_manager(priya, manager):
    t = priya.post("/api/tasks", json={"title": "Fix flaky login test", "mode": "self"}).json()
    priya.post(f"/api/tasks/{t['id']}/submit", json={"note": "done"})
    assert any(x["id"] == t["id"] for x in manager.get("/api/tasks/approvals").json()["pending"])
    assert manager.post(f"/api/tasks/{t['id']}/review", json={"decision": "approve"}).json()["status"] == "approved"


def test_manager_creates_employee_who_can_sign_in(manager, db):
    r = manager.post("/api/users", json={"email": "Kiran@Example.com", "full_name": "Kiran Das", "job_title": "Analyst",
                                         "password": "Welcome123!", "role": "employee"})
    assert r.status_code == 201, r.text
    assert manager.post("/api/users", json={"email": "kiran@example.com", "full_name": "Dup", "password": "Welcome123!",
                                            "role": "employee"}).status_code == 409
    row = next(u for u in manager.get("/api/users").json()["people"] if u["email"] == "kiran@example.com")
    assert row["status"] == "invited" and row["last_login_at"] is None
    c, login = _login("kiran@example.com", "Welcome123!")
    assert login.status_code == 200 and login.json()["user"]["must_change_password"] is True
    row = next(u for u in manager.get("/api/users").json()["people"] if u["email"] == "kiran@example.com")
    assert row["status"] == "temp_password" and row["last_login_at"]
    c.headers["X-CSRF-Token"] = login.json()["csrf_token"]
    assert c.post("/api/auth/password", json={"current_password": "Welcome123!", "new_password": "MyOwnPass9!"}).status_code == 200
    row = next(u for u in manager.get("/api/users").json()["people"] if u["email"] == "kiran@example.com")
    assert row["status"] == "active"
    emp, lr = _login("priya@example.com", "Employee123!")
    emp.headers["X-CSRF-Token"] = lr.json()["csrf_token"]
    assert emp.post("/api/users", json={"email": "x@example.com", "full_name": "X", "password": "Welcome123!",
                                        "role": "employee"}).status_code == 403
    assert "status" not in emp.get("/api/users").json()["people"][0]  # employees don't see account details


def test_manager_views_employee_detail(manager, manager2, db):
    priya = db.scalar(select(User.id).where(User.email == "priya@example.com"))
    d = manager.get(f"/api/users/{priya}").json()
    assert d["full_name"] == "Priya Sharma" and d["open_tasks"] == len(d["open_task_list"]) and d["open_tasks"] >= 1
    assert {"overdue_tasks", "awaiting_approval", "approved_last_30_days", "status"} <= d.keys()
    assert manager2.get(f"/api/users/{priya}").status_code == 404  # other team's manager


def test_manager_deletes_employee(manager, manager2, priya, db):
    priya_id = db.scalar(select(User.id).where(User.email == "priya@example.com"))
    mgr_id = db.scalar(select(User.id).where(User.email == "manager@example.com"))
    open_before = manager.get(f"/api/users/{priya_id}").json()["open_task_list"]
    assert priya.delete(f"/api/users/{priya_id}").status_code == 403          # employees cannot delete
    assert manager2.delete(f"/api/users/{priya_id}").status_code == 404       # other manager cannot
    r = manager.delete(f"/api/users/{priya_id}")
    assert r.status_code == 200, r.text
    assert sorted(r.json()["reassigned_task_ids"]) == sorted(t["id"] for t in open_before)
    assert priya.get("/api/auth/me").status_code == 401                       # signed out
    assert _login("priya@example.com", "Employee123!")[1].status_code == 401  # cannot sign in
    assert all(u["id"] != priya_id for u in manager.get("/api/users").json()["people"])
    for t in open_before:
        task = manager.get(f"/api/tasks/{t['id']}").json()
        assert task["assignee_id"] == mgr_id and task["status"] != "submitted"
    # history still shows who did the approved work
    done = manager.get("/api/tasks", params={"status": ["approved"]}).json()["tasks"]
    assert any(t["assignee_name"] == "Priya Sharma" for t in done)
    assert manager.delete(f"/api/users/{priya_id}").status_code == 404        # already deleted
    # the email can be reused for a new account
    assert manager.post("/api/users", json={"email": "priya@example.com", "full_name": "Priya New",
                                            "password": "Welcome123!", "role": "employee"}).status_code == 201


def test_cannot_delete_manager_with_team_or_self(manager, db):
    mgr_id = db.scalar(select(User.id).where(User.email == "manager@example.com"))
    assert manager.delete(f"/api/users/{mgr_id}").status_code == 404  # self is not in own team list


def test_cannot_delete_manager_who_still_has_a_team(manager):
    r = manager.post("/api/users", json={"email": "lead@example.com", "full_name": "Team Lead", "password": "Welcome123!",
                                         "role": "manager"})
    lead_id = r.json()["id"]
    lead, lr = _login("lead@example.com", "Welcome123!")
    lead.headers["X-CSRF-Token"] = lr.json()["csrf_token"]
    assert lead.post("/api/users", json={"email": "jr@example.com", "full_name": "Junior Dev", "password": "Welcome123!",
                                         "role": "employee"}).status_code == 201
    res = manager.delete(f"/api/users/{lead_id}")
    assert res.status_code == 409 and "manages other people" in res.json()["detail"]
