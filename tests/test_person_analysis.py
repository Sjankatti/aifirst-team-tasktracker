"""Detailed per-person analysis: figures, permissions, AI summary, CSV export (incl. formula-injection guard)."""
import csv
import io
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import AuditEvent, Task, User
from app.services import person_analysis as pa

TODAY = date.today()


def uid(db, email):
    return db.scalar(select(User.id).where(User.email == email))


def tid(db, title):
    return db.scalar(select(Task.id).where(Task.title == title))


# ------------------------------------------------------------------ unit

@pytest.mark.parametrize("start,end,expected", [
    (date(2026, 12, 21), date(2026, 12, 27), 5),    # Mon..Sun
    (date(2026, 12, 26), date(2026, 12, 27), 0),    # weekend
    (date(2026, 12, 21), date(2026, 12, 21), 1),
    (date(2026, 12, 21), date(2027, 1, 3), 10),
    (date(2026, 12, 22), date(2026, 12, 21), 0),    # reversed
])
def test_working_days(start, end, expected):
    assert pa._working_days(start, end) == expected


def test_working_days_matches_brute_force():
    s = date(2026, 1, 1)
    for n in range(0, 60):
        e = s + timedelta(days=n)
        assert pa._working_days(s, e) == sum(1 for i in range(n + 1) if (s + timedelta(days=i)).weekday() < 5)


def test_csv_safe_cells():
    from app.csvutil import safe_row
    assert safe_row(["=HYPERLINK(1)", "+1", "-x", "@SUM", "\tx", "ok", 5, -3, None]) == \
        ["'=HYPERLINK(1)", "'+1", "'-x", "'@SUM", "'\tx", "ok", 5, -3, None]


def test_insights_are_supportive_and_never_rank():
    base = {"delivery": {"completed": 5, "on_time_pct": 40, "avg_days_late": 2.0},
            "workload": {"open": 2, "overdue": 1, "blocked_now": 1, "health": {"Behind": 1}, "unestimated_open": 2,
                         "next_14_days": {"load_pct": 150, "hours_due": 90, "capacity_hours": 60}},
            "estimates": {"tasks_compared": 3, "accuracy_pct": 20, "avg_ratio": 1.6},
            "reviews": {"first_pass_pct": 40}, "time": {"working_days_in_range": 20, "hours_logged": 0},
            "evidence": {"required": 1, "provided": 0, "missing": [{"task_id": 1, "title": "x"}]},
            "activity": {"idle_open_tasks": 1}}
    good, focus = pa.insights(base)
    text = " ".join(focus).lower()
    for word in ("overdue", "overloaded", "blocked", "longer than estimated", "changes requested", "no update",
                 "no estimate", "evidence", "no time has been logged", "on time"):
        assert word in text, word
    assert not any(w in (" ".join(good + focus)).lower() for w in ("rank", "best", "worst", "compared to"))


# ------------------------------------------------------------------ integration

def test_manager_sees_detailed_analysis(manager, db):
    a = manager.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").json()
    assert a["person"]["full_name"] == "Priya Sharma" and a["person"]["manager"] == "Asha Rao"
    assert a["range"]["days"] == 90
    w, d = a["workload"], a["delivery"]
    assert w["open"] == len(a["open_tasks"]) and d["completed"] == len(a["completed_tasks"])
    assert d["on_time"] + d["late"] == sum(1 for t in a["completed_tasks"] if t["due_date"])
    assert sum(w["by_priority"].values()) == w["open"] == sum(w["by_status"].values())
    assert sum(w["health"].values()) == w["open"]
    assert w["overdue"] == sum(1 for t in a["open_tasks"] if t["days_left"] is not None and t["days_left"] < 0 and t["status"] != "submitted")
    # weekly buckets add up to the totals
    assert sum(x["completed"] for x in a["weekly"]) == d["completed"]
    assert sum(x["late"] for x in a["weekly"]) == d["late"]
    # open tasks are sorted highest risk first
    risks = [t["risk_score"] for t in a["open_tasks"]]
    assert risks == sorted(risks, reverse=True)
    assert a["strengths"] or a["suggestions"]


def test_employee_can_see_own_but_not_others(priya, db):
    assert priya.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").status_code == 200
    assert priya.get(f"/api/analysis/people/{uid(db, 'rahul@example.com')}").status_code == 403
    assert priya.get(f"/api/analysis/people/{uid(db, 'rahul@example.com')}/export.csv").status_code == 403
    assert priya.post(f"/api/analysis/people/{uid(db, 'rahul@example.com')}/ai", json={"mode": "builtin"}).status_code == 403


def test_other_team_manager_is_refused(manager2, db):
    assert manager2.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").status_code == 403


def test_unknown_person_and_bad_ranges(manager):
    assert manager.get("/api/analysis/people/999999").status_code == 403       # not in team: no existence leak
    assert manager.get("/api/analysis/people/1?start=2026-05-01&end=2026-04-01").status_code == 422
    assert manager.get("/api/analysis/people/1?start=2024-01-01&end=2026-01-01").status_code == 422
    assert manager.get("/api/analysis/people/9223372036854775808").status_code in (403, 422)   # never a 500


