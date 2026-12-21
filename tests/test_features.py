"""Integration tests (HTTP API, real database) for time logs, repeating tasks, @mentions, bulk actions,
duplicate, calendar export, and the robustness fixes (out-of-range IDs, NUL characters, search wildcards)."""
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import Notification, Task, TaskRecurrence, TaskTimeLog, User

TODAY = date.today()


def tid(db, title):
    return db.scalar(select(Task.id).where(Task.title == title))


def uid(db, email):
    return db.scalar(select(User.id).where(User.email == email))


SEC = "Security review of file upload endpoint"   # Priya, in progress, due today, est 5h
RAHUL_T = "Write test cases for approval workflow"  # Rahul, not started
NEHA_T = "Renew facilities contracts"              # other team (Vikram / Neha)


def approve(manager, emp, task_id, hours=None):
    r = emp.post(f"/api/tasks/{task_id}/submit", json={"note": "done", "actual_hours": hours})
    assert r.status_code == 200, r.text
    r = manager.post(f"/api/tasks/{task_id}/review", json={"decision": "approve", "comment": "ok"})
    assert r.status_code == 200, r.text
    return r.json()


# ================================================================== time log

class TestTimeLog:
    def test_log_and_totals_update_actual_effort(self, priya, db):
        t = tid(db, SEC)
        r = priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 2.5, "note": "Reviewed upload handler"})
        assert r.status_code == 201, r.text
        s = r.json()
        assert s["total_hours"] == 2.5 and s["remaining_hours"] == 2.5 and not s["over_estimate"]
        s = priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 3, "work_date": (TODAY - timedelta(days=1)).isoformat()}).json()
        assert s["total_hours"] == 5.5 and s["over_estimate"] is True and s["remaining_hours"] == -0.5
        task = priya.get(f"/api/tasks/{t}").json()
        assert task["actual_hours"] == 5.5
        assert any("time log" in (h["note"] or "").lower() for h in task["history"])
        assert [e["hours"] for e in s["entries"]] == [2.5, 3.0]  # newest date first

    def test_delete_recomputes_and_clears(self, priya, db):
        t = tid(db, SEC)
        s = priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 1}).json()
        entry = s["entries"][0]["id"]
        s = priya.delete(f"/api/tasks/{t}/timelogs/{entry}").json()
        assert s["total_hours"] == 0 and s["entries"] == []
        assert priya.get(f"/api/tasks/{t}").json()["actual_hours"] is None

    @pytest.mark.parametrize("payload,expected", [
        ({"hours": 0}, 422), ({"hours": -1}, 422), ({"hours": 24.5}, 422), ({"hours": "abc"}, 422),
        ({}, 422), ({"hours": 1, "extra": 1}, 422), ({"hours": 1, "note": "x" * 301}, 422),
    ])
    def test_validation(self, priya, db, payload, expected):
        assert priya.post(f"/api/tasks/{tid(db, SEC)}/timelogs", json=payload).status_code == expected

    def test_future_and_old_dates_rejected(self, priya, db):
        t = tid(db, SEC)
        assert priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 1, "work_date": (TODAY + timedelta(days=1)).isoformat()}).status_code == 422
        assert priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 1, "work_date": (TODAY - timedelta(days=91)).isoformat()}).status_code == 422
        assert priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 1, "work_date": (TODAY - timedelta(days=90)).isoformat()}).status_code == 201

    def test_24_hour_daily_cap_across_tasks(self, priya, db):
        a, b = tid(db, SEC), tid(db, "Migrate reminder jobs to new scheduler")
        assert priya.post(f"/api/tasks/{a}/timelogs", json={"hours": 20}).status_code == 201
        r = priya.post(f"/api/tasks/{b}/timelogs", json={"hours": 5})
        assert r.status_code == 422 and "4 more hours" in r.json()["detail"]
        assert priya.post(f"/api/tasks/{b}/timelogs", json={"hours": 4}).status_code == 201

    def test_permissions(self, priya, rahul, manager, manager2, db):
        t = tid(db, SEC)
        assert rahul.get(f"/api/tasks/{t}/timelogs").status_code == 404        # cannot see Priya's task
        assert rahul.post(f"/api/tasks/{t}/timelogs", json={"hours": 1}).status_code == 404
        assert manager2.post(f"/api/tasks/{t}/timelogs", json={"hours": 1}).status_code == 404
        # The manager may log on their team's task and remove anyone's entry; Priya cannot remove the manager's.
        s = manager.post(f"/api/tasks/{t}/timelogs", json={"hours": 1, "note": "pairing"}).json()
        mgr_entry = s["entries"][0]["id"]
        assert priya.get(f"/api/tasks/{t}/timelogs").json()["entries"][0]["can_delete"] is False
        assert priya.delete(f"/api/tasks/{t}/timelogs/{mgr_entry}").status_code == 403
        assert manager.delete(f"/api/tasks/{t}/timelogs/{mgr_entry}").status_code == 200

    def test_entry_of_another_task_is_404(self, priya, db):
        a, b = tid(db, SEC), tid(db, "Migrate reminder jobs to new scheduler")
        e = priya.post(f"/api/tasks/{a}/timelogs", json={"hours": 1}).json()["entries"][0]["id"]
        assert priya.delete(f"/api/tasks/{b}/timelogs/{e}").status_code == 404
        assert priya.delete(f"/api/tasks/{a}/timelogs/999999").status_code == 404

    def test_locked_after_approval(self, priya, manager, db):
        t = tid(db, SEC)
        e = priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 2}).json()["entries"][0]["id"]
        approve(manager, priya, t)
        s = priya.get(f"/api/tasks/{t}/timelogs").json()
        assert s["can_log"] is False and s["entries"][0]["can_delete"] is False
        assert priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 1}).status_code == 403
        assert manager.delete(f"/api/tasks/{t}/timelogs/{e}").status_code == 403

    def test_submit_hours_still_override(self, priya, manager, db):
        t = tid(db, SEC)
        priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 2})
        approve(manager, priya, t, hours=3)
        assert priya.get(f"/api/tasks/{t}").json()["actual_hours"] == 3


