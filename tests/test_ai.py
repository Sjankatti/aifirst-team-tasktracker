from datetime import date, timedelta

from sqlalchemy import select

from app.ai.llm import LLMResponse, LLMUnavailable, Provider, ToolCall, set_provider_override
from app.ai.privacy import redact
from app.ai.tools import TOOLS, tool_schemas
from app.models import AIProposal, AuditEvent, Task, TaskEvent, User


class ScriptedLLM(Provider):
    """A fake model: returns pre-scripted responses and records what it was sent."""
    name = "fake"

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def chat(self, system, messages, tools):
        self.calls.append({"system": system, "messages": messages, "tools": [t["name"] for t in tools]})
        step = self.script.pop(0) if self.script else LLMResponse(text="done")
        if isinstance(step, Exception):
            raise step
        return step


class DownLLM(Provider):
    name = "down"

    def chat(self, *a):
        raise LLMUnavailable("timeout")


def tid(db, title):
    return db.scalar(select(Task.id).where(Task.title == title))


def test_no_approval_tool_exists():
    assert not any("approve" in n or "review_task" in n or "delete" in n for n in TOOLS)


def test_employee_does_not_get_manager_tools(db):
    emp = db.scalar(select(User).where(User.email == "priya@example.com"))
    names = {t["name"] for t in tool_schemas(emp)}
    assert "propose_assign_task" not in names and "review_brief" not in names


def test_proposal_requires_confirmation(manager, db):
    due = (date.today() + timedelta(days=3)).isoformat()
    rahul = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    fake = ScriptedLLM([
        LLMResponse(tool_calls=[ToolCall("c1", "propose_create_task", {"title": "Write release notes", "due_date": due,
                                                                         "priority": "high", "assignee_id": rahul, "estimated_hours": 2})]),
        LLMResponse(text="I drafted the task; please confirm below."),
    ])
    set_provider_override(fake)
    before = db.query(Task).count()
    r = manager.post("/api/ai/chat", json={"message": "make a release notes task for Rahul"}).json()
    assert r["provider"] == "fake" and len(r["proposals"]) == 1
    db.expire_all()
    assert db.query(Task).count() == before  # nothing created yet
    pid = r["proposals"][0]["id"]
    c = manager.post(f"/api/ai/proposals/{pid}/confirm", json={"payload": {"title": "Write v2.4 release notes"}}).json()
    t = manager.get(f"/api/tasks/{c['result']['task_id']}").json()
    assert t["title"] == "Write v2.4 release notes" and t["assignee_name"] == "Rahul Verma"
    assert any(e["via_ai"] for e in t["history"])
    # cannot confirm twice
    assert manager.post(f"/api/ai/proposals/{pid}/confirm").status_code == 409
    actions = set(db.scalars(select(AuditEvent.action).where(AuditEvent.ai_related.is_(True))))
    assert {"ai.chat", "ai.tool_call", "ai.proposal.created", "ai.proposal.confirmed"} <= actions


def test_backend_enforces_permissions_on_tool_calls(priya, db):
    other_team = tid(db, "Renew facilities contracts")
    rahuls = tid(db, "Load test the reports API")
    rahul_id = db.scalar(select(User.id).where(User.email == "rahul@example.com"))
    fake = ScriptedLLM([
        LLMResponse(tool_calls=[
            ToolCall("a", "get_task", {"task_id": other_team}),
            ToolCall("b", "get_task", {"task_id": rahuls}),
            ToolCall("c", "propose_assign_task", {"task_id": rahuls, "assignee_id": rahul_id}),
            ToolCall("d", "approve_task", {"task_id": rahuls}),
            ToolCall("e", "propose_create_task", {"title": "x"}),  # invalid (too short)
            ToolCall("f", "list_tasks", {"assignee_id": rahul_id}),
        ]),
        LLMResponse(text="ok"),
    ])
    set_provider_override(fake)
    r = priya.post("/api/ai/chat", json={"message": "show me everything"}).json()
    tool_results = [m["content"] for m in fake.calls[1]["messages"] if m["role"] == "tool"]
    assert all('"error"' in x for x in tool_results)
    assert "Renew facilities" not in "".join(tool_results) and "Load test" not in "".join(tool_results)
    assert r["proposals"] == []


def test_ai_cannot_submit_or_approve_via_update(manager, db):
    submitted = tid(db, "Build weekly team trends chart")
    fake = ScriptedLLM([
        LLMResponse(tool_calls=[ToolCall("a", "propose_update_task", {"task_id": submitted, "new_status": "approved"})]),
        LLMResponse(text="I can't do that."),
    ])
    set_provider_override(fake)
    manager.post("/api/ai/chat", json={"message": "approve it"})
    result = [m for m in fake.calls[1]["messages"] if m["role"] == "tool"][0]["content"]
    assert "Invalid arguments" in result
    assert db.get(Task, submitted).status == "submitted"


