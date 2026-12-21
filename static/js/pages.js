/* AI FIRST Team (TaskTracker) front end: sign-in, Today, tasks and approvals pages. Classic scripts loaded in order (see index.html). */
"use strict";

/* ---------------------------------------------------------------- pages */
function pageLogin() {
  $("#topbar").hidden = true; $("#assistant").hidden = true;
  main().innerHTML = `<div class="login-wrap"><div class="card login-card">
    <div class="login-brand"><img class="login-logo" data-logo src="/static/dsu-logo.png" alt="Dayananda Sagar University logo" width="72" height="72">
      <div><p class="login-org">Dayananda Sagar University</p><p class="login-tag">AI First University</p></div></div>
    <h1>AI FIRST Team</h1><p class="muted">Sign in to plan, track and review the team's work.</p>
    <form id="loginForm" novalidate>
      <div class="field"><label for="email">Email</label><input id="email" name="email" type="email" autocomplete="username" required></div>
      <div class="field"><label for="password">Password</label><input id="password" name="password" type="password" autocomplete="current-password" required></div>
      <button class="btn btn-primary" type="submit" id="loginBtn">Sign in</button>
    </form>
    <p class="small muted login-help">First time here? Use the email and temporary password your manager gave you. You'll be asked to choose your own password.</p>
  </div></div>`;
  applyLogoFallback(main());
  $("#loginForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const f = ev.target;
    if (!validateForm(f)) return;
    try {
      await withBusy($("#loginBtn"), async () => {
        const r = await api("POST", "/api/auth/login", { email: f.email.value, password: f.password.value });
        S.user = r.user; S.csrf = r.csrf_token;
        const me = await api("GET", "/api/auth/me"); S.features = me.features;
      });
      setupShell(); location.hash = S.user.must_change_password ? "#/password" : "#/today";
    } catch (e) { formError(f, e.message); f.password.value = ""; f.password.focus(); }
  });
}

function taskItem(t, opts = {}) {
  return `<li class="task-item">
    <div><a class="title" href="#/tasks/${t.id}">${esc(t.title)}</a> <span class="muted small mono">#${t.id}</span>
      <div class="task-meta">${prioBadge(t.priority)}<span>${esc(t.category)}</span>
        <span>${esc(relDue(t.due_date))}</span>${opts.showAssignee !== false ? `<span>👤 ${esc(t.assignee_name)}</span>` : ""}
        ${t.estimated_hours != null ? `<span>${t.estimated_hours}h est.</span>` : ""}${t.source === "proposed" ? `<span class="flag flag-due_soon">Needs owner</span>` : ""}${t.repeats ? `<span class="flag flag-repeat" title="${esc(t.repeats)}">↻ Repeats</span>` : ""}</div></div>
    <div class="task-side">${statusBadge(t.status)}${flagBadges(t)}</div></li>`;
}

