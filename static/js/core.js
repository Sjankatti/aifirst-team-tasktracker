/* AI FIRST Team (TaskTracker) front end: core helpers, shell and router.
   Dependency-free, CSP-friendly (no inline scripts or styles). Classic scripts loaded in order (see index.html). */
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
const initials = (n) => n.replace(/^\s*((Dr|Mr|Ms|Mrs|Prof)\.?\s+)+/i, "").split(/\s+/).filter(Boolean).map((x) => x[0]).slice(0, 2).join("").toUpperCase() || "?";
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

