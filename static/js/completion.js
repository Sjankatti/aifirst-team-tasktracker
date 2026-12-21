/* AI FIRST Team front end: task completion (progress, checklist, evidence) and task analysis panels.
   Rendered inside the task detail page by renderTaskExtras(). Classic script; see index.html for load order. */
"use strict";

/* Upload a file as the raw request body (no multipart), with the session's CSRF token. */
async function apiUpload(path, file) {
  let res;
  try {
    res = await fetch(path, { method: "POST", credentials: "same-origin", body: file,
      headers: { Accept: "application/json", "Content-Type": file.type || "application/octet-stream", "X-CSRF-Token": S.csrf || "" } });
  } catch { throw new Error("Network error — check your connection and try again."); }
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) throw new Error((data && typeof data.detail === "string" && data.detail) || `Upload failed (${res.status})`);
  return data;
}

/* Progress bars: widths are set through the DOM because the CSP forbids inline style attributes. */
function progressBar(pct, { expected = null, ok = false, label = "Progress" } = {}) {
  return `<div class="progress ${ok ? "p-ok" : ""}" role="progressbar" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}">
    <span data-w="${pct}"></span>${expected != null ? `<i class="expected" data-left="${expected}" title="Expected by today: ${expected}%"></i>` : ""}</div>`;
}
function applyBars(root = document) {
  $$(".progress > span[data-w]", root).forEach((el) => (el.style.width = `${Math.max(0, Math.min(100, Number(el.dataset.w)))}%`));
  $$(".progress > .expected[data-left]", root).forEach((el) => (el.style.left = `calc(${Math.max(0, Math.min(100, Number(el.dataset.left)))}% - 1px)`));
}
const healthChip = (h) => `<span class="health h-${esc(String(h).toLowerCase().replace(/\s+/g, "-"))}">${esc(h)}</span>`;
const fmtBytes = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n >= 1e3 ? `${Math.round(n / 1e3)} KB` : `${n} B`);
const fileIcon = (a) => (a.kind === "link" ? "🔗" : a.content_type.startsWith("image/") ? "🖼" : a.content_type === "application/pdf" ? "📄" : "📎");

async function renderTaskExtras(t, refreshTask) {
  const host = $("#taskExtras");
  if (!host) return;
  host.innerHTML = `<section class="card" aria-labelledby="h-compl" id="complCard">${loadingHtml("Loading completion…")}</section>
    <section class="card" aria-labelledby="h-time" id="timeCard">${loadingHtml("Loading time log…")}</section>
    <section class="card" aria-labelledby="h-repeat" id="repeatCard">${loadingHtml("Loading…")}</section>
    <section class="card" aria-labelledby="h-anal" id="analCard">${loadingHtml("Analysing…")}</section>`;
  try { await renderCompletion(t, refreshTask); } catch (e) { $("#complCard").innerHTML = errorHtml(e, false); }
  try { await renderTimeLog(t, refreshTask); } catch (e) { $("#timeCard").innerHTML = errorHtml(e, false); }
  try { await renderRecurrence(t, refreshTask); } catch (e) { const c = $("#repeatCard"); if (c) c.innerHTML = errorHtml(e, false); }
  try { await renderAnalysis(t); } catch (e) { $("#analCard").innerHTML = errorHtml(e, false); }
}