# ================================================================== repeating tasks

class TestRecurrence:
    def test_requires_due_date_and_edit_rights(self, manager, priya, db):
        no_due = manager.post("/api/tasks", json={"title": "No due date task", "assignee_id": uid(db, "priya@example.com")}).json()
        r = manager.put(f"/api/tasks/{no_due['id']}/recurrence", json={"frequency": "weekly"})
        assert r.status_code == 422 and "due date" in r.json()["detail"]
        # Priya cannot change how a manager-assigned task repeats
        assert priya.put(f"/api/tasks/{tid(db, SEC)}/recurrence", json={"frequency": "weekly"}).status_code == 403
        assert priya.get(f"/api/tasks/{tid(db, SEC)}/recurrence").json()["can_edit"] is False

    @pytest.mark.parametrize("payload", [{"frequency": "yearly"}, {"frequency": "weekly", "interval": 0},
                                         {"frequency": "weekly", "interval": 13}, {"interval": 1}])
    def test_validation(self, manager, db, payload):
        assert manager.put(f"/api/tasks/{tid(db, SEC)}/recurrence", json=payload).status_code == 422

    def test_until_before_due_rejected(self, manager, db):
        r = manager.put(f"/api/tasks/{tid(db, SEC)}/recurrence",
                        json={"frequency": "daily", "until": (TODAY - timedelta(days=1)).isoformat()})
        assert r.status_code == 422

    def test_approval_creates_next_occurrence_once(self, manager, priya, db):
        t = tid(db, SEC)
        manager.post(f"/api/tasks/{t}/checklist", json={"text": "Check MIME sniffing"})
        manager.post(f"/api/tasks/{t}/checklist", json={"text": "Check size limit"})
        s = manager.put(f"/api/tasks/{t}/recurrence", json={"frequency": "weekly", "interval": 2}).json()
        assert s["active"] and s["summary"] == "Every 2 weeks" and s["next_due_date"] == (TODAY + timedelta(weeks=2)).isoformat()
        assert priya.get(f"/api/tasks/{t}").json()["repeats"] == "Every 2 weeks"
        for item in manager.get(f"/api/tasks/{t}/completion").json()["checklist"]:
            priya.patch(f"/api/tasks/{t}/checklist/{item['id']}", json={"done": True})
        approve(manager, priya, t)
        nxt_id = manager.get(f"/api/tasks/{t}/recurrence").json()["next_task_id"]
        assert nxt_id
        nxt = priya.get(f"/api/tasks/{nxt_id}").json()
        assert nxt["title"] == SEC and nxt["status"] == "not_started" and nxt["assignee_name"] == "Priya Sharma"
        assert nxt["due_date"] == (TODAY + timedelta(weeks=2)).isoformat() and nxt["repeats"] == "Every 2 weeks"
        assert nxt["intake_status"] == "not_required"
        checklist = priya.get(f"/api/tasks/{nxt_id}/completion").json()["checklist"]
        assert [c["text"] for c in checklist] == ["Check MIME sniffing", "Check size limit"] and not any(c["done"] for c in checklist)
        assert db.scalar(select(Notification).where(Notification.task_id == nxt_id, Notification.kind == "assigned"))
        # Reopen and approve again: no second copy
        manager.post(f"/api/tasks/{t}/status", json={"status": "in_progress"})
        approve(manager, priya, t)
        assert len(db.scalars(select(Task).where(Task.title == SEC)).all()) == 2

    def test_series_ends_at_until(self, manager, priya, db):
        t = tid(db, SEC)
        manager.put(f"/api/tasks/{t}/recurrence", json={"frequency": "weekly", "until": (TODAY + timedelta(days=3)).isoformat()})
        assert manager.get(f"/api/tasks/{t}/recurrence").json()["next_due_date"] is None
        approve(manager, priya, t)
        assert len(db.scalars(select(Task).where(Task.title == SEC)).all()) == 1
        assert db.get(TaskRecurrence, t).active is False

    def test_stop_repeating(self, manager, priya, db):
        t = tid(db, SEC)
        manager.put(f"/api/tasks/{t}/recurrence", json={"frequency": "daily"})
        s = manager.delete(f"/api/tasks/{t}/recurrence").json()
        assert s["active"] is False and s["summary"] is None
        approve(manager, priya, t)
        assert len(db.scalars(select(Task).where(Task.title == SEC)).all()) == 1

    def test_overdue_task_catches_up_to_today(self, manager, priya, db):
        t = tid(db, "Migrate reminder jobs to new scheduler")   # due 2 days ago
        manager.put(f"/api/tasks/{t}/recurrence", json={"frequency": "daily"})
        approve(manager, priya, t)
        nxt = db.get(Task, db.get(TaskRecurrence, t).next_task_id)
        assert nxt.due_date >= TODAY

    def test_employee_self_task_and_manager_self_complete(self, priya, manager, db):
        own = tid(db, "Document local dev setup for new joiners")   # Priya's self-identified task
        assert priya.put(f"/api/tasks/{own}/recurrence", json={"frequency": "monthly"}).status_code == 200
        # A top-level manager's own repeating task is self-completed and still rolls over
        mine = manager.post("/api/tasks", json={"title": "Weekly team sync notes", "due_date": TODAY.isoformat(),
                                                "assignee_id": uid(db, "manager@example.com")}).json()["id"]
        manager.put(f"/api/tasks/{mine}/recurrence", json={"frequency": "weekly"})
        r = manager.post(f"/api/tasks/{mine}/submit", json={"note": "done"})
        assert r.json()["status"] == "approved"
        assert db.get(TaskRecurrence, mine).next_task_id

    def test_closed_task_cannot_get_a_rule(self, manager, priya, db):
        t = tid(db, SEC)
        approve(manager, priya, t)
        assert manager.put(f"/api/tasks/{t}/recurrence", json={"frequency": "weekly"}).status_code == 409


