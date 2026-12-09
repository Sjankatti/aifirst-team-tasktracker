"""Task completion, analysis, local/cloud model settings and the RAG knowledge base."""
import io
import zipfile
from datetime import date, timedelta

from sqlalchemy import select

from app.ai import config_store
from app.ai.llm import Anthropic, LLMResponse, OpenAICompatible, Provider, set_provider_override
from app.ai.tools import TOOLS, ToolContext, call_tool
from app.models import AISetting, KBChunk, KBDocument, Task, TaskCompletion, User
from app.services import knowledge

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def tid(db, title):
    return db.scalar(select(Task.id).where(Task.title == title))


class FakeLLM(Provider):
    name = "fake"

    def __init__(self, text="Summary: fine [1]"):
        self.text, self.prompts = text, []

    def chat(self, system, messages, tools):
        self.prompts.append(messages[-1]["content"])
        return LLMResponse(text=self.text)


class FakeEmbedder(FakeLLM):
    """Bag-of-letters vectors: similar words give similar vectors (enough to test the plumbing)."""

    def embed(self, texts):
        return [[t.lower().count(c) + 0.01 for c in "abcdefghijklmnopqrstuvwxyz"] for t in texts]


# ---------------------------------------------------------------- completion

def test_progress_checklist_and_evidence_gate(manager, priya, db):
    t = tid(db, "Security review of file upload endpoint")
    r = priya.put(f"/api/tasks/{t}/completion", json={"progress_pct": 40})
    assert r.status_code == 200 and r.json()["progress_pct"] == 40 and r.json()["progress_source"] == "manual"
    # only the manager may change the evidence rule
    assert priya.put(f"/api/tasks/{t}/completion", json={"evidence_required": True}).status_code == 403
    assert manager.put(f"/api/tasks/{t}/completion", json={"evidence_required": True}).json()["evidence_required"]
    # checklist drives progress once it exists
    priya.post(f"/api/tasks/{t}/checklist", json={"text": "Review MIME checks"})
    s = priya.post(f"/api/tasks/{t}/checklist", json={"text": "Review size limits"}).json()
    s = priya.patch(f"/api/tasks/{t}/checklist/{s['checklist'][0]['id']}", json={"done": True}).json()
    assert s["progress_pct"] == 50 and s["progress_source"] == "checklist" and not s["can"]["manual_progress"]
    assert priya.put(f"/api/tasks/{t}/completion", json={"progress_pct": 90}).status_code == 409
    # submission is blocked until evidence exists
    r = priya.post(f"/api/tasks/{t}/submit", json={"note": "done"})
    assert r.status_code == 409 and "evidence" in r.json()["detail"].lower()
    r = priya.post(f"/api/tasks/{t}/attachments?filename=certificate.pdf", content=PDF,
                   headers={"Content-Type": "application/pdf"})
    assert r.status_code == 201, r.text
    att = r.json()["attachments"][0]
    assert att["filename"] == "certificate.pdf" and att["size_bytes"] == len(PDF)
    assert priya.post(f"/api/tasks/{t}/submit", json={"note": "done"}).status_code == 200
    # the manager can download it; it is always served as a download
    d = manager.get(f"/api/tasks/{t}/attachments/{att['id']}/download")
    assert d.status_code == 200 and d.content == PDF and d.headers["content-disposition"].startswith("attachment")
    # approval makes it 100 %
    manager.post(f"/api/tasks/{t}/review", json={"decision": "approve", "comment": "ok"})
    assert manager.get(f"/api/tasks/{t}/completion").json()["progress_pct"] == 100


def test_evidence_validation_and_isolation(priya, manager2, db):
    t = tid(db, "Security review of file upload endpoint")
    bad = priya.post(f"/api/tasks/{t}/attachments?filename=run.exe", content=b"MZ....")
    assert bad.status_code == 415
    fake_pdf = priya.post(f"/api/tasks/{t}/attachments?filename=x.pdf", content=b"<html>not a pdf</html>")
    assert fake_pdf.status_code == 415
    assert priya.post(f"/api/tasks/{t}/links", json={"url": "javascript:alert(1)"}).status_code in (422,)
    ok = priya.post(f"/api/tasks/{t}/links", json={"url": "https://coursera.org/verify/ABC123", "note": "Coursera"})
    assert ok.status_code == 201 and ok.json()["attachments"][0]["kind"] == "link"
    # another team's manager cannot see the task or its evidence
    assert manager2.get(f"/api/tasks/{t}/completion").status_code == 404
    assert manager2.post(f"/api/tasks/{t}/links", json={"url": "https://example.com/x"}).status_code == 404


