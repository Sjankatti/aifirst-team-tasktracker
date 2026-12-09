/* AI FIRST Team front end: knowledge base (RAG): ask questions with cited answers, manage documents.
   Classic script; see index.html for load order. */
"use strict";

/* Render an answer as text, turning [n] into links to the numbered sources below it. */
function renderAnswerText(text, sourceCount) {
  return esc(text).replace(/\[(\d{1,2})\]/g, (m, n) => (Number(n) >= 1 && Number(n) <= sourceCount ? `<a class="cite" href="#src-${n}" data-cite="${n}">${n}</a>` : m));
}

async function pageKnowledge() {
  const d = await api("GET", "/api/kb/documents");
  if (!S.aiModes) await loadAIModes();
  main().innerHTML = `<div class="page-head"><div><h1>Knowledge</h1><p class="muted">Ask questions about the team's guides, policies and past tasks. Answers cite their sources.</p></div></div>
    <section class="card ask-box" aria-labelledby="h-ask"><h2 id="h-ask">Ask</h2>
      <form id="askForm" novalidate>
        <div class="field"><label for="askQ">Your question</label>
          <textarea id="askQ" name="question" required minlength="2" maxlength="1000" placeholder="e.g. How do I submit my NVIDIA DLI certificate?"></textarea></div>
        <div class="inline-form">
          <label class="check"><input type="checkbox" name="include_tasks" checked> Also search tasks I can see</label>
          <span class="small muted">Answer by: ${esc(aiModeLabel(getAIMode()))} <a href="#" id="changeMode">(change in the assistant)</a></span>
          <button class="btn btn-primary" type="submit" id="askBtn">Ask</button></div>
      </form>
      <div id="askOut" aria-live="polite"></div>
    </section><br>
    <section class="card" aria-labelledby="h-docs"><h2 id="h-docs">Documents <span class="count">${d.documents.length}</span></h2>
      <p class="small muted">Search: ${d.embeddings.on ? `keywords + meaning (${esc(d.embeddings.model)})` : "keywords"}${d.embeddings.on && d.embeddings.missing
        ? ` · ${d.embeddings.missing} document(s) not yet indexed for meaning search${isMgr() ? ` <button class="btn btn-sm" id="reindex">Index now</button>` : ""}` : ""}</p>
      ${d.documents.length ? `<div class="table-wrap"><table><caption class="sr-only">Knowledge documents</caption><thead><tr><th>Title</th><th>Shared with</th><th>Added by</th><th class="num">Parts</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>
        ${d.documents.map((x) => `<tr><td><strong>${esc(x.title)}</strong><div class="small muted">${esc(x.filename)} · ${fmtBytes(x.size_bytes)} · ${fmtDate(x.created_at)}${x.embedded ? " · meaning search ✓" : ""}</div></td>
          <td>${x.visibility === "team" ? "Team" : "Only me"}</td><td>${esc(x.owner || "")}</td><td class="num">${x.chunk_count}</td>
          <td class="row-actions"><button class="btn btn-sm" data-preview="${x.id}">Preview</button>${x.can_delete ? ` <button class="btn btn-sm btn-danger" data-del-doc="${x.id}" data-title="${esc(x.title)}">Delete</button>` : ""}</td></tr>`).join("")}
        </tbody></table></div>` : emptyHtml("📚", "No documents yet. Add a guide, policy or FAQ below.")}
      <div class="grid grid-2">
        <form id="docForm" class="drop" novalidate><label for="docFile"><strong>Upload a document</strong></label>
          <p class="small muted" id="docHint">${d.limits.types.map((x) => x.toUpperCase()).join(", ")} · up to ${fmtBytes(d.limits.max_bytes)} · scanned PDFs need OCR first</p>
          <input id="docFile" name="file" type="file" required aria-describedby="docHint" accept="${d.limits.types.map((x) => "." + x).join(",")}">
          <div class="field"><label for="docTitle" class="sr-only">Title</label><input id="docTitle" name="title" maxlength="200" placeholder="Title (optional)"></div>
          <div class="field"><label for="docVis">Share with</label><select id="docVis" name="visibility"><option value="team">My team</option><option value="private">Only me</option></select></div>
          <button class="btn btn-primary btn-sm" type="submit" id="docUpload">Upload</button></form>
        <form id="noteForm" class="drop" novalidate><label for="noteTitle"><strong>Write a note</strong></label>
          <p class="small muted">Paste a procedure, FAQ or meeting decision.</p>
          <div class="field"><input id="noteTitle" name="title" required minlength="2" maxlength="200" placeholder="Title"></div>
          <div class="field"><label for="noteText" class="sr-only">Text</label><textarea id="noteText" name="text" required minlength="20" maxlength="200000" rows="4" placeholder="Text"></textarea></div>
          <div class="field"><label for="noteVis">Share with</label><select id="noteVis" name="visibility"><option value="team">My team</option><option value="private">Only me</option></select></div>
          <button class="btn btn-sm" type="submit" id="noteAdd">Save note</button></form>
      </div>
    </section>`;

  $("#changeMode").addEventListener("click", (ev) => { ev.preventDefault(); toggleAssistant(true); $("#aiMode")?.focus(); });
  $("#askForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    const out = $("#askOut");
    try {
      const r = await withBusy($("#askBtn"), () => api("POST", "/api/kb/ask", { question: f.question.value.trim(), include_tasks: f.include_tasks.checked, mode: getAIMode() }));
      out.innerHTML = `<div class="answer"><div class="answer-text">${renderAnswerText(r.answer, r.sources.length)}</div>
        <p class="provider-tag">Answered by: ${esc(providerLabel(r.provider))}</p>
        ${r.sources.length ? `<h3>Sources</h3><ol class="source-list">${r.sources.map((s) => `<li id="src-${s.n}"><div class="src-head"><span class="cite">${s.n}</span>
          <span class="doc-badge">${s.source_type === "task" ? "Task" : "Document"}</span>
          ${s.task_id ? `<a href="#/tasks/${s.task_id}">${esc(s.title)}</a>` : `<strong>${esc(s.title)}</strong>`}</div>
          <div class="snippet">${esc(s.snippet)}${s.snippet.length >= 400 ? "…" : ""}</div></li>`).join("")}</ol>` : ""}</div>`;
      $$("[data-cite]", out).forEach((a) => a.addEventListener("click", (e2) => { e2.preventDefault(); $(`#src-${a.dataset.cite}`, out)?.scrollIntoView({ block: "center" }); }));
    } catch (e) { out.innerHTML = errorHtml(e, false); }
  });
  const docForm = $("#docForm");
  docForm.addEventListener("submit", async (ev) => {
    ev.preventDefault(); if (!validateForm(docForm)) return;
    const file = docForm.file.files[0];
    if (file.size > d.limits.max_bytes) { formError(docForm, `That file is ${fmtBytes(file.size)}; the limit is ${fmtBytes(d.limits.max_bytes)}.`); return; }
    const qs = new URLSearchParams({ filename: file.name, title: docForm.title.value.trim(), visibility: docForm.visibility.value });
    try {
      const r = await withBusy($("#docUpload"), () => apiUpload(`/api/kb/documents?${qs}`, file));
      toast(`Added "${r.document.title}" (${r.document.chunk_count} parts)`); if (r.warning) toast(r.warning, "error");
      pageKnowledge();
    } catch (e) { formError(docForm, e.message); }
  });
  $("#noteForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    try {
      const r = await withBusy($("#noteAdd"), () => api("POST", "/api/kb/documents/text", { title: f.title.value.trim(), text: f.text.value, visibility: f.visibility.value }));
      toast(`Saved "${r.document.title}"`); if (r.warning) toast(r.warning, "error");
      pageKnowledge();
    } catch (e) { formError(f, e.message); }
  });
  $$("[data-preview]").forEach((b) => b.addEventListener("click", async () => {
    try {
      const doc = await api("GET", `/api/kb/documents/${b.dataset.preview}`);
      openDialog({ title: doc.title, wide: true, body: `<p class="small muted">${esc(doc.filename)} · ${doc.chunk_count} parts · added by ${esc(doc.owner || "")}</p>
        ${doc.preview.map((p) => `<div class="snippet answer-text card">${esc(p)}</div>`).join("<br>")}${doc.chunk_count > doc.preview.length ? `<p class="small muted">Showing the first ${doc.preview.length} parts.</p>` : ""}` });
    } catch (e) { toast(e.message, "error"); }
  }));
  $$("[data-del-doc]").forEach((b) => b.addEventListener("click", () => openDialog({ title: `Delete "${b.dataset.title}"?`, submitLabel: "Delete", danger: true,
    body: `<p>The document is removed from the knowledge base for everyone it was shared with. This cannot be undone.</p>`,
    onSubmit: async () => { await api("DELETE", `/api/kb/documents/${b.dataset.delDoc}`); toast("Document deleted"); pageKnowledge(); } })));
  $("#reindex")?.addEventListener("click", async (ev) => {
    try { const r = await withBusy(ev.currentTarget, () => api("POST", "/api/kb/reindex")); toast(r.warning || `Indexed ${r.documents_indexed} document(s); ${r.remaining} left`, r.warning ? "error" : "success"); pageKnowledge(); }
    catch (e) { toast(e.message, "error"); }
  });
}
