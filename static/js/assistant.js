/* AI FIRST Team (TaskTracker) front end: AI assistant, routes and start-up. Classic scripts loaded in order (see index.html). */
"use strict";

/* ---------------------------------------------------------------- assistant */
function toggleAssistant(open) {
  const panel = $("#assistant");
  const willOpen = open ?? panel.hidden;
  panel.hidden = !willOpen;
  $("#assistantToggle").setAttribute("aria-expanded", String(willOpen));
  if (willOpen) {
    if (!S.aiModes) loadAIModes();
    if (!$("#chatLog").children.length) addMsg("assistant", `Hi ${S.user.full_name.split(" ")[0]}! I can draft tasks, break work down, summarise your day, spot overdue work, workload conflicts and recurring blockers, and draft reminders. I'll always ask you to confirm before anything changes.`);
    renderQuickPrompts();
    $("#chatInput").focus();
  } else $("#assistantToggle").focus();
}

function renderQuickPrompts() {
  if (!S.user) return;
  const qp = [["What's outstanding today?", "Summarise what's outstanding for me today."], ["Overdue tasks", "Which tasks are overdue?"], ["Recurring blockers", "What are the recurring blockers in the last 30 days?"]];
  if (isMgr()) qp.splice(1, 0, ["Workload conflicts", "Are there any workload conflicts in my team over the next 7 days?"]);
  if (S.ctxTaskId) {
    qp.unshift(["Break down this task", `Break down task #${S.ctxTaskId} into suggested subtasks.`]);
    qp.unshift(["Draft a reminder", `Draft a reminder about task #${S.ctxTaskId}.`]);
    if (S.ctxCanReview) qp.unshift(["Review brief", `Give me a neutral review brief for the submission on task #${S.ctxTaskId} with suggested review questions.`]);
  }
  $("#quickPrompts").innerHTML = qp.map(([l, m]) => `<button type="button" data-prompt="${esc(m)}">${esc(l)}</button>`).join("");
  $$("#quickPrompts button").forEach((b) => b.addEventListener("click", () => askAssistant(b.dataset.prompt)));
}

function addMsg(role, text) {
  const el = document.createElement("div");
  el.className = `msg msg-${role}`;
  // Model output is rendered as text (never HTML). Light **bold** support via safe DOM nodes.
  text.split(/(\*\*[^*]+\*\*)/).forEach((part) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) { const b = document.createElement("strong"); b.textContent = part.slice(2, -2); el.appendChild(b); }
    else el.appendChild(document.createTextNode(part));
  });
  if (role === "assistant") el.setAttribute("aria-label", "Assistant");
  $("#chatLog").appendChild(el);
  el.scrollIntoView({ block: "end" });
  return el;
}