/* ---------------------------------------------------------------- completion card */
async function renderCompletion(t, refreshTask, c = null) {
  c = c || await api("GET", `/api/tasks/${t.id}/completion`);
  const card = $("#complCard");
  const sourceText = { approved: "Approved by the manager", checklist: `From the checklist (${c.checklist.filter((i) => i.done).length} of ${c.checklist.length} ticked)`, manual: "Set by hand" }[c.progress_source];
  card.innerHTML = `<h2 id="h-compl">Completion</h2>
    <div class="progress-row">${progressBar(c.progress_pct, { ok: c.progress_pct === 100, label: "Task progress" })}<span class="progress-num">${c.progress_pct}%</span></div>
    <p class="small muted">${esc(sourceText)}${c.updated_by && c.progress_source === "manual" ? ` · last set by ${esc(c.updated_by)}` : ""}</p>
    ${c.can.manual_progress ? `<form id="pctForm" class="inline-form" novalidate><div class="field"><label for="pctRange">Update progress</label>
      <input id="pctRange" class="pct" name="progress_pct" type="range" min="0" max="100" step="5" value="${c.manual_progress_pct}" aria-describedby="pctOut"></div>
      <output id="pctOut" class="progress-num" for="pctRange">${c.manual_progress_pct}%</output><button class="btn btn-sm" type="submit" id="pctSave">Save</button></form>` : ""}

    <h3>Checklist <span class="count">${c.checklist.length}</span></h3>
    ${c.checklist.length ? `<ul class="checklist">${c.checklist.map((i) => `<li>
      <label><input type="checkbox" data-check="${i.id}" ${i.done ? "checked" : ""} ${c.can.edit ? "" : "disabled"}>
        <span class="${i.done ? "done-text" : ""}">${esc(i.text)}</span></label>
      ${i.done ? `<span class="small muted">${esc(i.done_by || "")}</span>` : ""}
      ${c.can.edit ? `<button class="btn btn-sm" data-del-check="${i.id}" aria-label="Remove checklist item: ${esc(i.text)}">✕</button>` : ""}</li>`).join("")}</ul>`
      : `<p class="small muted">${c.can.edit ? "Add the steps needed to finish. Progress then follows the ticked items." : "No checklist."}</p>`}
    ${c.can.edit ? `<form id="checkForm" class="inline-form" novalidate><div class="field"><label for="checkText" class="sr-only">New checklist item</label>
      <input id="checkText" name="text" required maxlength="300" placeholder="e.g. Finish module 3 and pass the quiz"></div>
      <button class="btn btn-sm" type="submit" id="checkAdd">Add item</button></form>` : ""}

    <h3>Evidence <span class="count">${c.attachments.length}</span></h3>
    ${c.evidence_required ? `<p class="callout ${c.evidence_missing ? "callout-warn" : ""} req-banner" role="status">${c.evidence_missing
      ? "<strong>Evidence required.</strong> Add the certificate file or a link to it before submitting for approval."
      : "<strong>Evidence required</strong> — provided."}</p>` : ""}
    ${c.attachments.length ? `<ul class="evidence-list">${c.attachments.map((a) => `<li class="evidence-item">
      <span class="ev-icon" aria-hidden="true">${fileIcon(a)}</span>
      <div class="ev-main">${a.kind === "link"
        ? `<a href="${esc(a.url)}" target="_blank" rel="noopener noreferrer nofollow">${esc(a.url)}</a>`
        : `<a href="/api/tasks/${t.id}/attachments/${a.id}/download" download>${esc(a.filename)}</a> <span class="small muted">${fmtBytes(a.size_bytes)}</span>`}
        <div class="small muted">${a.note ? `${esc(a.note)} · ` : ""}${esc(a.uploader || "")} · ${fmtDateTime(a.created_at)}</div></div>
      ${a.can_delete ? `<button class="btn btn-sm" data-del-att="${a.id}" aria-label="Remove evidence ${esc(a.filename)}">Remove</button>` : ""}</li>`).join("")}</ul>`
      : `<p class="small muted">No evidence yet.</p>`}
    ${c.can.edit ? `<div class="grid grid-2">
      <form id="fileForm" class="drop" novalidate><label for="evFile"><strong>Upload a file</strong></label>
        <p class="small muted" id="evFileHint">PDF, image, Word, Excel, PowerPoint or text · up to ${fmtBytes(c.limits.max_file_bytes)}</p>
        <input id="evFile" name="file" type="file" required aria-describedby="evFileHint" accept="${c.limits.allowed_extensions.map((x) => "." + x).join(",")}">
        <div class="field"><label for="evNote" class="sr-only">Note</label><input id="evNote" name="note" maxlength="300" placeholder="Note (optional), e.g. NVIDIA DLI – Fundamentals of Deep Learning"></div>
        <button class="btn btn-primary btn-sm" type="submit" id="evUpload">Upload</button></form>
      <form id="linkForm" class="drop" novalidate><label for="evUrl"><strong>Add a link</strong></label>
        <p class="small muted">For example the verification page of an online certificate.</p>
        <input id="evUrl" name="url" type="url" required maxlength="1000" placeholder="https://…">
        <div class="field"><label for="evLinkNote" class="sr-only">Note</label><input id="evLinkNote" name="note" maxlength="300" placeholder="Note (optional)"></div>
        <button class="btn btn-sm" type="submit" id="evLinkAdd">Add link</button></form></div>` : ""}
    ${c.can.set_requirement ? `<p class="small"><label class="check"><input type="checkbox" id="evReq" ${c.evidence_required ? "checked" : ""}> Require evidence before this task can be submitted</label></p>` : ""}`;
  applyBars(card);

  const rerender = (state) => renderCompletion(t, refreshTask, state).then(() => renderAnalysis(t)).catch((e) => toast(e.message, "error"));
  const range = $("#pctRange", card);
  if (range) range.addEventListener("input", () => ($("#pctOut", card).textContent = `${range.value}%`));
  $("#pctForm", card)?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    try { rerender(await withBusy($("#pctSave", card), () => api("PUT", `/api/tasks/${t.id}/completion`, { progress_pct: Number(range.value) }))); toast("Progress saved"); }
    catch (e) { formError(ev.target, e.message); }
  });
  $("#checkForm", card)?.addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    try { rerender(await withBusy($("#checkAdd", card), () => api("POST", `/api/tasks/${t.id}/checklist`, { text: f.text.value }))); }
    catch (e) { formError(f, e.message); }
  });
  $$("[data-check]", card).forEach((cb) => cb.addEventListener("change", async () => {
    cb.disabled = true;
    try { rerender(await api("PATCH", `/api/tasks/${t.id}/checklist/${cb.dataset.check}`, { done: cb.checked })); }
    catch (e) { cb.checked = !cb.checked; cb.disabled = false; toast(e.message, "error"); }
  }));
  $$("[data-del-check]", card).forEach((b) => b.addEventListener("click", async () => {
    try { rerender(await withBusy(b, () => api("DELETE", `/api/tasks/${t.id}/checklist/${b.dataset.delCheck}`))); }
    catch (e) { toast(e.message, "error"); }
  }));
  const fileForm = $("#fileForm", card);
  if (fileForm) {
    ["dragenter", "dragover"].forEach((n) => fileForm.addEventListener(n, (ev) => { ev.preventDefault(); fileForm.classList.add("drag"); }));
    ["dragleave", "drop"].forEach((n) => fileForm.addEventListener(n, () => fileForm.classList.remove("drag")));
    fileForm.addEventListener("drop", (ev) => { ev.preventDefault(); if (ev.dataTransfer.files[0]) { $("#evFile", card).files = ev.dataTransfer.files; } });
    fileForm.addEventListener("submit", async (ev) => {
      ev.preventDefault(); if (!validateForm(fileForm)) return;
      const file = fileForm.file.files[0];
      if (file.size > c.limits.max_file_bytes) { formError(fileForm, `That file is ${fmtBytes(file.size)}; the limit is ${fmtBytes(c.limits.max_file_bytes)}.`); return; }
      const qs = new URLSearchParams({ filename: file.name, note: fileForm.note.value });
      try { rerender(await withBusy($("#evUpload", card), () => apiUpload(`/api/tasks/${t.id}/attachments?${qs}`, file))); toast("Evidence uploaded"); }
      catch (e) { formError(fileForm, e.message); }
    });
  }
  $("#linkForm", card)?.addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    try { rerender(await withBusy($("#evLinkAdd", card), () => api("POST", `/api/tasks/${t.id}/links`, { url: f.url.value, note: f.note.value }))); toast("Link added"); }
    catch (e) { formError(f, e.message); }
  });
  $$("[data-del-att]", card).forEach((b) => b.addEventListener("click", async () => {
    try { rerender(await withBusy(b, () => api("DELETE", `/api/tasks/${t.id}/attachments/${b.dataset.delAtt}`))); toast("Evidence removed"); }
    catch (e) { toast(e.message, "error"); }
  }));
  $("#evReq", card)?.addEventListener("change", async (ev) => {
    try { rerender(await api("PUT", `/api/tasks/${t.id}/completion`, { evidence_required: ev.target.checked })); toast(ev.target.checked ? "Evidence is now required" : "Evidence is no longer required"); }
    catch (e) { ev.target.checked = !ev.target.checked; toast(e.message, "error"); }
  });
}

