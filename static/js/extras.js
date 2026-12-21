/* AI FIRST Team front end: time log, repeating tasks, duplicate, @mentions, bulk actions and calendar export.
   Classic script (CSP-friendly: no inline scripts or styles). See index.html for load order. */
"use strict";

/* ---------------------------------------------------------------- time log card (task detail) */
async function renderTimeLog(t, refreshTask, s = null) {
  const card = $("#timeCard");
  if (!card) return;
  s = s || await api("GET", `/api/tasks/${t.id}/timelogs`);
  const pct = s.estimated_hours ? Math.round((s.total_hours / s.estimated_hours) * 100) : null;
  card.innerHTML = `<h2 id="h-time">Time log <span class="count">${s.entries.length}</span></h2>
    <p><strong class="progress-num">${s.total_hours} h</strong> logged${s.estimated_hours != null ? ` of ${s.estimated_hours} h estimated` : ""}
      ${s.over_estimate ? `<span class="flag flag-overdue">Over estimate</span>` : s.remaining_hours != null ? `<span class="small muted">· ${s.remaining_hours} h left</span>` : ""}</p>
    ${pct != null ? progressBar(Math.min(pct, 100), { ok: !s.over_estimate, label: "Time used against estimate" }) : ""}
    ${s.by_person.length > 1 ? `<p class="small muted">${s.by_person.map((p) => `${esc(p.name)}: ${p.hours} h`).join(" · ")}</p>` : ""}
    ${s.can_log ? `<form id="timeForm" class="inline-form time-form" novalidate>
        <div class="field"><label for="tHours">Hours</label><input id="tHours" name="hours" type="number" min="0.25" max="24" step="0.25" required></div>
        <div class="field"><label for="tDate">Date</label><input id="tDate" name="work_date" type="date" max="${todayISO()}" value="${todayISO()}" required></div>
        <div class="field grow"><label for="tNote">What did you do? (optional)</label><input id="tNote" name="note" maxlength="300"></div>
        <button class="btn btn-sm btn-primary" type="submit" id="timeAdd">Log time</button></form>` : ""}
    ${s.entries.length ? `<div class="table-wrap"><table class="compact"><caption class="sr-only">Time entries</caption>
      <thead><tr><th scope="col">Date</th><th scope="col">Person</th><th scope="col" class="num">Hours</th><th scope="col">Note</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead>
      <tbody>${s.entries.map((e) => `<tr><td>${fmtDate(e.work_date)}</td><td>${esc(e.user)}</td><td class="num">${e.hours}</td><td>${esc(e.note) || "—"}</td>
        <td>${e.can_delete ? `<button class="btn btn-sm" data-del-time="${e.id}" aria-label="Remove ${e.hours} hours logged on ${esc(e.work_date)}">✕</button>` : ""}</td></tr>`).join("")}</tbody></table></div>`
      : `<p class="small muted">${s.can_log ? "No time logged yet. Logged hours become the task's actual effort." : "No time logged."}</p>`}`;
  applyBars(card);
  $("#timeForm", card)?.addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f)) return;
    try {
      const ns = await withBusy($("#timeAdd"), () => api("POST", `/api/tasks/${t.id}/timelogs`,
        { hours: Number(f.hours.value), work_date: f.work_date.value || null, note: f.note.value }));
      toast(`Logged ${f.hours.value} h`); await renderTimeLog(t, refreshTask, ns); $("#tHours")?.focus();
    } catch (e) { formError(f, e.message); }
  });
  $$("[data-del-time]", card).forEach((b) => b.addEventListener("click", async () => {
    try { const ns = await withBusy(b, () => api("DELETE", `/api/tasks/${t.id}/timelogs/${b.dataset.delTime}`)); toast("Time entry removed"); await renderTimeLog(t, refreshTask, ns); }
    catch (e) { toast(e.message, "error"); }
  }));
}

