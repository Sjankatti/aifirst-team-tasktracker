/* AI FIRST Team (TaskTracker) front end — dependency-free, CSP-friendly (no inline scripts or styles). */
"use strict";

const S = { user: null, csrf: null, features: {}, people: null, conversationId: null, route: null, ctxTaskId: null, ctxCanReview: false };
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const main = () => $("#main");

/* ---------------------------------------------------------------- utilities */
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const STATUS = { not_started: "Not Started", in_progress: "In Progress", blocked: "Blocked", submitted: "Submitted for Approval", approved: "Approved", needs_changes: "Needs Changes" };
const ACTION_LABEL = { in_progress: "Start / resume", blocked: "Mark blocked", not_started: "Move to Not Started" };
const actionLabel = (t, s) => (t.status === "submitted" ? "Withdraw submission" : t.status === "approved" ? "Reopen" : ACTION_LABEL[s] || STATUS[s]);
const todayISO = () => new Date().toLocaleDateString("en-CA");
function fmtDate(d) {
  if (!d) return "—";
  const dt = new Date(d.length === 10 ? d + "T00:00:00" : d);
  return dt.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}
function fmtDateTime(d) {
  if (!d) return "—";
  return new Date(d).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}
function relDue(d) {
  if (!d) return "No due date";
  const days = Math.round((new Date(d + "T00:00:00") - new Date(todayISO() + "T00:00:00")) / 86400000);
  if (days === 0) return "Due today";
  if (days === 1) return "Due tomorrow";
  if (days === -1) return "Due yesterday";
  return days < 0 ? `${-days} days overdue` : `Due in ${days} days`;
}
const statusBadge = (s) => `<span class="status st-${esc(s)}">${esc(STATUS[s] || s)}</span>`;
const prioBadge = (p) => `<span class="prio prio-${esc(p)}"><span class="sr-only">Priority: </span>${esc(p)}</span>`;
function flagBadges(t) {
  let h = "";
  if (t.overdue) h += `<span class="flag flag-overdue">Overdue</span>`;
  else if (t.due_soon && t.due_date !== todayISO()) h += `<span class="flag flag-due_soon">Due soon</span>`;
  if (t.intake_status === "pending") h += `<span class="flag flag-intake">Awaiting manager acceptance</span>`;
  else if (t.intake_status === "declined") h += `<span class="flag flag-declined">Declined</span>`;
  return h;
}
const initials = (n) => n.split(/\s+/).map((x) => x[0]).slice(0, 2).join("").toUpperCase();
const isMgr = () => S.user && S.user.role === "manager";

/* Use the official logo file (static/dsu-logo.png) when it exists; otherwise show a plain "DSU" text badge. */
function applyLogoFallback(root = document) {
  $$("img[data-logo]", root).forEach((img) => {
    const swap = () => { const b = document.createElement("span"); b.className = img.className + " logo-fallback"; b.setAttribute("aria-hidden", "true"); b.textContent = "DSU"; img.replaceWith(b); };
    if (img.complete && img.naturalWidth === 0) swap(); else img.addEventListener("error", swap, { once: true });
  });
}

function toast(msg, type = "success") {
  const el = document.createElement("div");
  el.className = `toast t-${type}`;
  el.textContent = msg;
  $("#toasts").appendChild(el);
  setTimeout(() => el.remove(), type === "error" ? 7000 : 4000);
}

async function api(method, path, body) {
  const opts = { method, headers: { Accept: "application/json" }, credentials: "same-origin" };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  if (method !== "GET" && S.csrf) opts.headers["X-CSRF-Token"] = S.csrf;
  let res;
  try { res = await fetch(path, opts); }
  catch { throw new Error("Network error — check your connection and try again."); }
  if (res.status === 401 && !path.startsWith("/api/auth/login")) { S.user = null; location.hash = "#/login"; throw new Error("Your session has ended. Please sign in again."); }
  const data = res.headers.get("content-type")?.includes("json") ? await res.json() : null;
  if (!res.ok) {
    const e = new Error((data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))) || `Request failed (${res.status})`);
    e.status = res.status; throw e;
  }
  return data;
}

function loadingHtml(label = "Loading…") { return `<div class="loading" role="status"><span class="spinner" aria-hidden="true"></span>${esc(label)}</div>`; }
function errorHtml(err, retry = true) {
  return `<div class="error-box" role="alert"><strong>Something went wrong.</strong> ${esc(err.message)} ${retry ? `<button class="btn btn-sm" data-retry>Try again</button>` : ""}</div>`;
}
function emptyHtml(icon, text, actionHtml = "") { return `<div class="empty"><span class="big" aria-hidden="true">${icon}</span><p>${esc(text)}</p>${actionHtml}</div>`; }