# ================================================================== @mentions

class TestMentions:
    def _notes(self, db, email):
        return db.scalars(select(Notification).where(Notification.user_id == uid(db, email),
                                                     Notification.kind == "mention")).all()

    def test_mention_notifies_people_who_can_see_the_task(self, priya, db):
        t = tid(db, SEC)
        r = priya.post(f"/api/tasks/{t}/comments", json={"body": "@Asha Rao can you check the size limit?"})
        assert r.status_code == 201
        n = self._notes(db, "manager@example.com")
        assert len(n) == 1 and "Priya Sharma mentioned you" in n[0].title and n[0].task_id == t

    def test_mention_of_outsider_is_ignored(self, priya, db):
        t = tid(db, SEC)
        priya.post(f"/api/tasks/{t}/comments", json={"body": "@Rahul Verma and @neha FYI"})
        assert self._notes(db, "rahul@example.com") == [] and self._notes(db, "neha@example.com") == []

    def test_first_name_and_handle_and_case(self, manager, db):
        t = tid(db, SEC)
        manager.post(f"/api/tasks/{t}/comments", json={"body": "thanks @PRIYA!"})
        manager.post(f"/api/tasks/{t}/comments", json={"body": "ping @priya again"})
        assert len(self._notes(db, "priya@example.com")) == 2

    def test_no_self_mention_and_no_email_false_positive(self, priya, db):
        t = tid(db, SEC)
        priya.post(f"/api/tasks/{t}/comments", json={"body": "@Priya note to self; mail manager@example.com"})
        assert self._notes(db, "priya@example.com") == [] and self._notes(db, "manager@example.com") == []

    def test_mentionable_list(self, priya, manager, db):
        t = tid(db, SEC)
        assert [p["full_name"] for p in priya.get(f"/api/tasks/{t}/mentionable").json()["people"]] == ["Asha Rao"]
        assert [p["full_name"] for p in manager.get(f"/api/tasks/{t}/mentionable?q=pri").json()["people"]] == ["Priya Sharma"]