/* ---------------------------------------------------------------- repeat card (task detail) */
async function renderRecurrence(t, refreshTask, r = null) {
  const card = $("#repeatCard");
  if (!card) return;
  r = r || await api("GET", `/api/tasks/${t.id}/recurrence`);
  if (!r.active && !r.can_edit && !r.next_task_id) { card.remove(); return; }
  card.innerHTML = `<h2 id="h-repeat">Repeat</h2>
    ${r.active ? `<p><span class="flag flag-repeat">↻ ${esc(r.summary)}</span></p>
      <p class="small muted">${r.next_due_date ? `When this task is approved, the next one is created automatically, due ${fmtDate(r.next_due_date)}.` : "This is the last occurrence in the series."}</p>`
      : `<p class="small muted">${t.due_date ? "This task does not repeat." : "Give the task a due date to make it repeat."}</p>`}
    ${r.next_task_id ? `<p class="small">Next occurrence: <a href="#/tasks/${r.next_task_id}">#${r.next_task_id}</a></p>` : ""}
    ${r.can_edit && t.due_date ? `<div class="action-bar"><button class="btn btn-sm" id="repeatEdit">${r.active ? "Change" : "Make it repeat"}</button>
      ${r.active ? `<button class="btn btn-sm btn-danger" id="repeatStop">Stop repeating</button>` : ""}</div>` : ""}`;
  $("#repeatEdit", card)?.addEventListener("click", () => openDialog({ title: "Repeat this task", submitLabel: "Save",
    body: `<p class="small muted">When the task is approved, a fresh copy (same owner, checklist unticked) is created with the next due date.</p>
      <div class="form-grid"><div class="field"><label for="rFreq">Repeats</label><select id="rFreq" name="frequency">
        ${[["daily", "Daily"], ["weekly", "Weekly"], ["monthly", "Monthly"]].map(([k, v]) => `<option value="${k}" ${(r.frequency || "weekly") === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><label for="rInt">Every</label><input id="rInt" name="interval" type="number" min="1" max="12" required value="${r.interval || 1}"></div>
      <div class="field"><label for="rUntil">Until (optional)</label><input id="rUntil" name="until" type="date" min="${esc(t.due_date)}" value="${esc(r.until || "")}"></div></div>`,
    onSubmit: async (f) => {
      const nr = await api("PUT", `/api/tasks/${t.id}/recurrence`, { frequency: f.frequency.value, interval: Number(f.interval.value), until: f.until.value || null });
      toast(nr.summary); await renderRecurrence(t, refreshTask, nr);
    } }));
  $("#repeatStop", card)?.addEventListener("click", async (ev) => {
    try { const nr = await withBusy(ev.currentTarget, () => api("DELETE", `/api/tasks/${t.id}/recurrence`)); toast("This task no longer repeats"); await renderRecurrence(t, refreshTask, nr); }
    catch (e) { toast(e.message, "error"); }
  });
}

/* ---------------------------------------------------------------- task detail additions */
function enhanceTaskDetail(t) {
  const bar = $('.action-bar[role="toolbar"]');
  if (bar && !$("#dupBtn")) {
    const b = document.createElement("button");
    b.className = "btn"; b.id = "dupBtn"; b.type = "button"; b.textContent = "Duplicate";
    b.addEventListener("click", () => openDialog({ title: "Duplicate task", submitLabel: "Create copy",
      body: `<div class="field"><label for="dTitle">Title</label><input id="dTitle" name="title" required minlength="3" maxlength="200" value="${esc(("Copy of " + t.title).slice(0, 200))}"></div>
        <label class="check"><input type="checkbox" name="include_checklist" checked> Copy the checklist (unticked)</label>`,
      onSubmit: async (f) => {
        const n = await api("POST", `/api/tasks/${t.id}/duplicate`, { title: f.title.value, include_checklist: f.include_checklist.checked });
        toast(`Created #${n.id}`); location.hash = `#/tasks/${n.id}`;
      } }));
    bar.appendChild(b);
  }
  if (t.repeats) {
    const meta = $(".page-head .task-meta");
    if (meta && !$(".flag-repeat", meta)) meta.insertAdjacentHTML("beforeend", ` <span class="flag flag-repeat">↻ ${esc(t.repeats)}</span>`);
  }
  // @mention hint under the comment box
  const ta = $("#cbody");
  if (ta && !$("#mentionHint")) {
    api("GET", `/api/tasks/${t.id}/mentionable`).then((m) => {
      if (!m.people.length || $("#mentionHint")) return;
      const p = document.createElement("p");
      p.className = "hint small"; p.id = "mentionHint";
      p.innerHTML = `Type <kbd>@</kbd> and a name to notify someone: ${m.people.map((u) => `<button type="button" class="btn-link" data-mention="${esc(u.full_name)}">@${esc(u.full_name)}</button>`).join(", ")}`;
      ta.insertAdjacentElement("afterend", p);
      ta.setAttribute("aria-describedby", "mentionHint");
      $$("[data-mention]", p).forEach((b) => b.addEventListener("click", () => {
        const pos = ta.selectionStart ?? ta.value.length;
        const ins = `${pos && !/\s$/.test(ta.value.slice(0, pos)) ? " " : ""}@${b.dataset.mention} `;
        ta.value = ta.value.slice(0, pos) + ins + ta.value.slice(pos);
        ta.focus(); ta.selectionStart = ta.selectionEnd = pos + ins.length;
      }));
    }).catch(() => { /* optional */ });
  }
}

