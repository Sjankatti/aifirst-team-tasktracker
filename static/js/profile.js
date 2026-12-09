/* AI FIRST Team front end: My profile (name, contact details, sign-in email). Classic script; see index.html. */
"use strict";

async function pageProfile() {
  const d = await api("GET", "/api/profile");
  const u = d.user, p = d.profile;
  main().innerHTML = `<div class="page-head"><div><h1>My profile</h1>
      <p class="muted">Keep your name and details up to date. Your name is shown on tasks, approvals, reports and the activity log.</p></div></div>
    <div class="grid grid-2">
      <form class="card" id="profileForm" novalidate><h2>Name and details</h2>
        <div class="field"><label for="pfName">Full name *</label><span class="hint" id="pfNameHint">Include your title if you use one, for example "Dr." or "Mr."</span>
          <input id="pfName" name="full_name" required minlength="2" maxlength="120" value="${esc(u.full_name)}" autocomplete="name" aria-describedby="pfNameHint" data-hint="pfNameHint"></div>
        <div class="form-grid">
          <div class="field"><label for="pfPhone">Phone</label><input id="pfPhone" name="phone" type="tel" maxlength="30" value="${esc(p.phone)}" autocomplete="tel" pattern="[+0-9 ()\\-./]{6,30}" placeholder="+91 …"></div>
          <div class="field"><label for="pfStaff">Staff / student ID</label><input id="pfStaff" name="staff_id" maxlength="40" value="${esc(p.staff_id)}"></div>
          <div class="field"><label for="pfDept">Department</label><input id="pfDept" name="department" maxlength="120" value="${esc(p.department)}" placeholder="e.g. Computer Science and Technology"></div>
          <div class="field"><label for="pfLoc">Office / location</label><input id="pfLoc" name="location" maxlength="120" value="${esc(p.location)}" placeholder="e.g. Block A, Room 204"></div>
        </div>
        <div class="field"><label for="pfExp">Areas of expertise</label><input id="pfExp" name="expertise" maxlength="300" value="${esc(p.expertise)}" placeholder="e.g. Computer vision, NLP, MLOps"></div>
        <div class="field"><label for="pfBio">About me</label><textarea id="pfBio" name="bio" maxlength="1000" rows="4">${esc(p.bio)}</textarea></div>
        <button class="btn btn-primary" type="submit" id="pfSave">Save profile</button>
        ${d.updated_at ? `<p class="small muted">Last updated ${fmtDateTime(d.updated_at)}</p>` : ""}
      </form>
      <div class="grid">
        <section class="card" aria-labelledby="h-acct"><h2 id="h-acct">Account</h2><dl class="kv">
          <dt>Role</dt><dd>${esc(u.job_title || u.role)}</dd>
          ${d.manager_name ? `<dt>Reports to</dt><dd>${esc(d.manager_name)}</dd>` : ""}
          <dt>Sign-in email</dt><dd>${esc(u.email)}</dd></dl>
          <p class="small muted">Your role is set by your manager. Ask them if it needs to change.</p>
          <a class="btn btn-sm" href="#/password">Change password</a></section>
        <form class="card" id="emailForm" novalidate><h2>Change sign-in email</h2>
          <p class="small muted">You will sign in with the new address from now on.</p>
          <div class="field"><label for="pfEmail">New email *</label><input id="pfEmail" name="new_email" type="email" required maxlength="254" autocomplete="email"></div>
          <div class="field"><label for="pfPw">Current password *</label><input id="pfPw" name="current_password" type="password" required autocomplete="current-password"></div>
          <button class="btn" type="submit" id="pfEmailSave">Change email</button></form>
      </div>
    </div>`;
  const applyUser = (user) => { S.user = { ...S.user, ...user }; S.people = null; setupShell(); };
  $("#profileForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f)) return;
    const body = Object.fromEntries(["full_name", "phone", "staff_id", "department", "location", "expertise", "bio"].map((k) => [k, f[k].value.trim()]));
    try { const r = await withBusy($("#pfSave"), () => api("PUT", "/api/profile", body)); applyUser(r.user); toast("Profile saved"); pageProfile(); }
    catch (e) { formError(f, e.message); }
  });
  $("#emailForm").addEventListener("submit", async (ev) => {
    ev.preventDefault(); const f = ev.target;
    if (!validateForm(f)) return;
    try {
      const r = await withBusy($("#pfEmailSave"), () => api("POST", "/api/profile/email", { new_email: f.new_email.value.trim(), current_password: f.current_password.value }));
      applyUser(r.user); toast(`Sign-in email changed to ${r.user.email}`); pageProfile();
    } catch (e) { formError(f, e.message); f.current_password.value = ""; }
  });
}