# ================================================================== bulk actions

class TestBulk:
    def test_employee_forbidden(self, priya, db):
        assert priya.post("/api/tasks/bulk", json={"task_ids": [tid(db, SEC)], "action": "priority", "priority": "low"}).status_code == 403

    def test_priority_and_due_date(self, manager, db):
        ids = [tid(db, SEC), tid(db, RAHUL_T)]
        r = manager.post("/api/tasks/bulk", json={"task_ids": ids, "action": "priority", "priority": "low"}).json()
        assert r["updated"] == ids and r["failed"] == []
        assert {db.get(Task, i).priority for i in ids} == {"low"}
        due = (TODAY + timedelta(days=10)).isoformat()
        r = manager.post("/api/tasks/bulk", json={"task_ids": ids, "action": "due_date", "due_date": due}).json()
        assert r["updated"] == ids
        db.expire_all()
        assert {db.get(Task, i).due_date.isoformat() for i in ids} == {due}

    def test_partial_failure_reports_each_task(self, manager, db):
        ok, other_team = tid(db, RAHUL_T), tid(db, NEHA_T)
        r = manager.post("/api/tasks/bulk", json={"task_ids": [ok, other_team, 99999999], "action": "status",
                                                  "status": "in_progress"}).json()
        assert r["updated"] == [ok]
        assert {f["id"] for f in r["failed"]} == {other_team, 99999999}
        assert all(f["error"] == "Task not found" for f in r["failed"])
        assert db.get(Task, other_team).status == "not_started"

    def test_blocking_needs_a_note_per_task(self, manager, db):
        r = manager.post("/api/tasks/bulk", json={"task_ids": [tid(db, RAHUL_T)], "action": "status", "status": "blocked"}).json()
        assert r["updated"] == [] and "blocking" in r["failed"][0]["error"]

    def test_review_statuses_rejected_per_task(self, manager, db):
        r = manager.post("/api/tasks/bulk", json={"task_ids": [tid(db, RAHUL_T)], "action": "status", "status": "approved"})
        assert r.status_code == 200 and r.json()["updated"] == [] and r.json()["failed"]

    def test_assign_and_comment(self, manager, db):
        ids = [tid(db, SEC), tid(db, RAHUL_T)]
        meera = uid(db, "meera@example.com")
        r = manager.post("/api/tasks/bulk", json={"task_ids": ids, "action": "assign", "assignee_id": meera}).json()
        assert r["updated"] == ids
        r = manager.post("/api/tasks/bulk", json={"task_ids": ids, "action": "comment", "note": "Re-planned in standup"}).json()
        assert r["updated"] == ids
        assert manager.get(f"/api/tasks/{ids[0]}").json()["comments"][-1]["body"] == "Re-planned in standup"
        # Cannot assign to someone outside the team
        r = manager.post("/api/tasks/bulk", json={"task_ids": ids, "action": "assign", "assignee_id": uid(db, "neha@example.com")}).json()
        assert r["updated"] == [] and len(r["failed"]) == 2

    @pytest.mark.parametrize("payload", [
        {"task_ids": [], "action": "priority", "priority": "low"},
        {"task_ids": list(range(1, 102)), "action": "priority", "priority": "low"},
        {"task_ids": [1, 1], "action": "priority", "priority": "low"},
        {"task_ids": [1], "action": "priority"},
        {"task_ids": [1], "action": "due_date"},
        {"task_ids": [1], "action": "comment", "note": "   "},
        {"task_ids": [1], "action": "delete"},
    ])
    def test_validation(self, manager, payload):
        assert manager.post("/api/tasks/bulk", json=payload).status_code == 422