async function pageToday() {
  const view = new URLSearchParams(location.hash.split("?")[1] || "").get("view");
  const team = isMgr() && view !== "mine";  // managers default to the team view
  const d = await api("GET", `/api/tasks/daily?team=${team}`);
  const s = d.sections;
  const tile = (n, label, cls, href) => `<a class="tile ${cls}" href="${href}"><div class="n">${n}</div><div class="l">${label}</div></a>`;
  const section = (key, title, emptyText) => `<section class="card" aria-labelledby="h-${key}">
      <h2 id="h-${key}">${title} <span class="count">${s[key].length}</span></h2>
      ${s[key].length ? `<ul class="task-list" role="list">${s[key].map((t) => taskItem(t, { showAssignee: team })).join("")}</ul>` : `<p class="muted small">${emptyText}</p>`}</section>`;
  const total = Object.values(s).reduce((a, b) => a + b.length, 0);
  main().innerHTML = `<div class="page-head"><div><h1>Today</h1><p class="muted">${new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })} · ${d.approved_last_7_days} approved in the last 7 days</p></div>
    <div class="actions">${isMgr() ? `<button class="btn btn-sm" id="todayAddEmp">+ Add employee</button> <div role="group" aria-label="Whose tasks"><a class="btn btn-sm ${team ? "btn-primary" : ""}" href="#/today" ${team ? 'aria-current="true"' : ""}>Whole team</a> <a class="btn btn-sm ${!team ? "btn-primary" : ""}" href="#/today?view=mine" ${!team ? 'aria-current="true"' : ""}>My tasks</a></div>` : ""}
      <a class="btn btn-primary" href="#/tasks/new">+ New task</a></div></div>
    <div class="summary-tiles">
      ${tile(s.overdue.length, "Overdue", "t-danger", "#/tasks?flag=overdue")}
      ${tile(s.due_today.length, "Due today", "t-warn", "#/tasks")}
      ${tile(s.due_soon.length, "Due soon", "t-warn", "#/tasks?flag=due_soon")}
      ${tile(s.blocked.length, "Blocked", "t-danger", "#/tasks?flag=blocked")}
      ${tile(isMgr() ? d.review_queue.length + d.intake_queue.length : s.awaiting_approval.length, isMgr() ? "To review" : "Awaiting approval", "t-violet", isMgr() ? "#/approvals" : "#/tasks?flag=awaiting_approval")}
    </div>
    ${isMgr() && d.intake_queue.length ? `<section class="card" aria-labelledby="h-iq"><h2 id="h-iq">New tasks from your team to accept <span class="count">${d.intake_queue.length}</span></h2>
      <ul class="task-list" role="list">${d.intake_queue.map((t) => taskItem(t)).join("")}</ul><p class="small"><a href="#/approvals">Review them on the Approvals page</a></p></section><br>` : ""}
    ${isMgr() && d.review_queue.length ? `<section class="card" aria-labelledby="h-rq"><h2 id="h-rq">Waiting for your review <span class="count">${d.review_queue.length}</span></h2>
      <ul class="task-list" role="list">${d.review_queue.map((t) => taskItem(t)).join("")}</ul></section><br>` : ""}
    ${total === 0 ? `<div class="card">${emptyHtml("🌤", team ? "Your team has no open tasks." : "No open tasks. Enjoy the calm — or add something you're working on.", `<a class="btn btn-primary" href="#/tasks/new">Add a task</a>`)}</div>` :
      `<div class="grid grid-2">
      ${section("overdue", "Overdue", "Nothing overdue. 🎉")}
      ${section("due_today", "Due today", "Nothing due today.")}
      ${section("blocked", "Blocked", "No blocked work.")}
      ${section("due_soon", "Due in the next 2 days", "Nothing due soon.")}
      ${section("needs_changes", "Needs changes", "No change requests.")}
      ${section("in_progress", "In progress", "Nothing in progress.")}
      ${section("not_started", "Not started", "Nothing waiting to start.")}
      ${section("awaiting_approval", "Submitted, awaiting approval", "Nothing awaiting approval.")}
      </div>`}`;
  $("#todayAddEmp")?.addEventListener("click", () => addEmployeeDialog(() => { location.hash = "#/team"; }));
}