/* ---------------------------------------------------------------- task list: bulk actions + calendar export */
function enhanceTaskList(tasks) {
  const head = $(".page-head .actions");
  if (head && !$("#icsLink")) {
    head.insertAdjacentHTML("afterbegin", `<a class="btn" id="icsLink" href="/api/tasks/export.ics?scope=mine" download="tasks.ics" title="Your open tasks with a due date, as a calendar file for Google Calendar or Outlook">📅 Export to calendar</a> `);
  }
  const table = $("#taskResults table");
  if (!isMgr() || !table || !tasks.length) return;
  const bulkable = new Set(tasks.filter((t) => t.can && t.can.assign).map((t) => t.id));
  if (!bulkable.size) return;
  $("thead tr", table).insertAdjacentHTML("afterbegin", `<th scope="col" class="sel"><input type="checkbox" id="selAll" aria-label="Select all tasks"></th>`);
  $$("tbody tr", table).forEach((tr, i) => {
    const t = tasks[i];
    tr.insertAdjacentHTML("afterbegin", `<td class="sel">${bulkable.has(t.id) ? `<input type="checkbox" data-sel="${t.id}" aria-label="Select task #${t.id}: ${esc(t.title)}">` : ""}</td>`);
  });
  const bar = document.createElement("div");
  bar.className = "bulk-bar card"; bar.id = "bulkBar"; bar.hidden = true;
  bar.setAttribute("role", "region"); bar.setAttribute("aria-label", "Bulk actions");
  bar.innerHTML = `<strong id="bulkCount" aria-live="polite">0 selected</strong>
    <button class="btn btn-sm" data-bulk="assign">Assign…</button><button class="btn btn-sm" data-bulk="priority">Priority…</button>
    <button class="btn btn-sm" data-bulk="due_date">Due date…</button><button class="btn btn-sm" data-bulk="status">Status…</button>
    <button class="btn btn-sm" data-bulk="comment">Comment…</button><button class="btn btn-sm" id="bulkClear">Clear</button>`;
  $("#taskResults").insertAdjacentElement("afterbegin", bar);
  const selected = () => $$("[data-sel]:checked", table).map((c) => Number(c.dataset.sel));
  const update = () => {
    const n = selected().length; bar.hidden = n === 0; $("#bulkCount").textContent = `${n} selected`;
    const all = $$("[data-sel]", table); $("#selAll").checked = n > 0 && n === all.length; $("#selAll").indeterminate = n > 0 && n < all.length;
  };
  $("#selAll").addEventListener("change", (e) => { $$("[data-sel]", table).forEach((c) => (c.checked = e.target.checked)); update(); });
  $$("[data-sel]", table).forEach((c) => c.addEventListener("change", update));
  $("#bulkClear").addEventListener("click", () => { $$("[data-sel]", table).forEach((c) => (c.checked = false)); update(); });
  $$("[data-bulk]", bar).forEach((b) => b.addEventListener("click", () => bulkDialog(b.dataset.bulk, selected())));
}

async function bulkDialog(action, ids) {
  if (!ids.length) return;
  const people = action === "assign" ? await getPeople() : null;
  const fields = {
    assign: `<div class="field"><label for="bAssignee">Assign to</label><select id="bAssignee" name="assignee_id" required><option value="">Choose a person…</option>
      ${people ? people.people.filter((u) => people.assignable_ids.includes(u.id)).map((u) => `<option value="${u.id}">${esc(u.full_name)}${u.is_me ? " (me)" : ""}</option>`).join("") : ""}</select></div>`,
    priority: `<div class="field"><label for="bPrio">Priority</label><select id="bPrio" name="priority">${["low", "medium", "high", "urgent"].map((p) => `<option>${p}</option>`).join("")}</select></div>`,
    due_date: `<div class="field"><label for="bDue">New due date</label><input id="bDue" name="due_date" type="date" required min="${todayISO()}"></div>`,
    status: `<div class="field"><label for="bStatus">Move to</label><select id="bStatus" name="status">${["not_started", "in_progress", "blocked"].map((s) => `<option value="${s}">${STATUS[s]}</option>`).join("")}</select></div>
      <div class="field"><label for="bSNote">Note (required when blocking)</label><textarea id="bSNote" name="note" maxlength="2000"></textarea></div>`,
    comment: `<div class="field"><label for="bNote">Comment</label><textarea id="bNote" name="note" required maxlength="2000"></textarea></div>`,
  }[action];
  const titles = { assign: "Assign tasks", priority: "Change priority", due_date: "Change due date", status: "Change status", comment: "Add a comment" };
  openDialog({ title: `${titles[action]} (${ids.length} task${ids.length === 1 ? "" : "s"})`, submitLabel: "Apply",
    body: `<p class="small muted">Each task is checked separately; any that can't be changed are listed afterwards.</p>${fields}`,
    onSubmit: async (f) => {
      const body = { task_ids: ids, action };
      if (f.assignee_id) body.assignee_id = Number(f.assignee_id.value);
      if (f.priority) body.priority = f.priority.value;
      if (f.due_date) body.due_date = f.due_date.value;
      if (f.status) body.status = f.status.value;
      if (f.note) body.note = f.note.value;
      const r = await api("POST", "/api/tasks/bulk", body);
      if (r.failed.length) toast(`Updated ${r.updated.length}; ${r.failed.length} not changed: ${r.failed.slice(0, 3).map((x) => `#${x.id} ${x.error}`).join("; ")}`, r.updated.length ? "success" : "error");
      else toast(`Updated ${r.updated.length} task${r.updated.length === 1 ? "" : "s"}`);
      router();
    } });
}
