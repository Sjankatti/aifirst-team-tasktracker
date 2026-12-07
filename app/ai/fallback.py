"""Built-in assistant used when no LLM is configured or the model is unavailable.

It uses the same permission-checked tools as the LLM agent, so behaviour and safety
guarantees are identical; it is just less flexible with language.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from ..models import STATUS_LABELS, Status, Task, User
from . import tools as T

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
SUBTASK_TEMPLATES = {
    "default": ["Clarify scope and acceptance criteria", "Gather inputs / research", "Do the main work",
                "Self-review and test", "Share for feedback and finalize"],
    "report": ["Outline the report", "Collect data and sources", "Write first draft", "Review figures and references",
               "Final edit and submit"],
    "event": ["Confirm date, venue and budget", "Prepare agenda and invitations", "Arrange logistics",
              "Run-through / rehearsal", "Post-event follow-up"],
    "software": ["Write technical design notes", "Implement core changes", "Write tests", "Code review fixes",
                 "Deploy and verify"],
}


def parse_date(text: str, today: date | None = None) -> date | None:
    today = today or date.today()
    t = text.lower()
    if m := re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t):
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    if "day after tomorrow" in t:
        return today + timedelta(days=2)
    if "tomorrow" in t:
        return today + timedelta(days=1)
    if re.search(r"\b(today|tonight|eod|end of day)\b", t):
        return today
    if m := re.search(r"\bin (\d{1,2}) (day|week)s?\b", t):
        n = int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2) == "week" else 1))
    if "next week" in t:
        return today + timedelta(days=7 - today.weekday())
    if "end of week" in t or "this week" in t:
        return today + timedelta(days=max(0, 4 - today.weekday()))
    for i, d in enumerate(WEEKDAYS):
        if re.search(rf"\b(by |on |next |this )?{d}\b", t):
            delta = (i - today.weekday()) % 7 or 7
            return today + timedelta(days=delta)
    return None


def parse_task_draft(text: str, people: list[dict]) -> dict:
    raw = text.strip()
    t = raw.lower()
    priority = ("urgent" if re.search(r"\b(urgent|asap|critical)\b", t) else
                "high" if re.search(r"\b(high priority|important|high)\b", t) else
                "low" if re.search(r"\b(low priority|whenever|low)\b", t) else "medium")
    est = None
    if m := re.search(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b", t):
        est = float(m.group(1))
    elif m := re.search(r"(\d+(?:\.\d+)?)\s*(d|day|days)\s+(of\s+)?(work|effort)", t):
        est = float(m.group(1)) * 6
    assignee = None
    for p in people:
        first = p["name"].split()[0].lower()
        if re.search(rf"\b(for|to|assign(?:ed)? to|ask)\s+{re.escape(first)}\b", t) or p["name"].lower() in t:
            assignee = p
            break
    title = re.sub(r"^(please\s+)?(create|add|make|new|draft|log)\s+(a\s+)?(new\s+)?(task|todo|to-do)\s*(to|for|:)?\s*", "", raw, flags=re.I)
    title = re.split(r"\b(by|due|before|on|tomorrow|today|next week|in \d+ (?:days?|weeks?)|urgent|asap|high priority|low priority|estimated|about \d|~\d|\(\d)\b", title, flags=re.I)[0]
    if assignee:
        first = re.escape(assignee["name"].split()[0])
        title = re.sub(rf"^(for\s+|ask\s+)?{first}\s+(to\s+)?", "", title.strip(), flags=re.I)
        title = re.sub(rf"\b(for|assign(?:ed)? to)\s+{first}\b.*", "", title, flags=re.I)
    title = title.strip(" .,:;-") or raw[:80]
    title = title[0].upper() + title[1:] if title else "New task"
    category = "General"
    for cat, kws in {"Reporting": ["report", "summary", "slides", "deck"], "Meetings": ["meeting", "call", "workshop"],
                     "Development": ["bug", "deploy", "code", "api", "feature"], "Research": ["research", "paper", "survey", "literature"],
                     "Admin": ["invoice", "form", "approval", "booking"], "Teaching": ["lecture", "class", "course", "exam", "grading"]}.items():
        if any(k in t for k in kws):
            category = cat
            break
    return {"title": title[:200], "description": raw[:3000], "priority": priority, "category": category,
            "estimated_hours": est, "due_date": parse_date(t), "assignee": assignee}


def _task_id(text: str) -> int | None:
    m = re.search(r"#\s?(\d+)|\btask\s+(\d+)\b", text, re.I)
    return int(m.group(1) or m.group(2)) if m else None


def _fmt(tasks: list[dict], limit: int = 8) -> str:
    if not tasks:
        return "  – none"
    lines = [f"  – #{t['id']} {t['title']} ({t['status']}, due {t['due_date'] or '—'}, {t['assignee']})" for t in tasks[:limit]]
    if len(tasks) > limit:
        lines.append(f"  – …and {len(tasks) - limit} more")
    return "\n".join(lines)


def run(ctx: T.ToolContext, message: str, context_task_id: int | None = None) -> str:
    text = message.strip()
    low = text.lower()
    tid = _task_id(text) or context_task_id
    user: User = ctx.user

    def call(name, **kw):
        return T.call_tool(ctx, name, kw)

    # Never approve/reject — explain and offer a brief instead
    if re.search(r"\b(approve|reject|accept|sign off)\b", low) and not re.search(r"summar|question|brief|how", low):
        return ("I can't approve or reject work — that decision is yours. I can summarise the submission and suggest "
                    "review questions; then use the Approve or Request changes buttons on the task.")

    # Review brief (managers)
    if tid and re.search(r"\b(review|submission|approval)\b", low):
        r = call("review_brief", task_id=tid)
        if "error" in r:
            return r["error"]
        est, act = r.get("estimated_hours"), r.get("actual_hours")
        effort = f"Estimated {est}h vs actual {act}h." if est is not None and act is not None else "Effort data incomplete."
        q = ["Does the result meet the acceptance criteria in the description?",
             "Are there any open risks or follow-ups that should become new tasks?"]
        if r.get("overdue") or (r.get("due_date") and r.get("submitted_at", "")[:10] > (r.get("due_date") or "9999")):
            q.append("The submission came after the due date — was anything blocking that we should address?")
        if est and act and act > est * 1.3:
            q.append("Actual effort was well above the estimate — what took longer than expected?")
        if r.get("previous_change_requests"):
            q.append("Were all previously requested changes addressed?")
        notes = "\n".join(f"  – {c['author']}: {c['body'][:160]}" for c in r["recent_comments"][-3:]) or "  – none"
        return (f"**Review brief for #{r['id']} {r['title']}** (assigned to {r['assignee']})\n"
                f"Submission note: {r['submission_note'] or '(none)'}\n{effort}\nRecent notes:\n{notes}\n\n"
                "**Suggested questions**\n" + "\n".join(f"  {i+1}. {x}" for i, x in enumerate(q)) +
                "\n\nThe decision is yours — use Approve or Request changes on the task page.")

    # Break down into subtasks
    if re.search(r"\b(break|split|subtask|sub-task|decompose|steps for)\b", low):
        if not tid:
            return "Which task should I break down? Mention it like “break down #12”."
        r = call("get_task", task_id=tid)
        if "error" in r:
            return r["error"]
        title = r["title"].lower()
        key = ("report" if any(k in title for k in ["report", "paper", "proposal", "deck"]) else
               "event" if any(k in title for k in ["event", "workshop", "orientation", "meeting", "camp"]) else
               "software" if any(k in title for k in ["app", "api", "deploy", "bug", "feature", "code"]) else "default")
        steps = SUBTASK_TEMPLATES[key]
        per = round(r["estimated_hours"] / len(steps), 1) if r.get("estimated_hours") else None
        p = call("propose_subtasks", parent_task_id=tid, subtasks=[{"title": s, "estimated_hours": per} for s in steps],
                 rationale="Generic breakdown from the built-in assistant; edit after creating if needed.")
        if "error" in p:
            return p["error"]
        return f"Here's a suggested breakdown of #{tid} into {len(steps)} subtasks. Review it below and press Confirm to create them."

    # Create a task draft
    if re.search(r"\b(create|add|new|make|draft|log)\b.*\b(task|todo|to-do)\b", low) or low.startswith(("remind me to", "i need to", "todo:")):
        people = call("list_people")["people"]
        d = parse_task_draft(re.sub(r"^(remind me to|i need to|todo:)\s*", "", text, flags=re.I), [p for p in people if not p.get("is_me")])
        assignee_id = d["assignee"]["id"] if d["assignee"] and user.is_manager else (user.id if not user.is_manager else None)
        p = call("propose_create_task", title=d["title"], description=d["description"], priority=d["priority"],
                 category=d["category"], estimated_hours=d["estimated_hours"],
                 due_date=d["due_date"].isoformat() if d["due_date"] else None, assignee_id=assignee_id)
        if "error" in p:
            return p["error"]
        return "I've drafted this task from your request. Check the details (you can edit them) and press Confirm to create it."

    # Draft a reminder / nudge
    if tid and re.search(r"\b(remind|nudge|follow up|chase)\b", low):
        r = call("get_task", task_id=tid)
        if "error" in r:
            return r["error"]
        recipient = r["assignee_id"] or user.id
        msg = (f"Friendly reminder about #{r['id']} “{r['title']}” — currently {r['status']}"
               f"{', due ' + r['due_date'] if r['due_date'] else ''}. Let me know if anything is blocking you.")
        p = call("propose_notification", recipient_id=recipient, task_id=tid, subject=f"Reminder: {r['title']}"[:150], message=msg)
        return p.get("error") or "I drafted a reminder. Edit it if you like, then Confirm to send it."

    if re.search(r"\b(workload|capacity|conflict|overload|busy)\b", low):
        r = call("workload_overview", days_ahead=7)
        rows = "\n".join(f"  – {w['name']}: {w['open_count']} open ({w['open_estimated_hours']}h estimated), "
                         f"{w['overdue_count']} overdue, {w['blocked_count']} blocked" for w in r["workload"])
        conf = "\n".join(f"  – {c['person']}: {c['type'].replace('_', ' ')} (tasks {', '.join('#'+str(i) for i in c['task_ids'][:6])})"
                         for c in r["possible_conflicts"]) or "  – none detected"
        return f"**Workload (next 7 days)**\n{rows}\n\n**Possible conflicts**\n{conf}\n\n{r['note']}"

    if re.search(r"\bblocker|blocked|stuck\b", low):
        r = call("recurring_blockers", days=30)
        cats = ", ".join(f"{c['category']} ({c['count']})" for c in r["by_category"]) or "none"
        terms = ", ".join(f"“{t['term']}” ×{t['count']}" for t in r["recurring_terms"]) or "no repeated themes yet"
        return (f"In the last 30 days there were {r['blocked_events']} blocker events. By category: {cats}. "
                f"Recurring themes: {terms}. Currently blocked: " +
                (", ".join(f"#{i}" for i in r["currently_blocked"]) or "none") + ".")

    if re.search(r"\b(overdue|late|missed)\b", low):
        r = call("list_tasks", overdue_only=True, limit=20)
        return f"**Overdue tasks ({r['count']})**\n{_fmt(r['tasks'])}"

    if tid and re.search(r"\b(status update|update for|progress on|what.?s happening|details?)\b", low):
        r = call("get_task", task_id=tid)
        if "error" in r:
            return r["error"]
        last = r["recent_comments"][-1]["body"][:200] if r["recent_comments"] else "no notes yet"
        return (f"#{r['id']} {r['title']} is **{r['status']}** ({r['priority']} priority, due {r['due_date'] or '—'}), "
                f"assigned to {r['assignee']}. Latest note: {last}")

    if re.search(r"\b(summar|today|daily|outstanding|what should i|plan my day|status)\b", low):
        r = call("daily_summary")
        return (f"**Summary for {r['today']}** — {r['open_count']} open tasks, {r['approved_last_7_days']} approved in the last 7 days.\n"
                f"**Overdue**\n{_fmt(r['overdue'])}\n**Due today**\n{_fmt(r['due_today'])}\n**Due soon**\n{_fmt(r['due_soon'])}\n"
                f"**Blocked**\n{_fmt(r['blocked'])}\n**Needs changes**\n{_fmt(r['needs_changes'])}\n"
                f"**Awaiting approval**\n{_fmt(r['awaiting_approval'])}")

    if len(low) > 3:
        r = call("search_tasks", query=text[:100])
        if "tasks" in r and r["count"]:
            return f"Tasks matching “{text[:60]}”:\n{_fmt(r['tasks'])}"

    return ("I can help you:\n  – draft a task (“create a task to prepare the lab report by Friday, 4 hours”)\n"
            "  – break down a task (“break down #12”)\n  – summarise today (“what's outstanding?”)\n"
            "  – find overdue tasks, workload conflicts or recurring blockers\n  – draft a reminder (“remind about #7”)"
            + ("\n  – brief you on a submission (“review brief for #9”)" if user.is_manager else ""))


__all__ = ["run", "parse_date", "parse_task_draft", "STATUS_LABELS", "Status", "Task"]