def test_seeded_certificate_tasks_require_evidence(db):
    from app.team_seed import seed_team
    from app.db import Base, engine
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    seed_team(db)
    tasks = db.scalars(select(Task).where(Task.title == "Certificate completion")).all()
    assert tasks and all(db.get(TaskCompletion, t.id).evidence_required for t in tasks)


# ---------------------------------------------------------------- analysis

def test_task_analysis_flags_overdue_work(priya, db):
    t = tid(db, "Migrate reminder jobs to new scheduler")      # 2 days overdue in the demo data
    a = priya.get(f"/api/tasks/{t}/analysis").json()
    assert a["health"] == "Behind" and a["risk_score"] >= 35
    assert any(f["factor"] == "Overdue" for f in a["risk_factors"])
    assert a["next_steps"]


def test_narrative_uses_model_or_builtin(priya, db):
    t = tid(db, "Migrate reminder jobs to new scheduler")
    r = priya.post(f"/api/tasks/{t}/analysis/ai", json={"mode": "auto"}).json()
    assert r["provider"] == "builtin" and "Summary" in r["narrative"]
    fake = FakeLLM("Summary: behind schedule.")
    set_provider_override(fake)
    r = priya.post(f"/api/tasks/{t}/analysis/ai", json={"mode": "cloud"}).json()
    assert r["provider"] == "fake" and r["narrative"] == "Summary: behind schedule."
    assert "priya@example.com" not in fake.prompts[0]          # data minimisation


def test_team_analysis_scope(manager, priya, db):
    m = manager.get("/api/analysis").json()
    people = {p["label"] for p in m["by_person"]}
    assert {"Priya Sharma", "Rahul Verma"} <= people and "Neha Gupta" not in people
    assert m["kpis"]["completed_in_range"] >= 1 and m["at_risk"]
    e = priya.get("/api/analysis").json()
    assert {p["label"] for p in e["by_person"]} == {"Priya Sharma"}
    assert priya.get(f"/api/analysis?user_id={db.scalar(select(User.id).where(User.email == 'rahul@example.com'))}").status_code == 403


# ---------------------------------------------------------------- local / cloud settings