async function pageTasks() {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const people = await getPeople();
  const f = { q: qs.get("q") || "", status: qs.get("status") || "", assignee_id: qs.get("assignee_id") || "", priority: qs.get("priority") || "",
    category: qs.get("category") || "", flag: qs.get("flag") || "", scope: qs.get("scope") || "all", sort: qs.get("sort") || "due" };
  const p = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => v && p.set(k, v));
  main().innerHTML = `<div class="page-head"><h1>Tasks</h1><div class="actions"><a class="btn btn-primary" href="#/tasks/new">+ New task</a></div></div>
    <form class="filters card" id="filterForm" role="search" aria-label="Filter tasks">
      <div class="field"><label for="f-q">Search</label><input id="f-q" name="q" value="${esc(f.q)}" placeholder="Title or description"></div>
      <div class="field"><label for="f-status">Status</label><select id="f-status" name="status"><option value="">Any</option>${Object.entries(STATUS).map(([k, v]) => `<option value="${k}" ${f.status === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      ${isMgr() ? `<div class="field"><label for="f-assignee">Assignee</label><select id="f-assignee" name="assignee_id"><option value="">Anyone</option>${people.people.map((u) => `<option value="${u.id}" ${f.assignee_id == u.id ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="f-prio">Priority</label><select id="f-prio" name="priority"><option value="">Any</option>${["urgent", "high", "medium", "low"].map((x) => `<option ${f.priority === x ? "selected" : ""}>${x}</option>`).join("")}</select></div>
      <div class="field"><label for="f-flag">Show</label><select id="f-flag" name="flag"><option value="">All</option>
        ${[["overdue", "Overdue"], ["due_soon", "Due soon"], ["blocked", "Blocked"], ["awaiting_approval", "Awaiting approval"], ["unassigned", "Unassigned"]].map(([k, v]) => `<option value="${k}" ${f.flag === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><label for="f-scope">Scope</label><select id="f-scope" name="scope">${[["all", "All I can see"], ["mine", "Assigned to me"], ["created", "Created by me"], ...(isMgr() ? [["team", "My team"]] : [])].map(([k, v]) => `<option value="${k}" ${f.scope === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><label for="f-sort">Sort by</label><select id="f-sort" name="sort">${[["due", "Due date"], ["priority", "Priority"], ["updated", "Recently updated"], ["created", "Newest"]].map(([k, v]) => `<option value="${k}" ${f.sort === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field" id="catField"></div>
      <button class="btn" type="submit">Apply</button> <a class="btn" href="#/tasks">Reset</a>
    </form><div id="taskResults">${loadingHtml("Loading tasks…")}</div>`;
  $("#filterForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const np = new URLSearchParams();
    new FormData(ev.target).forEach((v, k) => v && np.set(k, v));
    location.hash = `#/tasks?${np}`;
  });
  const data = await api("GET", `/api/tasks?${p}`);
  $("#catField").innerHTML = `<label for="f-cat">Category</label><select id="f-cat" name="category"><option value="">Any</option>${data.categories.map((c) => `<option ${f.category === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
  $("#taskResults").innerHTML = data.tasks.length
    ? `<p class="muted small" role="status">${data.tasks.length} task${data.tasks.length === 1 ? "" : "s"}</p><div class="table-wrap"><table><caption class="sr-only">Tasks</caption>
      <thead><tr><th scope="col">Task</th><th scope="col">Status</th><th scope="col">Priority</th><th scope="col">Assignee</th><th scope="col">Due</th><th scope="col" class="num">Est. h</th></tr></thead>
      <tbody>${data.tasks.map((t) => `<tr><td><a href="#/tasks/${t.id}">${esc(t.title)}</a> <span class="muted small mono">#${t.id}</span><div class="small muted">${esc(t.category)}${t.repeats ? ` · ↻ ${esc(t.repeats)}` : ""}</div></td>
        <td>${statusBadge(t.status)} ${flagBadges(t)}</td><td>${prioBadge(t.priority)}</td><td>${esc(t.assignee_name)}</td>
        <td>${fmtDate(t.due_date)}</td><td class="num">${t.estimated_hours ?? "—"}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="card">${emptyHtml("🔍", p.toString() ? "No tasks match these filters." : "No tasks yet.", `<a class="btn btn-primary" href="#/tasks/new">Create a task</a>`)}</div>`;
  enhanceTaskList(data.tasks);   // bulk actions and calendar export (extras.js)
}

async function pageTaskForm(id) {
  const people = await getPeople();
  const t = id ? await api("GET", `/api/tasks/${id}`) : null;
  if (t && !t.can.edit && !t.can.progress) throw new Error("You can't edit this task.");
  const coreDisabled = t && !t.can.edit ? "disabled" : "";
  const localDT = (iso) => { if (!iso) return ""; const d = new Date(iso); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
  const parent = new URLSearchParams(location.hash.split("?")[1] || "").get("parent");
  main().innerHTML = `<div class="page-head"><div><h1>${t ? `Edit task #${t.id}` : "New task"}</h1>
    <p class="muted">${t ? esc(t.title) : isMgr() ? "Create and assign work to yourself or your team." : "Add work you've identified — do it yourself, or propose it to your manager."}</p></div></div>
    <form class="card" id="taskForm" novalidate>
      ${t && !t.can.edit ? `<p class="callout">This task was assigned by your manager, so you can update the reminder and actual effort only.</p>` : ""}
      <div class="field"><label for="title">Title <span class="req" aria-hidden="true">*</span></label>
        <input id="title" name="title" required minlength="3" maxlength="200" value="${esc(t?.title)}" ${coreDisabled}></div>
      <div class="field"><label for="description">Description</label><span class="hint" id="h-desc">What does "done" look like?</span>
        <textarea id="description" name="description" maxlength="5000" data-hint="h-desc" aria-describedby="h-desc" ${coreDisabled}>${esc(t?.description)}</textarea></div>
      <div class="form-grid">
        ${!t ? (isMgr()
          ? `<div class="field"><label for="assignee_id">Assignee</label><select id="assignee_id" name="assignee_id"><option value="">Unassigned</option>
              ${people.people.filter((u) => people.assignable_ids.includes(u.id)).map((u) => `<option value="${u.id}">${esc(u.full_name)}${u.is_me ? " (me)" : ""}</option>`).join("")}</select></div>`
          : `<fieldset class="field"><legend><strong>Who will do it?</strong></legend>
              <label class="check"><input type="radio" name="mode" value="self" checked> I'll do it myself</label>
              <label class="check"><input type="radio" name="mode" value="proposed"> Unassigned — propose to my manager</label>
              <span class="hint">Your manager will be asked to accept the task.</span></fieldset>`) : ""}
        <div class="field"><label for="priority">Priority</label><select id="priority" name="priority" ${coreDisabled}>${["low", "medium", "high", "urgent"].map((p) => `<option ${(t?.priority || "medium") === p ? "selected" : ""}>${p}</option>`).join("")}</select></div>
        <div class="field"><label for="category">Category</label><input id="category" name="category" required maxlength="60" value="${esc(t?.category || "General")}" list="catList" ${coreDisabled}>
          <datalist id="catList">${["General", "Development", "QA", "Design", "Reporting", "Data", "Research", "Admin", "Documentation", "Meetings", "Teaching"].map((c) => `<option value="${c}">`).join("")}</datalist></div>
        <div class="field"><label for="estimated_hours">Estimated effort (hours)</label><input id="estimated_hours" name="estimated_hours" type="number" min="0" max="1000" step="0.5" value="${t?.estimated_hours ?? ""}" ${coreDisabled}></div>
        ${t ? `<div class="field"><label for="actual_hours">Actual effort (hours)</label><input id="actual_hours" name="actual_hours" type="number" min="0" max="1000" step="0.5" value="${t.actual_hours ?? ""}"></div>` : ""}
        <div class="field"><label for="start_date">Start date</label><input id="start_date" name="start_date" type="date" value="${esc(t?.start_date)}" ${coreDisabled}></div>
        <div class="field"><label for="due_date">Due date</label><input id="due_date" name="due_date" type="date" value="${esc(t?.due_date)}" ${coreDisabled}></div>
        <div class="field"><label for="reminder_at">Reminder (optional)</label><input id="reminder_at" name="reminder_at" type="datetime-local" value="${localDT(t?.reminder_at)}"></div>
      </div>
      ${parent ? `<input type="hidden" name="parent_id" value="${esc(parent)}"><p class="muted small">This will be a subtask of #${esc(parent)}.</p>` : ""}
      <div class="action-bar"><button class="btn btn-primary" type="submit" id="saveTask">${t ? "Save changes" : "Create task"}</button>
        <a class="btn" href="${t ? `#/tasks/${t.id}` : "#/tasks"}">Cancel</a></div>
    </form>`;
  $("#taskForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const form = ev.target;
    const ok = validateForm(form, (fm) => {
      const e = {};
      if (fm.start_date.value && fm.due_date.value && fm.due_date.value < fm.start_date.value) e.due_date = "Due date can't be before the start date.";
      if (!t && fm.due_date.value && fm.due_date.value < todayISO()) e.due_date = "Due date is in the past.";
      return e;
    });
    if (!ok) return;
    const num = (v) => (v === "" ? null : Number(v));
    const body = {};
    if (!coreDisabled) Object.assign(body, { title: form.title.value, description: form.description.value, priority: form.priority.value,
      category: form.category.value, estimated_hours: num(form.estimated_hours.value), start_date: form.start_date.value || null, due_date: form.due_date.value || null });
    if (form.reminder_at.value) body.reminder_at = new Date(form.reminder_at.value).toISOString();
    else if (t) body.clear_reminder = true;
    if (t) { if (form.actual_hours) body.actual_hours = num(form.actual_hours.value); }
    else {
      if (isMgr()) body.assignee_id = form.assignee_id.value ? Number(form.assignee_id.value) : null;
      else body.mode = form.querySelector("input[name=mode]:checked").value;
      if (form.parent_id) body.parent_id = Number(form.parent_id.value);
    }
    try {
      const saved = await withBusy($("#saveTask"), () => (t ? api("PATCH", `/api/tasks/${t.id}`, body) : api("POST", "/api/tasks", body)));
      toast(t ? "Changes saved" : "Task created");
      location.hash = `#/tasks/${saved.id}`;
    } catch (e) { formError(form, e.message); }
  });
}

async function pageTaskDetail(id) {
  const t = await api("GET", `/api/tasks/${id}`);
  S.ctxTaskId = t.id; S.ctxCanReview = t.can.review;
  const people = t.can.assign ? await getPeople() : null;
  const evLabel = { created: "Created", status_changed: "Status changed", assigned: "Assigned", reassigned: "Reassigned", updated: "Updated", commented: "Commented",
    submitted: "Submitted for approval", approved: "Approved", changes_requested: "Changes requested",
    task_accepted: "Accepted by manager", task_declined: "Declined by manager", progress: "Progress updated", checklist: "Checklist",
    evidence_added: "Evidence added", evidence_removed: "Evidence removed", evidence_rule: "Evidence rule changed", recurrence: "Repeat" };
  main().innerHTML = `<nav aria-label="Breadcrumb" class="small"><a href="#/tasks">Tasks</a> › #${t.id}</nav>
    <div class="page-head"><div><h1>${esc(t.title)}</h1>
      <div class="task-meta">${statusBadge(t.status)} ${flagBadges(t)} ${prioBadge(t.priority)} <span>${esc(t.category)}</span> <span>${esc(relDue(t.due_date))}</span></div></div></div>
    ${t.intake_status === "pending" ? `<div class="callout callout-intake" role="status"><strong>Awaiting manager acceptance.</strong> ${esc(t.creator_name)} created this task; their manager will accept or decline it.
      ${t.can.intake_review ? `<div class="action-bar"><button class="btn btn-primary" id="intakeAccept">Accept task</button><button class="btn btn-danger" id="intakeDecline">Decline</button></div>` : ""}</div>` : ""}
    ${t.intake_status === "declined" ? `<div class="callout callout-declined" role="status"><strong>Declined</strong> by ${esc(t.intake_reviewed_by_name || "manager")} on ${fmtDateTime(t.intake_reviewed_at)}${t.intake_note ? `: “${esc(t.intake_note)}”` : ""}. This task is closed.</div>` : ""}
    ${t.intake_status === "accepted" ? `<p class="small muted">Accepted by ${esc(t.intake_reviewed_by_name || "manager")} on ${fmtDateTime(t.intake_reviewed_at)}${t.intake_note ? `: “${esc(t.intake_note)}”` : ""}</p>` : ""}
    <div class="action-bar" role="toolbar" aria-label="Task actions">
      ${t.can.progress ? t.can.transitions.map((s) => `<button class="btn" data-status="${s}">${actionLabel(t, s)}</button>`).join("") : ""}
      ${t.can.submit ? `<button class="btn btn-primary" id="submitBtn">Submit for approval</button>` : ""}
      ${t.can.review ? `<button class="btn btn-primary" id="approveBtn">Approve</button><button class="btn btn-danger" id="changesBtn">Request changes</button>` : ""}
      ${t.can.assign ? `<button class="btn" id="assignBtn">${t.assignee_id ? "Reassign" : "Assign"}</button>` : ""}
      ${t.can.edit || t.can.progress ? `<a class="btn" href="#/tasks/${t.id}/edit">Edit</a>` : ""}
      <button class="btn" id="remindBtn">Set reminder</button>
      <button class="btn btn-ai" id="aiBreak">✦ Suggest subtasks</button>
      ${t.can.review ? `<button class="btn btn-ai" id="aiReview">✦ Review brief</button>` : ""}
    </div>
    <div class="detail">
      <div class="grid">
        <section class="card" aria-labelledby="h-desc"><h2 id="h-desc">Description</h2>
          ${t.description ? `<p class="desc">${esc(t.description)}</p>` : `<p class="muted">No description.</p>`}</section>
        <div id="taskExtras" class="grid"></div>
        ${t.subtasks.length || t.can.edit ? `<section class="card" aria-labelledby="h-sub"><h2 id="h-sub">Subtasks <span class="count">${t.subtasks.length}</span></h2>
          ${t.subtasks.length ? `<ul class="task-list" role="list">${t.subtasks.map((s) => `<li class="task-item"><a class="title" href="#/tasks/${s.id}">${esc(s.title)}</a><div class="task-side">${statusBadge(s.status)}<span class="small muted">${esc(s.assignee_name)}</span></div></li>`).join("")}</ul>` : `<p class="muted small">No subtasks. Large task? Ask the assistant to suggest a breakdown.</p>`}
          <a class="btn btn-sm" href="#/tasks/new?parent=${t.id}">+ Add subtask</a></section>` : ""}
        <section class="card" aria-labelledby="h-com"><h2 id="h-com">Comments &amp; progress notes <span class="count">${t.comments.length}</span></h2>
          ${t.comments.length ? t.comments.map((c) => `<article class="comment k-${esc(c.kind)}"><div class="comment-head"><strong>${esc(c.author)}</strong><span>${esc(c.kind)}</span><time datetime="${esc(c.created_at)}">${fmtDateTime(c.created_at)}</time>${c.via_ai ? `<span class="flag flag-ai">via assistant (confirmed)</span>` : ""}</div><div class="desc">${esc(c.body)}</div></article>`).join("") : `<p class="muted small">No comments yet.</p>`}
          <form id="commentForm" novalidate><div class="field"><label for="cbody">Add a note</label><textarea id="cbody" name="body" required maxlength="5000" rows="3"></textarea></div>
            <div class="form-grid"><div class="field"><label for="ckind">Type</label><select id="ckind" name="kind"><option value="comment">Comment</option><option value="progress">Progress update</option><option value="blocker">Blocker</option></select></div></div>
            <button class="btn btn-primary" type="submit" id="commentBtn">Post note</button></form></section>
        <section class="card" aria-labelledby="h-hist"><h2 id="h-hist">History</h2><ol class="timeline">
          ${t.history.map((e) => `<li><strong>${esc(evLabel[e.event_type] || e.event_type)}</strong> by ${esc(e.actor)} ${e.via_ai ? `<span class="flag flag-ai">via assistant</span>` : ""}
            <div class="small muted"><time datetime="${esc(e.created_at)}">${fmtDateTime(e.created_at)}</time>${e.from || e.to ? ` · ${esc(e.from || "")}${e.from && e.to ? " → " : ""}${esc(e.to || "")}` : ""}</div>
            ${e.note && e.event_type !== "commented" ? `<div class="small">${esc(e.note)}</div>` : ""}</li>`).join("")}</ol></section>
      </div>
      <div class="grid">
        <section class="card" aria-labelledby="h-det"><h2 id="h-det">Details</h2><dl class="kv">
          <dt>Assignee</dt><dd>${esc(t.assignee_name)}</dd><dt>Created by</dt><dd>${esc(t.creator_name)}</dd>
          <dt>Origin</dt><dd>${{ assigned: "Assigned by manager", self: "Self-identified", proposed: "Proposed — needs an owner" }[t.source] || esc(t.source)}</dd>
          <dt>Start</dt><dd>${fmtDate(t.start_date)}</dd><dt>Due</dt><dd>${fmtDate(t.due_date)}</dd>
          <dt>Estimate</dt><dd>${t.estimated_hours != null ? t.estimated_hours + " h" : "—"}</dd><dt>Actual</dt><dd>${t.actual_hours != null ? t.actual_hours + " h" : "—"}</dd>
          <dt>Reminder</dt><dd>${fmtDateTime(t.reminder_at)}</dd>
          ${t.parent_id ? `<dt>Parent</dt><dd><a href="#/tasks/${t.parent_id}">#${t.parent_id}</a></dd>` : ""}
          <dt>Created</dt><dd>${fmtDateTime(t.created_at)}</dd><dt>Updated</dt><dd>${fmtDateTime(t.updated_at)}</dd>
          ${t.reviewed_by_name ? `<dt>Reviewed by</dt><dd>${esc(t.reviewed_by_name)}</dd>` : ""}</dl></section>
        <section class="card" aria-labelledby="h-appr"><h2 id="h-appr">Approval record</h2>
          ${t.approvals.length ? `<ol class="timeline">${t.approvals.map((a) => `<li><strong>${{ pending: "Awaiting review", approved: "Approved", changes_requested: "Changes requested", withdrawn: "Withdrawn" }[a.decision]}</strong>
            <div class="small muted">Submitted by ${esc(a.submitted_by)} · ${fmtDateTime(a.submitted_at)}${a.actual_hours != null ? ` · ${a.actual_hours} h actual` : ""}</div>
            ${a.note ? `<div class="small">“${esc(a.note)}”</div>` : ""}
            ${a.reviewer ? `<div class="small">Reviewed by <strong>${esc(a.reviewer)}</strong> on ${fmtDateTime(a.decided_at)}${a.comment ? `: “${esc(a.comment)}”` : ""}</div>` : ""}</li>`).join("")}</ol>` : `<p class="muted small">Not submitted yet.</p>`}</section>
      </div>
    </div>`;

  const refresh = () => pageTaskDetail(id).then(refreshCounts);
  $$("[data-status]").forEach((b) => b.addEventListener("click", () => {
    const st = b.dataset.status;
    if (st === "blocked") {
      openDialog({ title: "What is blocking this task?", submitLabel: "Mark blocked",
        body: `<div class="field"><label for="bnote">Blocker <span class="req" aria-hidden="true">*</span></label><span class="hint" id="bhint">Your manager is notified. Be specific so it can be unblocked.</span><textarea id="bnote" name="note" required minlength="3" maxlength="2000" data-hint="bhint" aria-describedby="bhint"></textarea></div>`,
        onSubmit: async (f) => { await api("POST", `/api/tasks/${id}/status`, { status: st, note: f.note.value }); toast("Marked as blocked; your manager has been notified"); refresh(); } });
    } else {
      withBusy(b, () => api("POST", `/api/tasks/${id}/status`, { status: st })).then(() => { toast(`Status: ${STATUS[st]}`); refresh(); }).catch((e) => toast(e.message, "error"));
    }
  }));
  $("#submitBtn")?.addEventListener("click", () => openDialog({ title: "Submit for approval", submitLabel: "Submit",
    body: `<div class="field"><label for="snote">Summary of what you did</label><textarea id="snote" name="note" maxlength="5000"></textarea></div>
      <div class="field"><label for="sact">Actual effort (hours)</label><input id="sact" name="actual_hours" type="number" min="0" max="1000" step="0.5" value="${t.actual_hours ?? ""}"></div>`,
    onSubmit: async (f) => { await api("POST", `/api/tasks/${id}/submit`, { note: f.note.value, actual_hours: f.actual_hours.value === "" ? null : Number(f.actual_hours.value) }); toast("Submitted — your manager has been notified"); refresh(); } }));
  const review = (decision) => openDialog({ title: decision === "approve" ? "Approve this task" : "Request changes", submitLabel: decision === "approve" ? "Approve" : "Request changes", danger: decision !== "approve",
    body: `<p class="small muted">Your decision is recorded with your name and the time.</p><div class="field"><label for="rcom">${decision === "approve" ? "Comment (optional)" : "What needs to change?"}${decision !== "approve" ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>
      <textarea id="rcom" name="comment" maxlength="5000" ${decision !== "approve" ? "required minlength=3" : ""}></textarea></div>`,
    onSubmit: async (f) => { await api("POST", `/api/tasks/${id}/review`, { decision, comment: f.comment.value }); toast(decision === "approve" ? "Approved" : "Changes requested"); refresh(); } });
  $("#approveBtn")?.addEventListener("click", () => review("approve"));
  $("#intakeAccept")?.addEventListener("click", () => intakeDialog(t, "accept", refresh));
  $("#intakeDecline")?.addEventListener("click", () => intakeDialog(t, "decline", refresh));
  $("#changesBtn")?.addEventListener("click", () => review("request_changes"));
  $("#assignBtn")?.addEventListener("click", () => openDialog({ title: t.assignee_id ? "Reassign task" : "Assign task", submitLabel: "Save",
    body: `<div class="field"><label for="anew">Assign to</label><select id="anew" name="assignee_id" required><option value="">Choose a person…</option>
      ${people.people.filter((u) => people.assignable_ids.includes(u.id)).map((u) => `<option value="${u.id}" ${u.id === t.assignee_id ? "selected" : ""}>${esc(u.full_name)}${u.open_tasks != null ? ` — ${u.open_tasks} open` : ""}</option>`).join("")}</select></div>
      <div class="field"><label for="anote">Note to the assignee (optional)</label><textarea id="anote" name="note" maxlength="1000"></textarea></div>`,
    onSubmit: async (f) => { await api("POST", `/api/tasks/${id}/assign`, { assignee_id: Number(f.assignee_id.value), note: f.note.value }); toast("Assignment updated"); refresh(); } }));
  $("#remindBtn").addEventListener("click", () => openDialog({ title: "Set a reminder", submitLabel: "Add reminder",
    body: `<div class="field"><label for="rat">Remind me at</label><input id="rat" name="remind_at" type="datetime-local" required></div>
      <div class="field"><label for="rnote">Note (optional)</label><input id="rnote" name="note" maxlength="300"></div>`,
    onSubmit: async (f) => { await api("POST", "/api/reminders", { task_id: t.id, remind_at: new Date(f.remind_at.value).toISOString(), note: f.note.value }); toast("Reminder set"); } }));
  $("#commentForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f)) return;
    try { await withBusy($("#commentBtn"), () => api("POST", `/api/tasks/${id}/comments`, { body: f.body.value, kind: f.kind.value })); toast("Note posted"); refresh(); }
    catch (e) { formError(f, e.message); }
  });
  $("#aiBreak").addEventListener("click", () => askAssistant(`Break down task #${t.id} into suggested subtasks.`));
  $("#aiReview")?.addEventListener("click", () => askAssistant(`Give me a neutral review brief for the submission on task #${t.id} with suggested review questions.`));
  enhanceTaskDetail(t);            // duplicate, repeat badge, @mention hint (extras.js)
  renderTaskExtras(t, refresh);   // completion, time log, repeat and analysis panels (completion.js, extras.js)
}

async function intakeDialog(t, decision, done) {
  const people = decision === "accept" ? await getPeople() : null;
  const options = people ? people.people.filter((u) => people.assignable_ids.includes(u.id)) : [];
  const defaultId = t.assignee_id || t.creator_id;
  openDialog({ title: decision === "accept" ? `Accept “${t.title}”` : `Decline “${t.title}”`,
    submitLabel: decision === "accept" ? "Accept task" : "Decline task", danger: decision !== "accept",
    body: `<p class="small muted">Created by ${esc(t.creator_name)}. Your decision is recorded with your name and the time, and ${esc(t.creator_name)} is notified.</p>
      ${decision === "accept" ? `<div class="field"><label for="iassign">Owner</label><select id="iassign" name="assignee_id">${options.map((u) => `<option value="${u.id}" ${u.id === defaultId ? "selected" : ""}>${esc(u.full_name)}${u.is_me ? " (me)" : ""}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="icom">${decision === "accept" ? "Comment (optional)" : "Reason for declining"}${decision !== "accept" ? ' <span class="req" aria-hidden="true">*</span>' : ""}</label>
      <textarea id="icom" name="comment" maxlength="2000" ${decision !== "accept" ? "required minlength=3" : ""}></textarea></div>`,
    onSubmit: async (f) => {
      const body = { decision, comment: f.comment.value };
      if (f.assignee_id) body.assignee_id = Number(f.assignee_id.value);
      await api("POST", `/api/tasks/${t.id}/intake`, body);
      toast(decision === "accept" ? "Task accepted" : "Task declined");
      refreshCounts(); done();
    } });
}

async function pageApprovals() {
  const d = await api("GET", "/api/tasks/approvals");
  main().innerHTML = `<div class="page-head"><div><h1>Approvals</h1><p class="muted">Tasks your team created and work they submitted. Only you can accept, approve or request changes.</p></div></div>
    <section class="card" aria-labelledby="h-intake"><h2 id="h-intake">New tasks created by your team <span class="count">${d.intake_pending.length}</span></h2>
    ${d.intake_pending.length ? `<ul class="task-list" role="list">${d.intake_pending.map((t) => `<li class="task-item"><div><a class="title" href="#/tasks/${t.id}">${esc(t.title)}</a> <span class="muted small mono">#${t.id}</span>
        <div class="task-meta"><span>Created by ${esc(t.creator_name)}</span><span>${t.source === "proposed" ? "Unassigned — needs an owner" : `Will be done by ${esc(t.assignee_name)}`}</span>${prioBadge(t.priority)}<span>${esc(relDue(t.due_date))}</span>${t.estimated_hours != null ? `<span>${t.estimated_hours}h est.</span>` : ""}</div>
        ${t.description ? `<p class="small">${esc(t.description.slice(0, 220))}${t.description.length > 220 ? "…" : ""}</p>` : ""}</div>
        <div class="task-side"><button class="btn btn-sm btn-primary" data-accept="${t.id}">Accept</button><button class="btn btn-sm btn-danger" data-decline="${t.id}">Decline</button></div></li>`).join("")}</ul>`
      : emptyHtml("📥", "No new employee-created tasks to accept.")}</section><br>
    <section class="card" aria-labelledby="h-pend"><h2 id="h-pend">Completed work waiting for approval <span class="count">${d.pending.length}</span></h2>
    ${d.pending.length ? `<ul class="task-list" role="list">${d.pending.map((t) => `<li class="task-item"><div><a class="title" href="#/tasks/${t.id}">${esc(t.title)}</a> <span class="muted small mono">#${t.id}</span>
        <div class="task-meta"><span>👤 ${esc(t.assignee_name)}</span><span>Submitted ${fmtDateTime(t.submitted_at)}</span><span>${relDue(t.due_date)}</span>
        ${t.estimated_hours != null ? `<span>${t.estimated_hours}h est. / ${t.actual_hours ?? "?"}h actual</span>` : ""}</div>
        ${t.submission_note ? `<p class="small">“${esc(t.submission_note)}”</p>` : ""}</div>
        <div class="task-side"><a class="btn btn-sm btn-primary" href="#/tasks/${t.id}">Open to review</a><button class="btn btn-sm btn-ai" data-brief="${t.id}">✦ Brief</button></div></li>`).join("")}</ul>`
      : emptyHtml("✅", "Nothing is waiting for your review.")}</section><br>
    <section class="card" aria-labelledby="h-rec"><h2 id="h-rec">Your recent decisions</h2>
    ${d.recent_decisions.length ? `<div class="table-wrap"><table><thead><tr><th>Task</th><th>Decision</th><th>Comment</th><th>When</th></tr></thead><tbody>
      ${d.recent_decisions.map((r) => `<tr><td><a href="#/tasks/${r.task_id}">${esc(r.task_title)}</a></td><td>${statusBadge(r.decision === "approved" ? "approved" : "needs_changes")}</td><td>${esc(r.comment || "—")}</td><td>${fmtDateTime(r.decided_at)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted small">No decisions yet.</p>`}</section>`;
  $$("[data-brief]").forEach((b) => b.addEventListener("click", () => askAssistant(`Give me a neutral review brief for the submission on task #${b.dataset.brief} with suggested review questions.`)));
  const byId = Object.fromEntries(d.intake_pending.map((t) => [t.id, t]));
  $$("[data-accept]").forEach((b) => b.addEventListener("click", () => intakeDialog(byId[b.dataset.accept], "accept", pageApprovals)));
  $$("[data-decline]").forEach((b) => b.addEventListener("click", () => intakeDialog(byId[b.dataset.decline], "decline", pageApprovals)));
}