def test_time_log_and_estimates_feed_the_analysis(manager, priya, db):
    t = tid(db, "Security review of file upload endpoint")   # est 5h
    priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 3, "note": "review"})
    priya.post(f"/api/tasks/{t}/timelogs", json={"hours": 4, "work_date": (TODAY - timedelta(days=1)).isoformat()})
    priya.post(f"/api/tasks/{t}/submit", json={"note": "done"})
    manager.post(f"/api/tasks/{t}/review", json={"decision": "approve"})
    a = manager.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").json()
    assert a["time"]["hours_logged"] == 7 and a["time"]["days_with_time"] == 2 and a["time"]["avg_hours_per_logged_day"] == 3.5
    assert a["time"]["by_category"] == [{"category": db.get(Task, t).category, "hours": 7.0, "pct": 100}]
    row = next(r for r in a["completed_tasks"] if r["task_id"] == t)
    assert row["actual_hours"] == 7 and row["estimated_hours"] == 5 and row["days_late"] == 0
    assert a["estimates"]["over"] >= 1
    assert sum(w["hours_logged"] for w in a["weekly"]) == 7


def test_review_feedback_and_first_pass(manager, priya, db):
    t = tid(db, "Security review of file upload endpoint")
    priya.post(f"/api/tasks/{t}/submit", json={"note": "v1"})
    manager.post(f"/api/tasks/{t}/review", json={"decision": "request_changes", "comment": "Add size-limit tests"})
    priya.post(f"/api/tasks/{t}/submit", json={"note": "v2"})
    manager.post(f"/api/tasks/{t}/review", json={"decision": "approve"})
    a = manager.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").json()
    assert a["reviews"]["recent_feedback"][0]["comment"] == "Add size-limit tests"
    assert a["reviews"]["changes_requested"] >= 1
    assert a["reviews"]["first_pass_approvals"] == a["delivery"]["completed"] - 1


def test_workload_overload_flagged(manager, db):
    rahul = uid(db, "rahul@example.com")
    for i in range(4):
        manager.post("/api/tasks", json={"title": f"Big job {i}", "assignee_id": rahul, "estimated_hours": 30,
                                         "due_date": (TODAY + timedelta(days=5)).isoformat()})
    a = manager.get(f"/api/analysis/people/{rahul}").json()
    assert a["workload"]["next_14_days"]["load_pct"] > 100
    assert any("overloaded" in s for s in a["suggestions"])


def test_ai_summary_builtin_and_audited(manager, db):
    pid = uid(db, "priya@example.com")
    r = manager.post(f"/api/analysis/people/{pid}/ai", json={"mode": "builtin"})
    assert r.status_code == 200
    out = r.json()
    assert out["provider"] == "builtin" and out["narrative"].startswith("Overview: Priya Sharma")
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "analysis.person_ai", AuditEvent.ai_related.is_(True)))
    assert manager.post(f"/api/analysis/people/{pid}/ai", json={"mode": "magic"}).status_code == 422


def test_csv_export_and_injection_guard(manager, db):
    pid = uid(db, "priya@example.com")
    manager.post("/api/tasks", json={"title": "=HYPERLINK(\"http://evil\",\"x\")", "assignee_id": pid})
    r = manager.get(f"/api/analysis/people/{pid}/export.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert 'filename="analysis_Priya_Sharma_' in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[1][0] == "Section" and any(row[0] == "Open" for row in rows[2:])
    titles = [row[2] for row in rows[2:]]
    assert "'=HYPERLINK(\"http://evil\",\"x\")" in titles and not any(t.startswith("=") for t in titles)


def test_reports_csv_also_guarded(manager, db):
    u = db.get(User, uid(db, "rahul@example.com"))
    u.full_name = "=cmd|' /C calc'!A0"
    db.commit()
    rows = list(csv.reader(io.StringIO(manager.get("/api/reports/export.csv").text)))
    assert any(r and r[0] == "'=cmd|' /C calc'!A0" for r in rows)


def test_empty_person_has_sensible_defaults(manager, db):
    r = manager.post("/api/users", json={"email": "new.joiner@example.com", "full_name": "New Joiner",
                                         "password": "Welcome1234!"})
    assert r.status_code in (200, 201), r.text
    pid = uid(db, "new.joiner@example.com")
    a = manager.get(f"/api/analysis/people/{pid}").json()
    assert a["workload"]["open"] == 0 and a["delivery"]["completed"] == 0
    assert a["delivery"]["on_time_pct"] is None and a["estimates"]["avg_ratio"] is None
    assert a["strengths"] == ["Not enough activity in this period for observations yet."] and a["suggestions"] == []
    assert len(a["weekly"]) >= 13 and all(w["completed"] == 0 for w in a["weekly"])


def test_declined_tasks_are_excluded(manager, priya, db):
    r = priya.post("/api/tasks", json={"title": "Idea I proposed", "mode": "self"})
    t = r.json()["id"]
    manager.post(f"/api/tasks/{t}/intake", json={"decision": "decline", "comment": "Not now"})
    a = manager.get(f"/api/analysis/people/{uid(db, 'priya@example.com')}").json()
    assert all(x["task_id"] != t for x in a["open_tasks"])
