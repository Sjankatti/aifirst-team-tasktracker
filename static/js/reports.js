/* AI FIRST Team (TaskTracker) front end: reports, reminders, settings and activity log. Classic scripts loaded in order (see index.html). */
"use strict";

function trendChart(weeks) {
  const W = 640, H = 200, pad = 28, bw = Math.max(6, Math.min(26, (W - pad * 2) / Math.max(1, weeks.length) / 2.6));
  const max = Math.max(1, ...weeks.map((w) => Math.max(w.created, w.completed)));
  const step = (W - pad * 2) / Math.max(1, weeks.length);
  const y = (v) => H - pad - (v / max) * (H - pad * 2);
  let bars = "";
  weeks.forEach((w, i) => {
    const x = pad + i * step + step / 2 - bw;
    bars += `<rect class="bar-created" x="${x}" y="${y(w.created)}" width="${bw}" height="${H - pad - y(w.created)}" rx="2"><title>Week of ${w.week_start}: ${w.created} created</title></rect>
      <rect class="bar-completed" x="${x + bw + 2}" y="${y(w.completed)}" width="${bw}" height="${H - pad - y(w.completed)}" rx="2"><title>Week of ${w.week_start}: ${w.completed} completed</title></rect>
      <text x="${pad + i * step + step / 2}" y="${H - 8}" text-anchor="middle">${w.week_start.slice(5)}</text>`;
  });
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="trendTitle trendDesc">
    <title id="trendTitle">Tasks created and completed per week</title><desc id="trendDesc">${weeks.map((w) => `Week of ${w.week_start}: ${w.created} created, ${w.completed} completed`).join(". ")}</desc>
    <line class="axis" x1="${pad}" y1="${H - pad}" x2="${W - pad}" y2="${H - pad}"></line>
    <text x="4" y="${y(max) + 4}">${max}</text><text x="4" y="${H - pad}">0</text>${bars}</svg>`;
}

async function pageReports() {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const end = qs.get("end") || todayISO();
  const start = qs.get("start") || new Date(Date.now() - 29 * 86400000).toLocaleDateString("en-CA");
  const userId = qs.get("user_id") || "";
  const category = qs.get("category") || "";
  const people = await getPeople();
  const p = new URLSearchParams({ start, end }); if (userId) p.set("user_id", userId); if (category) p.set("category", category);
  const r = await api("GET", `/api/reports?${p}`);
  const ids = (arr) => esc(JSON.stringify(arr));
  const tile = (n, label, cls, taskIds, basis) => `<div class="tile ${cls}"><div class="n">${n}</div><div class="l">${label}</div>
      ${taskIds.length ? `<button class="btn-link small" data-ids="${ids(taskIds)}" data-label="${esc(label)}">View ${taskIds.length} task${taskIds.length === 1 ? "" : "s"}</button>` : ""}
      ${basis ? `<div class="basis">${esc(basis)}</div>` : ""}</div>`;
  const sc = r.status_counts;
  const maxOpen = Math.max(1, ...r.workload.map((w) => w.open_estimated_hours));
  main().innerHTML = `<div class="page-head"><div><h1>Reports</h1><p class="muted">Context for coaching and planning — every number links to the tasks behind it.</p></div>
    <div class="actions"><a class="btn" href="/api/reports/export.csv?${p}" download>Export CSV</a>${isMgr() ? `<button class="btn" id="saveSummary">Save summary snapshot</button>` : ""}</div></div>
    <form class="filters card" id="repForm" aria-label="Report filters">
      <div class="field"><label for="r-start">From</label><input id="r-start" name="start" type="date" value="${esc(start)}" required></div>
      <div class="field"><label for="r-end">To</label><input id="r-end" name="end" type="date" value="${esc(end)}" required></div>
      ${isMgr() ? `<div class="field"><label for="r-user">Person</label><select id="r-user" name="user_id"><option value="">Whole team</option>${people.people.map((u) => `<option value="${u.id}" ${userId == u.id ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="r-cat">Category</label><input id="r-cat" name="category" value="${esc(category)}" placeholder="All"></div>
      <button class="btn btn-primary" type="submit">Update</button></form>
    <p class="callout">Showing <strong>${fmtDate(r.range.start)} – ${fmtDate(r.range.end)}</strong> · ${r.scope_task_count} tasks in scope${userId ? ` · ${esc(people.people.find((u) => u.id == userId)?.full_name || "")}` : ""}. Status counts are the current state; "completed" uses manager approval dates within the range.</p><br>
    <div class="summary-tiles">
      ${tile(r.completed_in_range.count, "Completed (approved) in range", "", r.completed_in_range.task_ids, "")}
      ${tile(sc.in_progress.count, "In progress", "", sc.in_progress.task_ids)}
      ${tile(r.overdue.count, "Overdue now", "t-danger", r.overdue.task_ids)}
      ${tile(sc.blocked.count, "Blocked now", "t-danger", sc.blocked.task_ids)}
      ${tile(sc.submitted.count, "Awaiting approval", "t-violet", sc.submitted.task_ids)}
      ${tile(sc.needs_changes.count, "Needs changes", "t-warn", sc.needs_changes.task_ids)}
      ${tile(sc.not_started.count, "Not started", "", sc.not_started.task_ids)}
    </div>
    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-trend"><h2 id="h-trend">Weekly trend</h2>
        <div class="legend" aria-hidden="true"><span class="lg-created">Created</span><span class="lg-completed">Completed</span></div>${trendChart(r.trend)}
        <details><summary class="small">Show data table</summary><div class="table-wrap"><table><thead><tr><th>Week of</th><th class="num">Created</th><th class="num">Completed</th></tr></thead>
        <tbody>${r.trend.map((w) => `<tr><td>${w.week_start}</td><td class="num">${w.created}</td><td class="num">${w.completed}</td></tr>`).join("")}</tbody></table></div></details></section>
      <section class="card" aria-labelledby="h-block"><h2 id="h-block">Recurring blockers</h2>
        <p class="small muted">${r.blockers.events} blocker event(s) in range.</p>
        ${r.blockers.recurring_terms.length ? `<h3>Repeated themes</h3><ul>${r.blockers.recurring_terms.map((x) => `<li>“${esc(x.term)}” — ${x.count} times <button class="btn-link small" data-ids="${ids(x.task_ids)}" data-label="Blocker: ${esc(x.term)}">tasks</button></li>`).join("")}</ul>` : `<p class="muted small">No repeated themes yet.</p>`}
        ${r.blockers.by_category.length ? `<h3>By category</h3><ul>${r.blockers.by_category.map((x) => `<li>${esc(x.category)}: ${x.count} <button class="btn-link small" data-ids="${ids(x.task_ids)}" data-label="Blocked in ${esc(x.category)}">tasks</button></li>`).join("")}</ul>` : ""}
        ${r.blockers.notes.length ? `<details><summary class="small">Blocker notes</summary><ul class="small">${r.blockers.notes.map((n) => `<li>${n.date} · <a href="#/tasks/${n.task_id}">#${n.task_id}</a> ${esc(n.note || "")}</li>`).join("")}</ul></details>` : ""}</section>
    </div><br>
    <section class="card" aria-labelledby="h-work"><h2 id="h-work">${isMgr() ? "Workload and completion by person" : "My workload and completion"}</h2>
      <p class="small muted">Listed alphabetically. These figures are a starting point for conversations, not a ranking.</p>
      <div class="table-wrap"><table><thead><tr><th scope="col">Person</th><th scope="col" class="num">Open</th><th scope="col">Open est. hours</th><th scope="col" class="num">Completed</th><th scope="col" class="num">On time</th><th scope="col" class="num">Overdue</th><th scope="col" class="num">Blocked</th><th scope="col" class="num">Est. vs actual h</th></tr></thead><tbody>
      ${r.workload.map((w) => `<tr><th scope="row">${esc(w.name)}<div class="small muted">${esc(w.job_title || "")}</div></th>
        <td class="num"><button class="btn-link" data-ids="${ids(w.open_task_ids)}" data-label="Open tasks — ${esc(w.name)}">${w.open_count}</button></td>
        <td><span class="hbar" data-w="${Math.round((w.open_estimated_hours / maxOpen) * 120)}"></span> ${w.open_estimated_hours}h</td>
        <td class="num"><button class="btn-link" data-ids="${ids(w.completed_task_ids)}" data-label="Completed — ${esc(w.name)}">${w.completed_count}</button></td>
        <td class="num">${w.completed_with_due_date ? `${w.completed_on_time}/${w.completed_with_due_date}` : "—"}</td><td class="num">${w.overdue_count}</td><td class="num">${w.blocked_count}</td>
        <td class="num">${w.effort_sample_size ? `${w.estimated_hours_completed} / ${w.actual_hours_completed} <span class="small muted">(n=${w.effort_sample_size})</span>` : "—"}</td></tr>`).join("")}</tbody></table></div></section><br>
    <section class="card" aria-labelledby="h-eff"><h2 id="h-eff">Estimated vs actual effort</h2>
      ${r.effort.sample_size ? `<p>For ${r.effort.sample_size} completed task(s) with both values: <strong>${r.effort.estimated_total}h</strong> estimated vs <strong>${r.effort.actual_total}h</strong> actual
        (ratio ${r.effort.ratio}). ${r.effort.ratio > 1.15 ? "Work is taking longer than estimated — consider adding buffer in planning." : r.effort.ratio < 0.85 ? "Estimates are on the generous side." : "Estimates are broadly accurate."}</p>
        <details><summary class="small">Show tasks</summary><div class="table-wrap"><table><thead><tr><th>Task</th><th>Assignee</th><th class="num">Est. h</th><th class="num">Actual h</th></tr></thead><tbody>
        ${r.effort.rows.map((x) => `<tr><td><a href="#/tasks/${x.task_id}">${esc(x.title)}</a></td><td>${esc(x.assignee || "")}</td><td class="num">${x.estimated_hours}</td><td class="num">${x.actual_hours}</td></tr>`).join("")}</tbody></table></div></details>`
        : `<p class="muted">No completed tasks with both estimated and actual effort in this range.</p>`}</section><br>
    <div class="callout callout-warn">${r.notes.map(esc).join("<br>")}</div><br>
    <section class="card" aria-labelledby="h-sum"><h2 id="h-sum">Saved summaries</h2><div id="sumList">${loadingHtml()}</div></section>`;
  $$(".hbar").forEach((el) => (el.style.width = `${el.dataset.w}px`));
  $("#repForm").addEventListener("submit", (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f, (fm) => (fm.start.value > fm.end.value ? { end: "End date must be after the start date." } : {}))) return;
    const np = new URLSearchParams(); new FormData(f).forEach((v, k) => v && np.set(k, v)); location.hash = `#/reports?${np}`;
  });
  $$("[data-ids]").forEach((b) => b.addEventListener("click", () => showTaskList(JSON.parse(b.dataset.ids), b.dataset.label, r.range)));
  $("#saveSummary")?.addEventListener("click", () => openDialog({ title: "Save a summary snapshot", submitLabel: "Save",
    body: `<p class="small muted">Stores the metrics for ${fmtDate(start)} – ${fmtDate(end)} with the task IDs behind them.</p>
      <div class="field"><label for="ssu">Team member</label><select id="ssu" name="user_id" required>${people.people.filter((u) => !u.is_me).map((u) => `<option value="${u.id}" ${userId == u.id ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select></div>
      <div class="field"><label for="ssn">Coaching notes</label><textarea id="ssn" name="note" maxlength="2000"></textarea></div>`,
    onSubmit: async (f) => { await api("POST", "/api/reports/summaries", { user_id: Number(f.user_id.value), start, end, note: f.note.value }); toast("Summary saved"); pageReports(); } }));
  const sums = await api("GET", "/api/reports/summaries");
  $("#sumList").innerHTML = sums.summaries.length ? `<div class="table-wrap"><table><thead><tr><th>Person</th><th>Period</th><th class="num">Completed</th><th class="num">Open</th><th>Notes</th></tr></thead><tbody>
    ${sums.summaries.map((s) => `<tr><td>${esc(s.subject)}</td><td>${fmtDate(s.period_start)} – ${fmtDate(s.period_end)}</td><td class="num">${s.metrics.completed_count ?? "—"}</td><td class="num">${s.metrics.open_count ?? "—"}</td><td>${esc(s.note || "—")}</td></tr>`).join("")}</tbody></table></div>`
    : `<p class="muted small">No saved summaries.${isMgr() ? " Use “Save summary snapshot” to keep a record for a 1:1." : ""}</p>`;
}

async function showTaskList(taskIds, label, range) {
  const dlg = openDialog({ title: label, wide: true, body: `<p class="small muted">Range ${fmtDate(range.start)} – ${fmtDate(range.end)}</p><div id="dlgTasks">${loadingHtml()}</div>` });
  try {
    const q = new URLSearchParams(); taskIds.forEach((i) => q.append("ids", i));
    const d = await api("GET", `/api/reports/tasks?${q}`);
    $("#dlgTasks", dlg).innerHTML = d.tasks.length ? `<ul class="task-list" role="list">${d.tasks.map((t) => taskItem(t)).join("")}</ul>` : `<p class="muted">No tasks.</p>`;
    $$("#dlgTasks a", dlg).forEach((a) => a.addEventListener("click", () => dlg.close()));
  } catch (e) { $("#dlgTasks", dlg).innerHTML = errorHtml(e, false); }
}

async function pageReminders() {
  const [n, r, mine] = await Promise.all([api("GET", "/api/notifications"), api("GET", "/api/reminders"), api("GET", "/api/tasks?scope=mine")]);
  const open = mine.tasks.filter((t) => t.status !== "approved");
  main().innerHTML = `<div class="page-head"><div><h1>Reminders &amp; notifications</h1><p class="muted">Automatic reminders are sent at most once per task per day, with an hourly cap. <a href="#/settings">Change preferences</a>.</p></div>
    <div class="actions">${n.unread ? `<button class="btn" id="markAll">Mark all as read</button>` : ""}${isMgr() ? `<button class="btn" id="runNow" title="Reminders also run automatically every minute">Run reminder check now</button>` : ""}</div></div>
    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-not"><h2 id="h-not">Notifications <span class="count">${n.unread} unread</span></h2>
        ${n.notifications.length ? `<ul class="task-list" role="list">${n.notifications.map((x) => `<li class="task-item"><div><strong>${x.read ? "" : '<span class="sr-only">Unread: </span>● '}${esc(x.title)}</strong>
          <div class="small">${esc(x.body)}</div><div class="task-meta"><time datetime="${esc(x.created_at)}">${fmtDateTime(x.created_at)}</time><span>${esc(x.kind.replace("_", " "))}</span>${x.emailed ? "<span>✉ emailed</span>" : ""}</div></div>
          <div class="task-side">${x.task_id ? `<a class="btn btn-sm" href="#/tasks/${x.task_id}">Open task</a>` : ""}</div></li>`).join("")}</ul>` : emptyHtml("🔕", "No notifications yet.")}</section>
      <section class="card" aria-labelledby="h-rem"><h2 id="h-rem">My reminders</h2>
        <form id="remForm" novalidate><div class="form-grid">
          <div class="field"><label for="rtask">Task</label><select id="rtask" name="task_id" required><option value="">Choose a task…</option>${open.map((t) => `<option value="${t.id}">#${t.id} ${esc(t.title)}</option>`).join("")}</select></div>
          <div class="field"><label for="rwhen">When</label><input id="rwhen" name="remind_at" type="datetime-local" required></div></div>
          <div class="field"><label for="rn">Note</label><input id="rn" name="note" maxlength="300"></div>
          <button class="btn btn-primary" type="submit" id="remAdd">Add reminder</button></form><br>
        ${r.reminders.length ? `<ul class="task-list" role="list">${r.reminders.map((x) => `<li class="task-item"><div><strong>${fmtDateTime(x.remind_at)}</strong> ${x.status === "sent" ? '<span class="flag flag-due_soon">sent</span>' : ""}
          <div class="small">${x.task_id ? `<a href="#/tasks/${x.task_id}">#${x.task_id} ${esc(x.task_title)}</a>` : ""} ${esc(x.note)}</div></div>
          <div class="task-side">${x.status === "pending" ? `<button class="btn btn-sm" data-cancel="${x.id}">Cancel</button>` : ""}</div></li>`).join("")}</ul>` : `<p class="muted small">No reminders set.</p>`}</section>
    </div>`;
  if (n.unread) api("POST", "/api/notifications/read", []).then(refreshCounts).catch(() => {});
  $("#markAll")?.addEventListener("click", () => api("POST", "/api/notifications/read", []).then(() => { refreshCounts(); pageReminders(); }));
  $("#runNow")?.addEventListener("click", async (ev) => { const r2 = await withBusy(ev.currentTarget, () => api("POST", "/api/reminders/run")); toast(`Sent: ${r2.custom} custom, ${r2.due_soon} due-soon, ${r2.overdue} overdue`); pageReminders(); refreshCounts(); });
  $("#remForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f)) return;
    try { await withBusy($("#remAdd"), () => api("POST", "/api/reminders", { task_id: Number(f.task_id.value), remind_at: new Date(f.remind_at.value).toISOString(), note: f.note.value })); toast("Reminder added"); pageReminders(); }
    catch (e) { formError(f, e.message); }
  });
  $$("[data-cancel]").forEach((b) => b.addEventListener("click", async () => { await api("DELETE", `/api/reminders/${b.dataset.cancel}`); toast("Reminder cancelled"); pageReminders(); }));
}

async function pageSettings() {
  const p = S.user.preferences;
  const forced = S.user.must_change_password;
  const pwOnly = location.hash.startsWith("#/password");
  main().innerHTML = `<div class="page-head"><div><h1>${pwOnly ? "Change password" : "Settings"}</h1><p class="muted">${esc(S.user.full_name)} · ${esc(S.user.email)}</p></div></div>
    ${forced ? `<div class="callout callout-intake" role="alert"><strong>Please choose a new password.</strong> Your password was set by your manager; you need to change it before continuing.</div><br>` : ""}
    <div class="grid grid-2">
    <form class="card" id="prefForm" novalidate ${pwOnly ? "hidden" : ""}><h2>Reminder preferences</h2>
      <label class="check"><input type="checkbox" name="notify_in_app" ${p.notify_in_app ? "checked" : ""}> Show reminders in the app</label>
      <label class="check"><input type="checkbox" name="notify_email" ${p.notify_email ? "checked" : ""} ${S.features.email ? "" : "disabled"}> Also send by email ${S.features.email ? "" : '<span class="muted small">(email not configured on this server)</span>'}</label>
      <label class="check"><input type="checkbox" name="overdue_reminders" ${p.overdue_reminders ? "checked" : ""}> Daily reminder for overdue tasks</label>
      <div class="field"><label for="dsh">Remind me about tasks due within (hours)</label><input id="dsh" name="due_soon_hours" type="number" min="1" max="168" required value="${p.due_soon_hours}"></div>
      <button class="btn btn-primary" type="submit" id="prefSave">Save preferences</button></form>
    <form class="card" id="pwForm" novalidate><h2>Change password</h2>
      <div class="field"><label for="cpw">Current password</label><input id="cpw" name="current_password" type="password" required autocomplete="current-password"></div>
      <div class="field"><label for="npw2">New password</label><span class="hint" id="pwh2">10+ characters, with upper-case, lower-case and a digit.</span><input id="npw2" name="new_password" type="password" required minlength="10" autocomplete="new-password" pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{10,}" data-hint="pwh2" aria-describedby="pwh2"></div>
      <div class="field"><label for="npw3">Confirm new password</label><input id="npw3" name="confirm_password" type="password" required minlength="10" autocomplete="new-password"></div>
      <button class="btn btn-primary" type="submit" id="pwSave">Change password</button></form></div>`;
  $("#prefForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    try {
      const u = await withBusy($("#prefSave"), () => api("PATCH", "/api/auth/preferences", { notify_in_app: f.notify_in_app.checked, notify_email: f.notify_email.checked,
        overdue_reminders: f.overdue_reminders.checked, due_soon_hours: Number(f.due_soon_hours.value) }));
      S.user = u; toast("Preferences saved");
    } catch (e) { formError(f, e.message); }
  });
  $("#pwForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target; if (!validateForm(f)) return;
    if (f.new_password.value !== f.confirm_password.value) { validateForm(f, () => ({ confirm_password: "The passwords don't match." })); return; }
    try {
      const r = await withBusy($("#pwSave"), () => api("POST", "/api/auth/password", { current_password: f.current_password.value, new_password: f.new_password.value }));
      S.csrf = r.csrf_token; S.user = r.user;
      toast("Password changed. Other devices have been signed out."); f.reset();
      if (forced) location.hash = "#/today";
    } catch (e) { formError(f, e.message); }
  });
}

async function pageAudit() {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const aiOnly = qs.get("ai") === "1";
  const d = await api("GET", `/api/audit?ai_only=${aiOnly}&limit=200`);
  const describe = (e) => {
    const x = e.details || {};
    if (e.action === "ai.tool_call") return `Tool <span class="mono">${esc(x.tool)}</span> ${x.ok ? "" : "(rejected)"}`;
    if (e.action.startsWith("ai.proposal")) return `${esc(x.kind || "")} ${esc(x.summary || "")}${x.error ? ` — ${esc(x.error)}` : ""}`;
    if (e.action === "ai.chat") return `Provider ${esc(x.provider)} · tools: ${esc((x.tools || []).join(", ") || "none")}`;
    return esc(Object.entries(x).filter(([k]) => k !== "via_ai").map(([k, v]) => `${k}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · "));
  };
  main().innerHTML = `<div class="page-head"><div><h1>Activity log</h1><p class="muted">${isMgr() ? "Actions by you and your team" : "Your actions"}, including every AI suggestion and what was confirmed.</p></div>
    <div class="actions"><a class="btn btn-sm" href="#/audit" ${!aiOnly ? 'aria-current="true"' : ""}>All activity</a><a class="btn btn-sm btn-ai" href="#/audit?ai=1" ${aiOnly ? 'aria-current="true"' : ""}>AI activity only</a></div></div>
    ${d.events.length ? `<div class="table-wrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Item</th><th>Details</th></tr></thead><tbody>
    ${d.events.map((e) => `<tr><td class="small">${fmtDateTime(e.created_at)}</td><td>${esc(e.actor || "—")}</td><td><span class="mono">${esc(e.action)}</span> ${e.ai_related ? '<span class="flag flag-ai">AI</span>' : ""}</td>
      <td>${e.entity_type === "task" ? `<a href="#/tasks/${e.entity_id}">task #${e.entity_id}</a>` : e.entity_type ? `${esc(e.entity_type)} #${e.entity_id}` : "—"}</td><td class="small">${describe(e)}</td></tr>`).join("")}</tbody></table></div>`
      : emptyHtml("📜", "No activity yet.")}`;
}

