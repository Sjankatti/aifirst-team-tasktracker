/* AI FIRST Team front end: team completion analysis page. Classic script; see index.html for load order. */
"use strict";

async function pageAnalysis() {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const end = qs.get("end") || todayISO();
  const start = qs.get("start") || new Date(Date.now() - 29 * 86400000).toLocaleDateString("en-CA");
  const userId = qs.get("user_id") || "";
  const people = isMgr() ? await getPeople() : null;
  const p = new URLSearchParams({ start, end }); if (userId) p.set("user_id", userId);
  const r = await api("GET", `/api/analysis?${p}`);
  const k = r.kpis;
  const pct = (v) => (v == null ? "—" : `${v}%`);
  const tile = (n, label, cls = "", href = "") => href
    ? `<a class="tile ${cls}" href="${href}"><div class="n">${n}</div><div class="l">${esc(label)}</div></a>`
    : `<div class="tile ${cls}"><div class="n">${n}</div><div class="l">${esc(label)}</div></div>`;
  const openTotal = Math.max(1, k.open);
  const ev = r.evidence;
  const groupTable = (rows, title, firstCol) => `<div class="table-wrap"><table><caption class="sr-only">${esc(title)}</caption><thead><tr>
      <th scope="col">${esc(firstCol)}</th><th scope="col" class="num">Open</th><th scope="col">Average progress</th><th scope="col" class="num">At risk</th>
      <th scope="col" class="num">Completed</th><th scope="col" class="num">On time</th><th scope="col" class="num">Evidence missing</th></tr></thead><tbody>
    ${rows.map((g) => `<tr><th scope="row">${firstCol === "Person" && g.key ? `<a href="#/analysis/people/${g.key}" title="Detailed analysis">${esc(g.label)}</a>` : esc(g.label)}${g.job_title ? `<div class="small muted">${esc(g.job_title)}</div>` : ""}</th>
      <td class="num">${firstCol === "Person" && g.key ? `<a href="#/tasks?assignee_id=${g.key}">${g.open}</a>` : g.open}</td>
      <td>${g.avg_progress_pct == null ? "—" : `<div class="progress-row">${progressBar(g.avg_progress_pct, { label: `Average progress, ${g.label}` })}<span class="progress-num">${g.avg_progress_pct}%</span></div>`}</td>
      <td class="num">${g.at_risk ? `<strong class="danger-text">${g.at_risk}</strong>` : "0"}</td><td class="num">${g.completed}</td>
      <td class="num">${pct(g.on_time_pct)}</td><td class="num">${g.evidence_missing || "0"}</td></tr>`).join("")}</tbody></table></div>`;

  main().innerHTML = `<div class="page-head"><div><h1>Analysis</h1><p class="muted">${isMgr() ? "How your team's work is progressing" : "How your work is progressing"}: completion, risks and certificate evidence.</p></div>
    <div class="actions">${isMgr() ? (userId ? `<a class="btn btn-primary" href="#/analysis/people/${esc(userId)}">Detailed analysis of this person →</a>` : "") : `<a class="btn btn-primary" href="#/analysis/people/${S.user.id}">My detailed analysis →</a>`}</div></div>
    <form class="filters card" id="anForm" aria-label="Analysis filters">
      <div class="field"><label for="an-start">From</label><input id="an-start" name="start" type="date" value="${esc(start)}" required></div>
      <div class="field"><label for="an-end">To</label><input id="an-end" name="end" type="date" value="${esc(end)}" required></div>
      ${isMgr() ? `<div class="field"><label for="an-user">Person</label><select id="an-user" name="user_id"><option value="">Whole team</option>${people.people.map((u) => `<option value="${u.id}" ${userId == u.id ? "selected" : ""}>${esc(u.full_name)}</option>`).join("")}</select></div>` : ""}
      <button class="btn btn-primary" type="submit">Update</button></form>
    <div class="summary-tiles">
      ${tile(k.open, "Open tasks", "", "#/tasks")}
      ${tile(pct(k.avg_open_progress_pct), "Average progress of open tasks")}
      ${tile(k.completed_in_range, "Completed (approved) in range")}
      ${tile(pct(k.completion_rate_pct), `Completion rate (${k.due_in_range_completed} of ${k.due_in_range} due)`, k.completion_rate_pct != null && k.completion_rate_pct < 60 ? "t-warn" : "")}
      ${tile(pct(k.on_time_pct), "Completed on time")}
      ${tile(k.avg_cycle_days == null ? "—" : `${k.avg_cycle_days} d`, "Average time to complete")}
      ${tile(k.avg_review_days == null ? "—" : `${k.avg_review_days} d`, "Average review time")}
    </div>
    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-health"><h2 id="h-health">Health of open tasks</h2>
        ${["On track", "At risk", "Behind", "Awaiting review"].map((h) => `<div class="bucket-row"><span>${healthChip(h)}</span>${progressBar(Math.round((r.health[h] || 0) * 100 / openTotal), { label: h })}<strong class="num">${r.health[h] || 0}</strong></div>`).join("")}
        <h3>Progress of open tasks</h3>
        ${Object.entries(r.progress_buckets).map(([b, n]) => `<div class="bucket-row"><span class="small">${esc(b)}</span>${progressBar(Math.round(n * 100 / openTotal), { label: b })}<strong class="num">${n}</strong></div>`).join("")}
      </section>
      <section class="card" aria-labelledby="h-cert"><h2 id="h-cert">Certificates &amp; evidence</h2>
        ${ev.required ? `<p>${ev.required} task(s) need evidence: <strong>${ev.provided}</strong> provided, <strong>${ev.approved}</strong> approved.</p>
          <div class="progress-row">${progressBar(Math.round(ev.provided * 100 / ev.required), { ok: ev.provided === ev.required, label: "Evidence provided" })}<span class="progress-num">${Math.round(ev.provided * 100 / ev.required)}%</span></div>
          <p class="small muted">Approved: ${Math.round(ev.approved * 100 / ev.required)}%</p>
          ${ev.missing_task_ids.length ? `<details><summary class="small">${ev.missing_task_ids.length} still missing evidence</summary><p class="small">${ev.missing_task_ids.map((id) => `<a href="#/tasks/${id}">#${id}</a>`).join(" · ")}</p></details>` : `<p class="small">All evidence is in. 🎉</p>`}`
          : `<p class="muted small">No tasks require evidence in this view. Managers can switch it on per task in the task's Completion panel.</p>`}
      </section>
    </div><br>
    <section class="card" aria-labelledby="h-risk"><h2 id="h-risk">Needs attention <span class="count">${r.at_risk.length}</span></h2>
      ${r.at_risk.length ? `<div class="table-wrap"><table><caption class="sr-only">Tasks at risk or behind</caption><thead><tr><th scope="col">Task</th><th scope="col">Health</th>
        <th scope="col" class="num">Risk</th><th scope="col">Progress</th><th scope="col">Main reason</th><th scope="col">Due</th></tr></thead><tbody>
        ${r.at_risk.map((a) => `<tr><td><a href="#/tasks/${a.task_id}">${esc(a.title)}</a> <span class="muted small mono">#${a.task_id}</span><div class="small muted">${esc(a.assignee_name)}</div></td>
          <td>${healthChip(a.health)}</td><td class="num"><strong>${a.risk_score}</strong></td>
          <td><div class="progress-row">${progressBar(a.progress_pct, { expected: a.expected_progress_pct, label: `Progress of task ${a.task_id}` })}<span class="progress-num">${a.progress_pct}%</span></div></td>
          <td class="small">${a.risk_factors[0] ? `${esc(a.risk_factors[0].factor)}: ${esc(a.risk_factors[0].detail)}` : "—"}</td><td>${fmtDate(a.due_date)}</td></tr>`).join("")}</tbody></table></div>`
        : emptyHtml("✅", "Nothing is at risk right now.")}</section><br>
    ${isMgr() && !userId ? `<section class="card" aria-labelledby="h-person"><h2 id="h-person">By person</h2><p class="small muted">Listed alphabetically. Select a name for that person's detailed analysis. A starting point for conversations, not a ranking.</p>${groupTable(r.by_person, "By person", "Person")}</section><br>` : ""}
    <section class="card" aria-labelledby="h-cat"><h2 id="h-cat">By category</h2>${groupTable(r.by_category, "By category", "Category")}</section><br>
    <div class="callout">${r.notes.map(esc).join("<br>")}</div>`;
  applyBars(main());
  $("#anForm").addEventListener("submit", (ev2) => {
    ev2.preventDefault(); const f = ev2.target;
    if (!validateForm(f, (fm) => (fm.start.value > fm.end.value ? { end: "End date must be after the start date." } : {}))) return;
    const np = new URLSearchParams(); new FormData(f).forEach((v, key) => v && np.set(key, v)); location.hash = `#/analysis?${np}`;
  });
}
