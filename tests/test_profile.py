"""Everyone can update their own profile: name, contact details and sign-in email."""
from sqlalchemy import select

from app.models import AuditEvent, User


def test_employee_updates_name_and_details(priya, manager, db):
    r = priya.get("/api/profile")
    assert r.status_code == 200 and r.json()["profile"]["phone"] == ""
    body = {"full_name": "Dr. Priya  Sharma-Rao", "phone": "+91 98765 43210", "department": "Computer Science and Technology",
            "location": "Block A, Room 204", "staff_id": "DSU-1042", "expertise": "NLP, MLOps", "bio": "Works on agentic AI."}
    r = priya.put("/api/profile", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["user"]["full_name"] == "Dr. Priya Sharma-Rao"            # extra spaces collapsed
    assert out["profile"]["department"] == "Computer Science and Technology" and out["manager_name"] == "Asha Rao"
    # the new name shows everywhere names are shown, and the manager sees the details
    uid = out["user"]["id"]
    detail = manager.get(f"/api/users/{uid}").json()
    assert detail["full_name"] == "Dr. Priya Sharma-Rao" and detail["profile"]["phone"] == "+91 98765 43210"
    assert any(t["assignee_name"] == "Dr. Priya Sharma-Rao" for t in manager.get("/api/tasks?scope=team").json()["tasks"])
    actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.actor_id == uid)))
    assert {"user.name_changed", "user.profile_updated"} <= actions


def test_profile_cannot_change_job_title_or_role(priya):
    r = priya.put("/api/profile", json={"full_name": "Priya Sharma", "job_title": "Manager"})
    assert r.status_code == 422
    r = priya.put("/api/profile", json={"full_name": "Priya Sharma", "role": "manager"})
    assert r.status_code == 422
    assert priya.get("/api/profile").json()["user"]["role"] == "employee"


def test_profile_validation(priya):
    assert priya.put("/api/profile", json={"full_name": "P"}).status_code == 422
    assert priya.put("/api/profile", json={"full_name": "<script>x</script>"}).status_code == 422
    assert priya.put("/api/profile", json={"full_name": "Priya Sharma", "phone": "call me maybe"}).status_code == 422


def test_change_sign_in_email_needs_password(priya, db):
    from fastapi.testclient import TestClient
    from app.main import app
    assert priya.post("/api/profile/email", json={"new_email": "priya.s@aifirst.dsu", "current_password": "wrong"}).status_code == 400
    assert priya.post("/api/profile/email", json={"new_email": "rahul@example.com", "current_password": "Employee123!"}).status_code == 409
    r = priya.post("/api/profile/email", json={"new_email": "Priya.S@aifirst.dsu", "current_password": "Employee123!"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "priya.s@aifirst.dsu"
    c = TestClient(app)
    assert c.post("/api/auth/login", json={"email": "priya@example.com", "password": "Employee123!"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "priya.s@aifirst.dsu", "password": "Employee123!"}).status_code == 200


def test_manager_can_update_own_profile(manager):
    r = manager.put("/api/profile", json={"full_name": "Dr. Asha Rao", "department": "AI FIRST Team"})
    assert r.status_code == 200 and r.json()["user"]["full_name"] == "Dr. Asha Rao"