/* Form validation: native constraints + accessible inline messages */
function validateForm(form, extra = () => ({})) {
  $$(".error-text", form).forEach((e) => e.remove());
  $$("[aria-invalid]", form).forEach((e) => { e.removeAttribute("aria-invalid"); });
  const errors = {};
  $$("input, select, textarea", form).forEach((el) => { if (el.name && !el.checkValidity()) errors[el.name] = el.validationMessage; });
  Object.assign(errors, extra(form));
  let first = null;
  for (const [name, msg] of Object.entries(errors)) {
    const el = form.elements[name];
    if (!el) continue;
    const id = `err-${form.id || "f"}-${name}`;
    el.setAttribute("aria-invalid", "true");
    el.setAttribute("aria-describedby", [el.dataset.hint, id].filter(Boolean).join(" "));
    const p = document.createElement("p"); p.className = "error-text"; p.id = id; p.textContent = msg;
    el.insertAdjacentElement("afterend", p);
    first = first || el;
  }
  if (first) first.focus();
  return !first;
}
function formError(form, msg) {
  let box = $(".form-error", form);
  if (!box) { box = document.createElement("div"); box.className = "form-error"; box.setAttribute("role", "alert"); form.prepend(box); }
  box.textContent = msg;
}
async function withBusy(btn, fn) {
  const label = btn ? btn.innerHTML : "";
  if (btn) { btn.disabled = true; btn.setAttribute("aria-busy", "true"); btn.innerHTML = `<span class="spinner" aria-hidden="true"></span> Working…`; }
  try { return await fn(); }
  finally { if (btn) { btn.disabled = false; btn.removeAttribute("aria-busy"); btn.innerHTML = label; } }
}

/* Dialog helper (native <dialog>: focus-trapped, Esc to close) */
function openDialog({ title, body, submitLabel = "Save", danger = false, onSubmit, wide = false }) {
  const dlg = $("#dialog");
  const opener = document.activeElement;
  dlg.innerHTML = `<form method="dialog" class="dialog-body" id="dlgForm" novalidate>
      <h2 id="dialogTitle">${esc(title)}</h2>${body}
      <div class="dialog-actions"><button type="button" class="btn" data-close>${onSubmit ? "Cancel" : "Done"}</button>
      ${onSubmit ? `<button type="submit" class="btn ${danger ? "btn-danger" : "btn-primary"}" id="dlgSubmit">${esc(submitLabel)}</button>` : ""}</div></form>`;
  dlg.style.width = wide ? "min(860px, 96vw)" : "";
  const form = $("#dlgForm", dlg);
  const close = () => { dlg.close(); if (opener && opener.focus) opener.focus(); };
  $("[data-close]", dlg).addEventListener("click", close);
  dlg.addEventListener("cancel", () => setTimeout(() => opener && opener.focus && opener.focus()), { once: true });
  if (onSubmit) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      if (!validateForm(form)) return;
      try { await withBusy($("#dlgSubmit"), () => onSubmit(form)); close(); }
      catch (e) { formError(form, e.message); }
    });
  }
  dlg.showModal();
  const firstInput = $("input, select, textarea", form);
  (firstInput || $("[data-close]", dlg)).focus();
  return dlg;
}