/* ---------------------------------------------------------------- analysis card */
async function renderAnalysis(t) {
  const a = await api("GET", `/api/tasks/${t.id}/analysis`);
  const card = $("#analCard");
  if (!card) return;
  const m = (label, value) => `<div class="metric"><div class="m-label">${esc(label)}</div><div class="m-value">${value}</div></div>`;
  const sch = a.schedule;
  card.innerHTML = `<h2 id="h-anal">Analysis</h2>
    <div class="progress-row">${healthChip(a.health)}${a.status === "approved" ? "" : `<div class="risk-meter" title="Risk score ${a.risk_score} of 100">
      <span class="small">Risk</span>${progressBar(a.risk_score, { label: "Risk score" })}<strong>${a.risk_score}</strong></div>`}</div>
    ${a.expected_progress_pct != null ? `<div class="progress-row">${progressBar(a.progress_pct, { expected: a.expected_progress_pct, label: "Progress against time used" })}<span class="progress-num">${a.progress_pct}%</span></div>
      <p class="small muted">Black marker: progress expected by today (${a.expected_progress_pct}% of the time between start and due date has passed).</p>` : ""}
    <div class="metric-grid">
      ${m("Time left", sch.days_left == null ? "No due date" : sch.days_left < 0 ? `${-sch.days_left} days overdue` : `${sch.days_left} days`)}
      ${m("Forecast finish", a.forecast ? `${fmtDate(a.forecast.date)}${a.forecast.days_late ? ` <span class="danger-text small">+${a.forecast.days_late}d</span>` : ""}` : a.status === "approved" ? `Done in ${a.cycle_days ?? "?"} days` : "—")}
      ${m("Effort (h)", `${a.effort.actual_hours ?? "—"} / ${a.effort.estimated_hours ?? "—"}${a.effort.variance_pct != null ? ` <span class="small">${a.effort.variance_pct > 0 ? "+" : ""}${a.effort.variance_pct}%</span>` : ""}`)}
      ${m("Checklist", a.checklist.total ? `${a.checklist.done}/${a.checklist.total}` : "—")}
      ${m("Evidence", a.evidence.required ? (a.evidence.count ? `${a.evidence.count} ✓` : `<span class="danger-text">missing</span>`) : a.evidence.count || "—")}
      ${m("Blocked", a.blockers.times_blocked ? `${a.blockers.times_blocked}× · ${a.blockers.total_blocked_days}d` : "never")}
      ${m("Review rounds", a.reviews.submissions ? `${a.reviews.submissions}${a.reviews.changes_requested ? ` (${a.reviews.changes_requested} rework)` : ""}` : "—")}
      ${m("Last activity", a.activity.idle_days == null ? "—" : a.activity.idle_days === 0 ? "today" : `${a.activity.idle_days} days ago`)}
    </div>
    ${a.risk_factors.length && a.status !== "approved" ? `<h3>Why</h3><ul class="factor-list">${a.risk_factors.map((f) => `<li><strong>${esc(f.factor)}</strong> — ${esc(f.detail)}</li>`).join("")}</ul>` : ""}
    ${a.next_steps.length ? `<h3>Suggested next steps</h3><ul class="factor-list">${a.next_steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
    <div class="action-bar"><button class="btn btn-ai btn-sm" id="aiAnalyse">✦ Explain with AI</button> <span class="small muted">Uses: ${esc(aiModeLabel(getAIMode()))}</span></div>
    <div id="aiNarrative" aria-live="polite"></div>`;
  applyBars(card);
  $("#aiAnalyse", card).addEventListener("click", async (ev) => {
    const out = $("#aiNarrative", card);
    try {
      const r = await withBusy(ev.currentTarget, () => api("POST", `/api/tasks/${t.id}/analysis/ai`, { mode: getAIMode() }));
      out.innerHTML = `<div class="narrative">${esc(r.narrative)}</div><p class="provider-tag">Written by: ${esc(providerLabel(r.provider))}${r.similar_tasks.length
        ? ` · compared with ${r.similar_tasks.map((s) => `<a href="#/tasks/${s.task_id}">#${s.task_id}</a>`).join(", ")}` : ""}</p>`;
    } catch (e) { out.innerHTML = errorHtml(e, false); }
  });
}
