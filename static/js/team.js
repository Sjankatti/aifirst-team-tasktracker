/* AI FIRST Team (TaskTracker) front end: team management. Classic scripts loaded in order (see index.html). */
"use strict";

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
        <a class="btn btn-sm" href="#/analysis/people/${u.id}">Analysis</a>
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
        ${u.profile && u.profile.phone ? `<dt>Phone</dt><dd>${esc(u.profile.phone)}</dd>` : ""}
        ${u.profile && u.profile.department ? `<dt>Department</dt><dd>${esc(u.profile.department)}</dd>` : ""}
        ${u.profile && u.profile.location ? `<dt>Office</dt><dd>${esc(u.profile.location)}</dd>` : ""}
        ${u.profile && u.profile.staff_id ? `<dt>Staff ID</dt><dd>${esc(u.profile.staff_id)}</dd>` : ""}
        ${u.profile && u.profile.expertise ? `<dt>Expertise</dt><dd>${esc(u.profile.expertise)}</dd>` : ""}
        <dt>Tasks</dt><dd>${u.open_tasks} open · ${u.overdue_tasks} overdue · ${u.blocked_tasks} blocked · ${u.awaiting_approval} awaiting your approval · ${u.approved_last_30_days} approved in the last 30 days</dd></dl>
      ${u.profile && u.profile.bio ? `<p class="small">${esc(u.profile.bio)}</p>` : ""}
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