def test_other_user_cannot_confirm_proposal(manager, priya):
    r = priya.post("/api/ai/chat", json={"message": "create a task to tidy the test fixtures by tomorrow"}).json()
    pid = r["proposals"][0]["id"]
    assert manager.post(f"/api/ai/proposals/{pid}/confirm").status_code == 404
    assert priya.post(f"/api/ai/proposals/{pid}/discard").status_code == 200
    assert priya.post(f"/api/ai/proposals/{pid}/confirm").status_code == 409


def test_fallback_when_model_unavailable(priya):
    set_provider_override(DownLLM())
    r = priya.post("/api/ai/chat", json={"message": "what's outstanding today?"}).json()
    assert r["fallback"] is True and r["notice"] and "Summary for" in r["reply"]


def test_builtin_assistant_refuses_to_approve(manager, db):
    r = manager.post("/api/ai/chat", json={"message": f"approve #{tid(db, 'Build weekly team trends chart')}"}).json()
    assert "can't approve" in r["reply"] and not r["proposals"]


def test_builtin_task_draft_and_subtasks(manager, db):
    r = manager.post("/api/ai/chat", json={"message": "create a task for Rahul to update the regression suite by Friday, 5 hours, urgent"}).json()
    p = r["proposals"][0]["payload"]
    assert p["priority"] == "urgent" and p["estimated_hours"] == 5 and p["due_date"]
    assert p["title"].lower().startswith("update the regression suite")
    big = tid(db, "Redesign task detail page")
    r2 = manager.post("/api/ai/chat", json={"message": f"break down #{big}"}).json()
    assert r2["proposals"][0]["kind"] == "create_subtasks"
    res = manager.post(f"/api/ai/proposals/{r2['proposals'][0]['id']}/confirm").json()
    assert len(res["result"]["task_ids"]) == 5


def test_data_minimisation():
    s = redact("mail priya@example.com or call +91 98450 12345, key sk-abcdefghijklmnop1234, acct 123456789012")
    assert "@" not in s and "98450" not in s and "sk-" not in s and "123456789012" not in s


def test_llm_receives_no_emails(manager):
    fake = ScriptedLLM([LLMResponse(tool_calls=[ToolCall("a", "list_people", {})]), LLMResponse(text="ok")])
    set_provider_override(fake)
    manager.post("/api/ai/chat", json={"message": "who is on my team? my email is asha@corp.com"})
    sent = str(fake.calls)
    assert "@example.com" not in sent and "asha@corp.com" not in sent


def test_provider_adapters_parse_tool_calls(monkeypatch):
    """OpenAI-compatible and Anthropic adapters translate tool calls both ways (no network)."""
    import app.ai.llm as llm
    sent = {}

    class R:
        def __init__(self, data): self.status_code, self._d, self.text = 200, data, ""
        def json(self): return self._d

    def fake_post(url, json, headers, timeout):
        sent["url"], sent["body"], sent["headers"] = url, json, headers
        if "anthropic" in url:
            return R({"content": [{"type": "text", "text": "Checking"},
                                  {"type": "tool_use", "id": "tu1", "name": "get_task", "input": {"task_id": 3}}]})
        return R({"choices": [{"message": {"content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "get_task", "arguments": "{\"task_id\": 3}"}}]}}]})

    monkeypatch.setattr(llm.httpx, "post", fake_post)
    tools = [{"name": "get_task", "description": "d", "parameters": {"type": "object", "properties": {}}}]
    hist = [{"role": "user", "content": "hi"},
            {"role": "assistant", "content": "", "tool_calls": [ToolCall("c0", "list_tasks", {})]},
            {"role": "tool", "tool_call_id": "c0", "name": "list_tasks", "content": "{}"}]

    o = llm.OpenAICompatible("https://api.openai.com/v1", "sk-test", "m").chat("sys", hist, tools)
    assert o.tool_calls[0].name == "get_task" and o.tool_calls[0].arguments == {"task_id": 3}
    assert sent["body"]["messages"][0]["role"] == "system" and sent["body"]["messages"][3]["role"] == "tool"
    assert sent["headers"]["Authorization"] == "Bearer sk-test"

    a = llm.Anthropic("", "ak-test", "m").chat("sys", hist, tools)
    assert a.text == "Checking" and a.tool_calls[0].id == "tu1"
    assert sent["body"]["system"] == "sys" and sent["body"]["messages"][2]["content"][0]["type"] == "tool_result"
    assert sent["headers"]["x-api-key"] == "ak-test" and "input_schema" in sent["body"]["tools"][0]