function proposalCard(p) {
  const el = document.createElement("div");
  el.className = "proposal"; el.dataset.pid = p.id;
  const pl = p.payload;
  let fields = "";
  const people = S.people?.people || [];
  if (p.kind === "create_task") {
    fields = `<div class="field"><label for="pt-${p.id}">Title</label><input id="pt-${p.id}" name="title" value="${esc(pl.title)}" required minlength="3" maxlength="200"></div>
      <div class="form-grid"><div class="field"><label for="pd-${p.id}">Due date</label><input id="pd-${p.id}" name="due_date" type="date" value="${esc(pl.due_date || "")}"></div>
      <div class="field"><label for="pp-${p.id}">Priority</label><select id="pp-${p.id}" name="priority">${["low", "medium", "high", "urgent"].map((x) => `<option ${pl.priority === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
      <div class="field"><label for="pe-${p.id}">Estimate (h)</label><input id="pe-${p.id}" name="estimated_hours" type="number" min="0" step="0.5" value="${pl.estimated_hours ?? ""}"></div>
      <div class="field"><label for="pc-${p.id}">Category</label><input id="pc-${p.id}" name="category" value="${esc(pl.category || "General")}" required></div>
      ${isMgr() ? `<div class="field"><label for="pa-${p.id}">Assignee</label><select id="pa-${p.id}" name="assignee_id"><option value="">Unassigned</option>${people.filter((u) => S.people.assignable_ids.includes(u.id)).map((u) => `<option value="${u.id}" ${pl.assignee_id === u.id ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select></div>` : ""}</div>
      ${pl.description ? `<details><summary class="small">Description</summary><p class="small desc">${esc(pl.description)}</p></details>` : ""}`;
  } else if (p.kind === "send_notification") {
    fields = `<div class="field"><label for="ns-${p.id}">Subject</label><input id="ns-${p.id}" name="subject" value="${esc(pl.subject)}" required minlength="3" maxlength="150"></div>
      <div class="field"><label for="nm-${p.id}">Message</label><textarea id="nm-${p.id}" name="message" required minlength="3" maxlength="2000">${esc(pl.message)}</textarea></div>`;
  } else if (p.kind === "add_comment") {
    fields = `<div class="field"><label for="cb-${p.id}">Note</label><textarea id="cb-${p.id}" name="body" required maxlength="3000">${esc(pl.body)}</textarea></div>`;
  } else if (p.kind === "create_subtasks") {
    fields = `<ul>${pl.subtasks.map((s) => `<li>${esc(s.title)}${s.estimated_hours ? ` (${s.estimated_hours}h)` : ""}${s.due_date ? ` — due ${fmtDate(s.due_date)}` : ""}</li>`).join("")}</ul>`;
  }
  el.innerHTML = `<h3>✦ Proposed: ${esc(p.kind.replace(/_/g, " "))}</h3><p class="small">${esc(p.summary)}</p>
    ${p.rationale ? `<p class="small muted">Why: ${esc(p.rationale)}</p>` : ""}
    <form novalidate id="pf-${p.id}">${fields}<div class="action-bar"><button class="btn btn-primary btn-sm" type="submit">Confirm</button><button class="btn btn-sm" type="button" data-discard>Discard</button></div></form>`;
  const form = $("form", el);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (!validateForm(form)) return;
    let edited = null;
    if (["create_task", "send_notification", "add_comment"].includes(p.kind)) {
      edited = {};
      $$("input, select, textarea", form).forEach((i) => {
        if (!i.name) return;
        let v = i.value;
        if (i.type === "number" || i.name === "assignee_id") v = v === "" ? null : Number(v);
        else if (i.type === "date") v = v || null;
        edited[i.name] = v;
      });
    }
    try {
      const r = await withBusy($("button[type=submit]", form), () => api("POST", `/api/ai/proposals/${p.id}/confirm`, { payload: edited }));
      const res = r.result || {};
      el.classList.add("done");
      const link = res.task_id ? `<a href="#/tasks/${res.task_id}">Open task #${res.task_id}</a>` : res.task_ids ? `${res.task_ids.length} subtasks created` : res.recipient ? `Sent to ${esc(res.recipient)}` : "Done";
      form.innerHTML = `<p class="small"><strong>✔ Confirmed.</strong> ${link}</p>`;
      toast("Confirmed and saved");
      refreshCounts();
      if (location.hash.startsWith("#/tasks") || location.hash.startsWith("#/today")) router();
    } catch (e) { formError(form, e.message); }
  });
  $("[data-discard]", el).addEventListener("click", async () => {
    try { await api("POST", `/api/ai/proposals/${p.id}/discard`); el.classList.add("done"); form.innerHTML = `<p class="small muted">Discarded — nothing was changed.</p>`; }
    catch (e) { formError(form, e.message); }
  });
  return el;
}

async function askAssistant(message) {
  if ($("#assistant").hidden) toggleAssistant(true);
  const msg = (message ?? $("#chatInput").value).trim();
  if (!msg) return;
  $("#chatInput").value = "";
  addMsg("user", msg);
  const thinking = addMsg("assistant", "Thinking…");
  thinking.setAttribute("aria-busy", "true");
  $("#chatSend").disabled = true;
  try {
    await getPeople();
    const r = await api("POST", "/api/ai/chat", { message: msg, conversation_id: S.conversationId, context_task_id: S.ctxTaskId, mode: getAIMode() });
    S.conversationId = r.conversation_id;
    thinking.remove();
    if (r.notice) addMsg("notice", r.notice);
    const reply = addMsg("assistant", r.reply);
    reply.title = `Answered by: ${providerLabel(r.provider)}`;
    const tag = document.createElement("p"); tag.className = "provider-tag"; tag.textContent = providerLabel(r.provider);
    reply.insertAdjacentElement("afterend", tag);
    r.proposals.forEach((p) => { const c = proposalCard(p); $("#chatLog").appendChild(c); c.scrollIntoView({ block: "end" }); });
  } catch (e) {
    thinking.remove();
    addMsg("notice", `Sorry — ${e.message}`);
  } finally { $("#chatSend").disabled = false; $("#chatInput").focus(); }
}

/* ---------------------------------------------------------------- routes (defined last: every page function is loaded) */
const routes = [
  [/^#\/login$/, pageLogin, "Sign in", false],
  [/^#\/today$/, pageToday, "Today"],
  [/^#\/tasks$/, pageTasks, "Tasks"],
  [/^#\/tasks\/new$/, pageTaskForm, "New task"],
  [/^#\/tasks\/(\d+)\/edit$/, pageTaskForm, "Edit task"],
  [/^#\/tasks\/(\d+)$/, pageTaskDetail, "Task"],
  [/^#\/approvals$/, pageApprovals, "Approvals", true, true],
  [/^#\/team$/, pageTeam, "Team", true, true],
  [/^#\/analysis$/, pageAnalysis, "Analysis"],
  [/^#\/analysis\/people\/(\d+)$/, pagePersonAnalysis, "Detailed analysis"],
  [/^#\/knowledge$/, pageKnowledge, "Knowledge"],
  [/^#\/ai-settings$/, pageAISettings, "AI settings", true, true],
  [/^#\/reports$/, pageReports, "Reports"],
  [/^#\/reminders$/, pageReminders, "Reminders"],
  [/^#\/settings$/, pageSettings, "Settings"],
  [/^#\/password$/, pageSettings, "Change password"],
  [/^#\/profile$/, pageProfile, "My profile"],
  [/^#\/audit$/, pageAudit, "Activity log"],
];

/* ---------------------------------------------------------------- global wiring */
document.addEventListener("DOMContentLoaded", () => {
  $("#assistantToggle").addEventListener("click", () => toggleAssistant());
  $("#aiMode").addEventListener("change", (ev) => { setAIMode(ev.target.value); toast(`Assistant will use: ${aiModeLabel(ev.target.value)}`); });
  $("#assistantClose").addEventListener("click", () => toggleAssistant(false));
  $("#chatForm").addEventListener("submit", (ev) => { ev.preventDefault(); askAssistant(); });
  $("#chatInput").addEventListener("keydown", (ev) => { if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); askAssistant(); } });
  $("#navToggle").addEventListener("click", () => {
    const open = $("#mainNav").classList.toggle("open");
    $("#navToggle").setAttribute("aria-expanded", String(open));
  });
  const userBtn = $("#userBtn"), menu = $("#userMenu");
  userBtn.addEventListener("click", () => { menu.hidden = !menu.hidden; userBtn.setAttribute("aria-expanded", String(!menu.hidden)); if (!menu.hidden) $("a, button", menu).focus(); });
  document.addEventListener("click", (ev) => { if (!menu.hidden && !ev.target.closest(".usermenu")) { menu.hidden = true; userBtn.setAttribute("aria-expanded", "false"); } });
  menu.addEventListener("click", (ev) => { if (ev.target.closest("a")) { menu.hidden = true; userBtn.setAttribute("aria-expanded", "false"); } });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    if (!menu.hidden) { menu.hidden = true; userBtn.setAttribute("aria-expanded", "false"); userBtn.focus(); }
    else if (!$("#assistant").hidden && !$("#dialog").open) toggleAssistant(false);
  });
  $("#logoutBtn").addEventListener("click", async () => {
    try { await api("POST", "/api/auth/logout"); } catch { /* ignore */ }
    Object.assign(S, { user: null, csrf: null, people: null, conversationId: null });
    $("#chatLog").innerHTML = ""; $("#assistant").hidden = true; menu.hidden = true;
    location.hash = "#/login";
  });
  window.addEventListener("hashchange", router);
  setInterval(refreshCounts, 60000);
  router();
});