def test_ai_settings_keys_are_encrypted_and_hidden(manager, priya, db):
    assert priya.get("/api/ai/settings").status_code == 403
    body = {"default_mode": "cloud", "cloud_enabled": True, "cloud_kind": "anthropic", "cloud_api_key": "sk-ant-test-1234567890ABCD",
            "local_enabled": True, "local_kind": "ollama", "local_base_url": "http://dgx-lab:11434", "local_model": "llama3.1"}
    r = manager.put("/api/ai/settings", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert "sk-ant" not in r.text and out["cloud"]["key_hint"] == "…ABCD" and out["cloud"]["has_key"]
    row = db.get(AISetting, 1)
    assert "sk-ant" not in row.cloud_api_key_enc and config_store.decrypt(row.cloud_api_key_enc).endswith("ABCD")
    modes = priya.get("/api/ai/modes").json()
    assert modes["local"] and modes["cloud"] and modes["default"] == "cloud"
    # resend without the key: the stored key is kept
    body.pop("cloud_api_key")
    assert manager.put("/api/ai/settings", json=body).json()["cloud"]["key_hint"] == "…ABCD"
    provs = config_store.providers_for(db, "cloud")
    assert isinstance(provs[0], Anthropic) and isinstance(provs[1], OpenAICompatible)
    assert provs[1].base_url == "http://dgx-lab:11434/v1"
    assert [p.name for p in config_store.providers_for(db, "local")] == ["local:llama3.1", "cloud:claude-haiku-5-5"]
    assert config_store.providers_for(db, "builtin") == []


def test_ai_settings_reject_unsafe_addresses(manager):
    for url in ("http://169.254.169.254/latest", "file:///etc/passwd", "http://user:pw@host:11434"):
        r = manager.put("/api/ai/settings", json={"local_enabled": True, "local_base_url": url})
        assert r.status_code == 422, url


def test_chat_mode_without_model_explains(priya):
    r = priya.post("/api/ai/chat", json={"message": "what is overdue?", "mode": "local"}).json()
    assert r["provider"] == "builtin" and "AI settings" in (r["notice"] or "")


# ---------------------------------------------------------------- knowledge base

GUIDE = ("Certificate submission guide\n\nUpload the PDF certificate to the task as evidence. "
         "The certificate must show your full name and the issue date.\n\n"
         "NVIDIA DLI certificates are verified through the learner portal link. Add that link as evidence too.")


def test_knowledge_upload_access_and_cited_answer(manager, priya, manager2, db):
    r = manager.post("/api/kb/documents/text", json={"title": "Certificate guide", "text": GUIDE})
    assert r.status_code == 201 and r.json()["document"]["chunk_count"] >= 1
    priv = priya.post("/api/kb/documents/text", json={"title": "My notes", "text": "Private reminder about my DLI course progress.", "visibility": "private"})
    assert priv.status_code == 201
    # team members see the manager's shared document; another team does not
    assert [d["title"] for d in priya.get("/api/kb/documents").json()["documents"]] == ["My notes", "Certificate guide"]
    assert [d["title"] for d in manager.get("/api/kb/documents").json()["documents"]] == ["Certificate guide"]
    assert manager2.get("/api/kb/documents").json()["documents"] == []
    # without a model: quoted passages with citations
    a = priya.post("/api/kb/ask", json={"question": "How do I submit my certificate?"}).json()
    assert a["provider"] == "builtin" and "[1]" in a["answer"] and a["sources"][0]["title"] == "Certificate guide"
    other = manager2.post("/api/kb/ask", json={"question": "How do I submit my certificate?", "include_tasks": False}).json()
    assert other["sources"] == []
    # with a model: the model writes the answer from the numbered passages
    fake = FakeLLM("Upload the PDF to the task [1].")
    set_provider_override(fake)
    a = priya.post("/api/kb/ask", json={"question": "certificate evidence", "mode": "cloud"}).json()
    assert a["provider"] == "fake" and a["answer"].startswith("Upload") and "[1] (Certificate guide)" in fake.prompts[0]


def test_retrieval_respects_task_visibility(priya, db):
    priya_user = db.scalar(select(User).where(User.email == "priya@example.com"))
    found = knowledge.retrieve(db, priya_user, "facilities contracts renew", k=10)
    assert not any("Renew facilities contracts" in p["title"] for p in found)     # Neha's task, other team
    found = knowledge.retrieve(db, priya_user, "reminder scheduler legacy job", k=5)
    assert found and found[0]["title"].startswith("Task #") and "scheduler" in found[0]["title"]


def test_document_formats_and_delete_rules(manager, priya):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                   "<w:body><w:p><w:r><w:t>Leave policy: apply in the HR portal two weeks ahead.</w:t></w:r></w:p></w:body></w:document>")
    r = priya.post("/api/kb/documents?filename=policy.docx&title=Leave%20policy", content=buf.getvalue())
    assert r.status_code == 201, r.text
    doc_id = r.json()["document"]["id"]
    assert "HR portal" in priya.get(f"/api/kb/documents/{doc_id}").json()["preview"][0]
    assert priya.post("/api/kb/documents?filename=x.exe", content=b"MZ").status_code == 415
    assert priya.post("/api/kb/documents?filename=scan.pdf", content=b"not a pdf at all").status_code == 415
    # her manager may delete it; a teammate's own document stays hers
    assert manager.delete(f"/api/kb/documents/{doc_id}").status_code == 200


def test_embeddings_hybrid_search_and_assistant_tool(manager, priya, db):
    manager.put("/api/ai/settings", json={"local_enabled": True, "local_base_url": "http://gpu-box:11434",
                                          "embed_source": "local", "embed_model": "nomic-embed-text"})
    set_provider_override(FakeEmbedder())
    manager.post("/api/kb/documents/text", json={"title": "Certificate guide", "text": GUIDE})
    doc = db.scalar(select(KBDocument))
    assert doc.embedded and doc.embed_model == "nomic-embed-text"
    assert all(c.embedding for c in db.scalars(select(KBChunk)))
    priya_user = db.scalar(select(User).where(User.email == "priya@example.com"))
    assert knowledge.retrieve(db, priya_user, "certificate evidence", include_tasks=False)[0]["title"] == "Certificate guide"
    assert "search_knowledge" in TOOLS
    res = call_tool(ToolContext(db=db, user=priya_user), "search_knowledge", {"query": "NVIDIA certificate link"})
    assert res["passages"] and res["passages"][0]["source"] == "Certificate guide"