# ================================================================== duplicate

class TestDuplicate:
    def test_manager_duplicates_with_checklist(self, manager, db):
        t = tid(db, SEC)
        manager.post(f"/api/tasks/{t}/checklist", json={"text": "Step one"})
        r = manager.post(f"/api/tasks/{t}/duplicate", json={})
        assert r.status_code == 201
        d = r.json()
        assert d["title"] == "Copy of " + SEC and d["assignee_name"] == "Priya Sharma" and d["status"] == "not_started"
        assert [c["text"] for c in manager.get(f"/api/tasks/{d['id']}/completion").json()["checklist"]] == ["Step one"]
        assert any("Duplicated from" in (h["note"] or "") for h in d["history"])

    def test_no_body_and_custom_title_and_no_checklist(self, manager, db):
        t = tid(db, SEC)
        manager.post(f"/api/tasks/{t}/checklist", json={"text": "Step one"})
        assert manager.post(f"/api/tasks/{t}/duplicate").status_code == 201
        d = manager.post(f"/api/tasks/{t}/duplicate", json={"title": "Second review", "include_checklist": False}).json()
        assert d["title"] == "Second review"
        assert manager.get(f"/api/tasks/{d['id']}/completion").json()["checklist"] == []

    def test_long_title_is_truncated(self, manager, db):
        t = manager.post("/api/tasks", json={"title": "x" * 200}).json()["id"]
        assert len(manager.post(f"/api/tasks/{t}/duplicate").json()["title"]) == 200

    def test_employee_duplicate_follows_employee_rules(self, priya, db):
        d = priya.post(f"/api/tasks/{tid(db, SEC)}/duplicate").json()
        assert d["source"] == "self" and d["intake_status"] == "pending" and d["assignee_name"] == "Priya Sharma"

    def test_cannot_duplicate_invisible_task(self, priya, manager, db):
        assert priya.post(f"/api/tasks/{tid(db, RAHUL_T)}/duplicate").status_code == 404
        assert manager.post(f"/api/tasks/{tid(db, NEHA_T)}/duplicate").status_code == 404


# ================================================================== calendar export

class TestCalendar:
    def test_ics_mine(self, priya, db):
        r = priya.get("/api/tasks/export.ics")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/calendar")
        assert "attachment" in r.headers["content-disposition"]
        body = r.text
        assert body.startswith("BEGIN:VCALENDAR\r\n") and body.endswith("END:VCALENDAR\r\n")
        assert f"SUMMARY:[#{tid(db, SEC)}] {SEC}" in body.replace("\r\n ", "")
        assert f"DTSTART;VALUE=DATE:{TODAY:%Y%m%d}" in body
        assert body.count("BEGIN:VEVENT") == body.count("END:VEVENT") >= 2
        assert "Write test cases" not in body                       # Rahul's task is not visible to Priya
        assert "Implement login rate limiting" not in body           # approved work is excluded by default
        assert all(len(line.encode()) <= 75 for line in body.split("\r\n"))

    def test_ics_scope_and_escaping(self, manager, db):
        t = manager.post("/api/tasks", json={"title": "Plan; budget, review \\ notes", "due_date": TODAY.isoformat(),
                                             "description": "Line one\nLine two " + "é" * 80}).json()["id"]
        mine = manager.get("/api/tasks/export.ics").text
        assert "Plan" not in mine                                     # unassigned, so not in "mine"
        everything = manager.get("/api/tasks/export.ics?scope=all").text
        unfolded = everything.replace("\r\n ", "")
        assert f"SUMMARY:[#{t}] Plan\\; budget\\, review \\\\ notes" in unfolded and "Line one\\nLine two" in unfolded
        assert all(len(line.encode()) <= 75 for line in everything.split("\r\n"))
        assert manager.get("/api/tasks/export.ics?scope=all&include_done=true").text.count("BEGIN:VEVENT") > everything.count("BEGIN:VEVENT")

    def test_ics_requires_login_and_valid_scope(self, manager):
        from fastapi.testclient import TestClient

        from app.main import app
        assert TestClient(app).get("/api/tasks/export.ics").status_code == 401
        assert manager.get("/api/tasks/export.ics?scope=team").status_code == 422