/* ---------------------------------------------------------------- shell & routing */
const routes = [
  [/^#\/login$/, pageLogin, "Sign in", false],
  [/^#\/today$/, pageToday, "Today"],
  [/^#\/tasks$/, pageTasks, "Tasks"],
  [/^#\/tasks\/new$/, pageTaskForm, "New task"],
  [/^#\/tasks\/(\d+)\/edit$/, pageTaskForm, "Edit task"],
  [/^#\/tasks\/(\d+)$/, pageTaskDetail, "Task"],
  [/^#\/approvals$/, pageApprovals, "Approvals", true, true],
  [/^#\/team$/, pageTeam, "Team", true, true],
  [/^#\/reports$/, pageReports, "Reports"],
  [/^#\/reminders$/, pageReminders, "Reminders"],
  [/^#\/settings$/, pageSettings, "Settings"],
  [/^#\/password$/, pageSettings, "Change password"],
  [/^#\/audit$/, pageAudit, "Activity log"],
];

async function router() {
  const hash = location.hash.split("?")[0] || "#/today";
  if (!S.user && hash !== "#/login") {
    try { await loadMe(); } catch { location.hash = "#/login"; return; }
  }
  const match = routes.find(([re]) => re.test(hash));
  if (!match) { location.hash = "#/today"; return; }
  const [re, fn, title, needsAuth = true, mgrOnly = false] = match;
  if (needsAuth && !S.user) { location.hash = "#/login"; return; }
  if (mgrOnly && !isMgr()) { location.hash = "#/today"; return; }
  if (S.user && S.user.must_change_password && hash !== "#/password") { location.hash = "#/password"; return; }
  $("#topbar").hidden = !S.user;
  $$(".mainnav a").forEach((a) => a.toggleAttribute("aria-current", false));
  const navKey = hash.split("/")[1];
  const active = $(`.mainnav a[data-nav="${navKey}"]`);
  if (active) active.setAttribute("aria-current", "page");
  $("#mainNav").classList.remove("open"); $("#navToggle").setAttribute("aria-expanded", "false");
  document.title = `${title} · AI FIRST Team`;
  S.ctxTaskId = null; S.ctxCanReview = false;
  const params = re.exec(hash).slice(1);
  main().innerHTML = loadingHtml();
  try { await fn(...params); }
  catch (e) { main().innerHTML = errorHtml(e); $("[data-retry]", main())?.addEventListener("click", router); }
  renderQuickPrompts();
  const h1 = $("h1", main());
  if (h1) { h1.setAttribute("tabindex", "-1"); h1.focus({ preventScroll: false }); }
}

async function loadMe() {
  const me = await api("GET", "/api/auth/me");
  S.user = me.user; S.csrf = me.csrf_token; S.features = me.features;
  setupShell();
}

function setupShell() {
  applyLogoFallback(document.getElementById("topbar"));
  $("#topbar").hidden = false;
  $$("[data-role=manager]").forEach((el) => (el.hidden = !isMgr()));
  $("#userBtn").textContent = initials(S.user.full_name);
  $("#userBtn").setAttribute("aria-label", `Account menu for ${S.user.full_name}`);
  $("#menuName").textContent = `${S.user.full_name} · ${S.user.role}`;
  $("#aiProvider").textContent = S.features.llm ? S.features.llm_provider : "built-in";
  $("#aiProvider").title = S.features.llm ? "Using the configured LLM" : "No LLM configured; using the built-in assistant";
  refreshCounts();
}

async function refreshCounts() {
  if (!S.user) return;
  try {
    const n = await api("GET", "/api/notifications?unread_only=true");
    const b = $("#unreadCount"); b.hidden = !n.unread; b.textContent = n.unread;
    $("#bell").setAttribute("aria-label", `Notifications, ${n.unread} unread`);
    if (isMgr()) {
      const a = await api("GET", "/api/tasks/approvals");
      const total = a.pending.length + (a.intake_pending || []).length;
      const p = $("#approvalCount"); p.hidden = !total; p.textContent = total;
    }
  } catch { /* non-critical */ }
}

async function getPeople(force = false) {
  if (!S.people || force) S.people = await api("GET", "/api/users");
  return S.people;
}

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
        ${t.estimated_hours != null ? `<span>${t.estimated_hours}h est.</span>` : ""}${t.source === "proposed" ? `<span class="flag flag-due_soon">Needs owner</span>` : ""}</div></div>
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
      <tbody>${data.tasks.map((t) => `<tr><td><a href="#/tasks/${t.id}">${esc(t.title)}</a> <span class="muted small mono">#${t.id}</span><div class="small muted">${esc(t.category)}</div></td>
        <td>${statusBadge(t.status)} ${flagBadges(t)}</td><td>${prioBadge(t.priority)}</td><td>${esc(t.assignee_name)}</td>
        <td>${fmtDate(t.due_date)}</td><td class="num">${t.estimated_hours ?? "—"}</td></tr>`).join("")}</tbody></table></div>`
    : `<div class="card">${emptyHtml("🔍", p.toString() ? "No tasks match these filters." : "No tasks yet.", `<a class="btn btn-primary" href="#/tasks/new">Create a task</a>`)}</div>`;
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
    task_accepted: "Accepted by manager", task_declined: "Declined by manager" };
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

/* Add-employee dialog, shared by the Team page and the manager's Today page */
function addEmployeeDialog(after) {
  openDialog({ title: "Add employee", submitLabel: "Add employee",
    body: `<div class="field"><label for="nname">Full name *</label><input id="nname" name="full_name" required minlength="2" maxlength="120" autocomplete="off"></div>
      <div class="field"><label for="nemail">Work email *</label><input id="nemail" name="email" type="email" required maxlength="254" autocomplete="off"></div>
      <div class="field"><label for="ntitle">Job title</label><input id="ntitle" name="job_title" maxlength="120"></div>
      <div class="field"><label for="nrole">Role</label><select id="nrole" name="role"><option value="employee">Employee</option><option value="manager">Manager (can manage their own team)</option></select></div>
      <div class="field"><label for="npw">Temporary password *</label><span class="hint" id="pwh">At least 10 characters with upper-case, lower-case and a digit. Share it securely.</span>
        <input id="npw" name="password" type="password" required minlength="10" maxlength="200" autocomplete="new-password" data-hint="pwh" aria-describedby="pwh" pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{10,}"></div>`,
    onSubmit: async (f) => {
      const creds = { name: f.full_name.value.trim(), email: f.email.value.trim().toLowerCase(), password: f.password.value };
      await api("POST", "/api/users", { full_name: creds.name, email: creds.email, job_title: f.job_title.value || null, role: f.role.value, password: creds.password });
      S.people = null;
      setTimeout(() => showNewEmployeeCredentials(creds, after), 0); // after this dialog closes
    } });
}

function showNewEmployeeCredentials(c, after) {
  const url = `${location.origin}/`;
  const text = `Hi ${c.name}, your AI FIRST Team account is ready.\nSign in: ${url}\nEmail: ${c.email}\nTemporary password: ${c.password}\nYou'll be asked to choose your own password when you first sign in.`;
  const dlg = openDialog({ title: `${c.name} has been added`,
    body: `<p>Share these sign-in details with ${esc(c.name)} privately (for example in person or by direct message). They will be asked to choose a new password at first sign-in.</p>
      <dl class="creds"><dt>Sign-in page</dt><dd><code>${esc(url)}</code></dd><dt>Email</dt><dd><code>${esc(c.email)}</code></dd><dt>Temporary password</dt><dd><code>${esc(c.password)}</code></dd></dl>
      <p><button type="button" class="btn" id="copyCreds">Copy sign-in details</button> <span class="small muted" id="copyMsg" role="status"></span></p>` });
  $("#copyCreds", dlg).addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(text); $("#copyMsg", dlg).textContent = "Copied"; }
    catch { $("#copyMsg", dlg).textContent = "Copy isn't available here; please copy the details above."; }
  });
  dlg.addEventListener("close", () => after && after(), { once: true });
}

const ACCOUNT_STATUS_CLASS = { active: "st-ok", invited: "st-info", temp_password: "st-warn", locked: "st-danger", deactivated: "st-muted" };
function accountChip(u) {
  return `<span class="acct ${ACCOUNT_STATUS_CLASS[u.status] || "st-muted"}">${esc(u.status_label || (u.is_active ? "Active" : "Deactivated"))}</span>`;
}

async function pageTeam() {
  const d = await getPeople(true);
  const ORDER = { "Manager": 0, "Team Lead": 1, "Team Member": 2, "Intern": 3 };
  const plain = (n) => n.replace(/^(Dr|Mr|Ms|Mrs|Prof)\.\s*/i, "").toLowerCase();
  d.people = [...d.people].sort((a, b) => (a.is_me ? -1 : b.is_me ? 1 : 0) || ((ORDER[a.job_title] ?? 9) - (ORDER[b.job_title] ?? 9)) || plain(a.full_name).localeCompare(plain(b.full_name)));
  const team = d.people.filter((u) => !u.is_me);
  const count = (st) => team.filter((u) => u.status === st).length;
  const tile = (n, label, cls) => `<div class="team-tile ${cls}" role="listitem"><span class="team-tile-n">${n}</span><span class="team-tile-l">${esc(label)}</span></div>`;
  main().innerHTML = `<div class="page-head"><div><h1>Team</h1><p class="muted">People you manage, their account status and current workload. New employees report to you.</p></div>
    <div class="actions"><button class="btn btn-primary" id="addEmp">+ Add employee</button></div></div>
    ${team.length ? `<div class="team-tiles" role="list" aria-label="Team account summary">
      ${tile(team.length, "in your team", "")}${tile(count("active"), "active", "st-ok")}${tile(count("invited"), "haven't signed in yet", "st-info")}
      ${tile(count("temp_password"), "still on temporary password", "st-warn")}${tile(count("deactivated") + count("locked"), "deactivated or locked", "st-muted")}</div>` : ""}
    <div class="table-wrap"><table><caption class="sr-only">Team members</caption><thead><tr><th>Name</th><th>Account status</th><th>Last sign-in</th>
      <th class="num">Open</th><th class="num">Overdue</th><th class="num">Awaiting approval</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>
    ${d.people.map((u) => `<tr><td><strong>${esc(u.full_name)}</strong>${u.is_me ? " (you)" : ""}<div class="small muted">${esc(u.job_title || u.role)} · ${esc(u.email)}</div></td>
      <td>${accountChip(u)}<div class="small muted">Added ${fmtDate(u.added_at)}</div></td>
      <td>${u.last_login_at ? fmtDateTime(u.last_login_at) : '<span class="muted">Never</span>'}</td>
      <td class="num"><a href="#/tasks?assignee_id=${u.id}" aria-label="${u.open_tasks} open tasks for ${esc(u.full_name)}">${u.open_tasks}</a></td>
      <td class="num">${u.overdue_tasks ? `<strong class="danger-text">${u.overdue_tasks}</strong>` : "0"}</td>
      <td class="num">${u.awaiting_approval ? `<a href="#/approvals">${u.awaiting_approval}</a>` : "0"}</td>
      <td class="row-actions">${u.is_me ? `<a class="btn btn-sm" href="#/password">Change my password</a>` : `<button class="btn btn-sm" data-view="${u.id}">Details</button>
        <button class="btn btn-sm" data-edit="${u.id}">Edit</button>
        <button class="btn btn-sm" data-reset="${u.id}" data-name="${esc(u.full_name)}">Reset password</button>
        <button class="btn btn-sm" data-toggle="${u.id}" data-active="${u.is_active}">${u.is_active ? "Deactivate" : "Reactivate"}</button>
        <button class="btn btn-sm btn-danger" data-delete="${u.id}">Delete</button>`}</td></tr>`).join("")}</tbody></table></div>
    ${team.length === 0 ? emptyHtml("👥", "You don't manage anyone yet. Add your first employee.") : ""}`;
  const byId = Object.fromEntries(d.people.map((u) => [String(u.id), u]));
  $("#addEmp").addEventListener("click", () => addEmployeeDialog(pageTeam));
  $$("[data-view]").forEach((b) => b.addEventListener("click", () => employeeDetailDialog(b.dataset.view)));
  $$("[data-delete]").forEach((b) => b.addEventListener("click", () => deleteEmployeeDialog(byId[b.dataset.delete])));
  $$("[data-edit]").forEach((b) => b.addEventListener("click", () => editEmployeeDialog(byId[b.dataset.edit])));
  $$("[data-reset]").forEach((b) => b.addEventListener("click", () => openDialog({ title: `Reset password for ${b.dataset.name}`, submitLabel: "Set temporary password",
    body: `<p class="small muted">${esc(b.dataset.name)} will be signed out everywhere and must choose a new password at their next sign-in. Share the temporary password securely.</p>
      <div class="field"><label for="tpw">Temporary password *</label><span class="hint" id="tpwh">At least 10 characters with upper-case, lower-case and a digit.</span>
      <input id="tpw" name="temporary_password" type="text" required minlength="10" maxlength="200" autocomplete="off" pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{10,}" data-hint="tpwh" aria-describedby="tpwh"></div>`,
    onSubmit: async (f) => { await api("POST", `/api/users/${b.dataset.reset}/reset-password`, { temporary_password: f.temporary_password.value }); toast(`Temporary password set for ${b.dataset.name}`); pageTeam(); } })));
  $$("[data-toggle]").forEach((b) => b.addEventListener("click", async () => {
    const active = b.dataset.active === "true";
    try { await withBusy(b, () => api("PATCH", `/api/users/${b.dataset.toggle}`, { is_active: !active })); toast(active ? "Employee deactivated" : "Employee reactivated"); pageTeam(); }
    catch (e) { toast(e.message, "error"); }
  }));
}

async function employeeDetailDialog(id) {
  let u;
  try { u = await api("GET", `/api/users/${id}`); } catch (e) { toast(e.message, "error"); return; }
  const dlg = openDialog({ title: u.full_name, wide: true,
    body: `<p class="muted">${esc(u.job_title || u.role)} · ${esc(u.email)}</p>
      <dl class="creds"><dt>Account status</dt><dd>${accountChip(u)}</dd>
        <dt>Added</dt><dd>${fmtDate(u.added_at)}</dd>
        <dt>Last sign-in</dt><dd>${u.last_login_at ? fmtDateTime(u.last_login_at) : "Never"}</dd>
        <dt>Tasks</dt><dd>${u.open_tasks} open · ${u.overdue_tasks} overdue · ${u.blocked_tasks} blocked · ${u.awaiting_approval} awaiting your approval · ${u.approved_last_30_days} approved in the last 30 days</dd></dl>
      <h3>Open tasks</h3>
      ${u.open_task_list.length ? `<ul class="plain-list">${u.open_task_list.map((t) => `<li><a href="#/tasks/${t.id}" class="emp-task">#${t.id} ${esc(t.title)}</a> <span class="small muted">· ${esc(t.status_label)} · due ${fmtDate(t.due_date)}</span></li>`).join("")}</ul>` : '<p class="muted">No open tasks.</p>'}` });
  $$(".emp-task", dlg).forEach((a) => a.addEventListener("click", () => dlg.close()));
}

function editEmployeeDialog(u) {
  if (!u) return;
  openDialog({ title: `Edit ${u.full_name}`, submitLabel: "Save changes",
    body: `<div class="field"><label for="ename">Full name *</label><input id="ename" name="full_name" required minlength="2" maxlength="120" value="${esc(u.full_name)}"></div>
      <div class="field"><label for="etitle">Job title</label><input id="etitle" name="job_title" maxlength="120" value="${esc(u.job_title || "")}"></div>
      <div class="field"><label for="eemail">Sign-in email *</label><span class="hint" id="eemailh">They sign in with this address from now on.</span>
        <input id="eemail" name="email" type="email" required maxlength="254" value="${esc(u.email || "")}" aria-describedby="eemailh" data-hint="eemailh"></div>`,
    onSubmit: async (f) => {
      await api("PATCH", `/api/users/${u.id}`, { full_name: f.full_name.value.trim(), job_title: f.job_title.value.trim() || null, email: f.email.value.trim() });
      S.people = null; toast("Changes saved"); pageTeam();
    } });
}

function deleteEmployeeDialog(u) {
  if (!u) return;
  openDialog({ title: `Delete ${u.full_name}?`, submitLabel: "Delete employee", danger: true,
    body: `<p>This permanently closes <strong>${esc(u.full_name)}</strong>'s account:</p>
      <ul><li>They are signed out and can no longer sign in. Their email address can be used again.</li>
        <li>${u.open_tasks ? `Their ${u.open_tasks} unfinished task${u.open_tasks === 1 ? "" : "s"} will be reassigned to you${u.awaiting_approval ? " (pending submissions are withdrawn first)" : ""}.` : "They have no unfinished tasks."}</li>
        <li>Completed work, approvals and the activity log keep their name, so history and reports stay accurate.</li></ul>
      <p class="small muted">If you only want to pause access, use <strong>Deactivate</strong> instead; that can be undone.</p>
      <div class="field"><label class="check"><input type="checkbox" name="confirm" required> I understand this cannot be undone</label></div>`,
    onSubmit: async (f) => {
      if (!f.confirm.checked) throw new Error("Please tick the box to confirm.");
      const r = await api("DELETE", `/api/users/${u.id}`);
      S.people = null;
      toast(`${u.full_name} was deleted${r.reassigned_task_ids.length ? `; ${r.reassigned_task_ids.length} task(s) reassigned to you` : ""}`);
      pageTeam();
    } });
}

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

/* ---------------------------------------------------------------- assistant */
function toggleAssistant(open) {
  const panel = $("#assistant");
  const willOpen = open ?? panel.hidden;
  panel.hidden = !willOpen;
  $("#assistantToggle").setAttribute("aria-expanded", String(willOpen));
  if (willOpen) {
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
    const r = await api("POST", "/api/ai/chat", { message: msg, conversation_id: S.conversationId, context_task_id: S.ctxTaskId });
    S.conversationId = r.conversation_id;
    thinking.remove();
    if (r.notice) addMsg("notice", r.notice);
    addMsg("assistant", r.reply);
    r.proposals.forEach((p) => { const c = proposalCard(p); $("#chatLog").appendChild(c); c.scrollIntoView({ block: "end" }); });
  } catch (e) {
    thinking.remove();
    addMsg("notice", `Sorry — ${e.message}`);
  } finally { $("#chatSend").disabled = false; $("#chatInput").focus(); }
}

/* ---------------------------------------------------------------- global wiring */
document.addEventListener("DOMContentLoaded", () => {
  $("#assistantToggle").addEventListener("click", () => toggleAssistant());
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