# ================================================================== robustness fixes

class TestRobustness:
    BIG = 9223372036854775808

    @pytest.mark.parametrize("method,path", [
        ("get", "/api/tasks/{big}"), ("get", "/api/users/{big}"), ("get", "/api/tasks/{big}/completion"),
        ("get", "/api/tasks/{big}/timelogs"), ("get", "/api/tasks?assignee_id={big}"), ("delete", "/api/reminders/{big}"),
    ])
    def test_out_of_range_ids_are_client_errors(self, manager, method, path):
        r = getattr(manager, method)(path.format(big=self.BIG))
        assert r.status_code == 422 and "out of range" in r.json()["detail"]

    def test_out_of_range_id_in_body(self, manager):
        r = manager.post("/api/tasks", json={"title": "Overflow parent", "parent_id": self.BIG})
        assert r.status_code == 422

    @pytest.mark.parametrize("path,payload", [
        ("/api/tasks", {"title": "abc\x00def"}),
        ("/api/tasks/{t}/comments", {"body": "hi\x00"}),
        ("/api/tasks/{t}/checklist", {"text": "x\x00"}),
        ("/api/tasks/{t}/timelogs", {"hours": 1, "note": "\x00"}),
    ])
    def test_nul_characters_rejected(self, manager, db, path, payload):
        r = manager.post(path.format(t=tid(db, SEC)), json=payload)
        assert r.status_code == 422 and "NUL" in r.json()["detail"]

    def test_search_treats_wildcards_literally(self, manager):
        manager.post("/api/tasks", json={"title": "Reach 100% coverage"})
        manager.post("/api/tasks", json={"title": "Rename snake_case fields"})
        assert [t["title"] for t in manager.get("/api/tasks?q=%25").json()["tasks"]] == ["Reach 100% coverage"]
        assert [t["title"] for t in manager.get("/api/tasks?q=_").json()["tasks"]] == ["Rename snake_case fields"]
        assert len(manager.get("/api/tasks?q=e").json()["tasks"]) > 2

    @pytest.mark.parametrize("limit", [0, -1, 501])
    def test_list_limit_bounds(self, manager, limit):
        assert manager.get(f"/api/tasks?limit={limit}").status_code == 422

    def test_duplicate_notification_does_not_discard_callers_work(self, db):
        """notify() used to roll back the whole session on a duplicate key, losing the caller's pending changes."""
        from app.services.notify import notify
        user = db.scalar(select(User).where(User.email == "priya@example.com"))
        task = db.get(Task, tid(db, SEC))
        notify(db, user, "message", "first", "", "dup-key-test", task.id)
        db.commit()
        task.title = "Renamed inside the same transaction"
        db.add(TaskTimeLog(task_id=task.id, user_id=user.id, work_date=TODAY, hours=1.0, note=""))
        # Simulate a concurrent insert: the pre-check passes but the unique constraint fires.
        from unittest import mock
        with mock.patch("app.services.notify.select", side_effect=lambda *a, **k: select(Notification.id).where(False)):
            assert notify(db, user, "message", "again", "", "dup-key-test", task.id) is None
        db.commit()
        db.expire_all()
        assert db.get(Task, task.id).title == "Renamed inside the same transaction"
        assert db.scalar(select(TaskTimeLog).where(TaskTimeLog.task_id == task.id)) is not None
