/* AI FIRST Team front end: detailed analysis of one person's tasks (#/analysis/people/{id}).
   Classic script (CSP-friendly: charts are SVG with attributes only, no inline styles). */
"use strict";

function weeklyChartSvg(weeks, series, { label, unit = "" } = {}) {
  // Grouped bar chart. series: [{key, name, cls}]
  const W = 640, H = 190, padL = 34, padB = 28, padT = 10, padR = 8;
  const max = Math.max(1, ...weeks.flatMap((w) => series.map((s) => w[s.key] || 0)));
  const nice = max <= 4 ? Math.ceil(max) : Math.ceil(max / 5) * 5;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const gw = plotW / Math.max(1, weeks.length);
  const bw = Math.max(2, Math.min(18, (gw - 6) / series.length));
  const y = (v) => padT + plotH - (v / nice) * plotH;
  const ticks = [0, nice / 2, nice].map((v) => Math.round(v * 10) / 10);
  const every = Math.ceil(weeks.length / 8);
  const fmtW = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
  let bars = "";
  weeks.forEach((w, i) => {
    const gx = padL + i * gw + (gw - bw * series.length) / 2;
    series.forEach((s, j) => {
      const v = w[s.key] || 0;
      if (v > 0) bars += `<rect class="${s.cls}" x="${(gx + j * bw).toFixed(1)}" y="${y(v).toFixed(1)}" width="${(bw - 1).toFixed(1)}" height="${(padT + plotH - y(v)).toFixed(1)}" rx="1.5"><title>Week of ${fmtW(w.week_start)}: ${v}${unit} ${esc(s.name.toLowerCase())}</title></rect>`;
    });
    if (i % every === 0) bars += `<text class="ax" x="${(padL + i * gw + gw / 2).toFixed(1)}" y="${H - 9}" text-anchor="middle">${esc(fmtW(w.week_start))}</text>`;
  });
  const grid = ticks.map((t) => `<line class="grid" x1="${padL}" x2="${W - padR}" y1="${y(t).toFixed(1)}" y2="${y(t).toFixed(1)}"/><text class="ax" x="${padL - 6}" y="${(y(t) + 4).toFixed(1)}" text-anchor="end">${t}</text>`).join("");
  const legend = series.map((s) => `<span class="lg"><span class="sw ${s.cls}" aria-hidden="true"></span>${esc(s.name)}</span>`).join("");
  const tableRows = weeks.map((w) => `<tr><th scope="row">${esc(fmtW(w.week_start))}</th>${series.map((s) => `<td class="num">${w[s.key] || 0}</td>`).join("")}</tr>`).join("");
  return `<figure class="wk-chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">${grid}${bars}</svg>
    <figcaption class="legend">${legend}</figcaption>
    <details class="small"><summary>Show as table</summary><div class="table-wrap"><table class="compact"><thead><tr><th scope="col">Week of</th>${series.map((s) => `<th scope="col" class="num">${esc(s.name)}</th>`).join("")}</tr></thead><tbody>${tableRows}</tbody></table></div></details></figure>`;
}

function barList(items, { total = null, cls = "" } = {}) {
  const t = total ?? Math.max(1, ...items.map((i) => i.value));
  return items.map((i) => `<div class="bucket-row"><span class="small">${esc(i.label)}</span>${progressBar(Math.round((i.value * 100) / Math.max(1, t)), { ok: cls === "ok", label: i.label })}<strong class="num">${esc(String(i.display ?? i.value))}</strong></div>`).join("");
}

async function pagePersonAnalysis(personId) {
  const qs = new URLSearchParams(location.hash.split("?")[1] || "");
  const end = qs.get("end") || todayISO();
  const start = qs.get("start") || new Date(Date.now() - 89 * 86400000).toLocaleDateString("en-CA");
  const p = new URLSearchParams({ start, end });
  const a = await api("GET", `/api/analysis/people/${personId}?${p}`);
  const { workload: w, delivery: d, estimates: e, reviews: rv, blockers: b, time: tm, evidence: ev } = a;
  const pct = (v) => (v == null ? "—" : `${v}%`);
  const num = (v, u = "") => (v == null ? "—" : `${v}${u}`);
  const tile = (n, l, cls = "", sub = "") => `<div class="tile ${cls}"><div class="n">${n}</div><div class="l">${esc(l)}</div>${sub ? `<div class="small muted">${sub}</div>` : ""}</div>`;
  const load = w.next_14_days.load_pct;
  const people = isMgr() ? await getPeople() : null;
  const presets = [[30, "30 days"], [90, "90 days"], [180, "6 months"], [365, "1 year"]];

  main().innerHTML = `<div class="page-head"><div><p class="small"><a href="#/analysis">← Analysis</a></p>
      <h1>${esc(a.person.full_name)}${a.person.is_me ? " <span class=\"muted small\">(you)</span>" : ""}</h1>
      <p class="muted">${esc(a.person.job_title || "Team member")}${a.person.manager ? ` · reports to ${esc(a.person.manager)}` : ""}${a.person.is_active ? "" : " · deactivated"} · detailed task analysis</p></div>
      <div class="actions"><a class="btn" id="paCsv" href="/api/analysis/people/${a.person.id}/export.csv?${p}" download>⬇ Download CSV</a>
      <button class="btn btn-ai" id="paAi" type="button">✦ AI summary</button></div></div>
    <form class="filters card" id="paForm" aria-label="Analysis period">
      ${people ? `<div class="field"><label for="pa-person">Person</label><select id="pa-person" name="person">${people.people.map((u) => `<option value="${u.id}" ${u.id == a.person.id ? "selected" : ""}>${esc(u.full_name)}${u.is_me ? " (me)" : ""}</option>`).join("")}</select></div>` : ""}
      <div class="field"><label for="pa-start">From</label><input id="pa-start" name="start" type="date" value="${esc(start)}" required></div>
      <div class="field"><label for="pa-end">To</label><input id="pa-end" name="end" type="date" value="${esc(end)}" required></div>
      <button class="btn btn-primary" type="submit">Update</button>
      <div class="preset-row" role="group" aria-label="Quick periods">${presets.map(([n, l]) => `<button class="btn btn-sm" type="button" data-days="${n}">${l}</button>`).join("")}</div></form>
    <section class="card ai-card" id="paAiCard" hidden aria-live="polite"></section>

    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-good"><h2 id="h-good">What is going well</h2>
        ${a.strengths.length ? `<ul class="insights ok">${a.strengths.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : `<p class="muted small">Nothing to highlight yet for this period.</p>`}</section>
      <section class="card" aria-labelledby="h-focus"><h2 id="h-focus">Where to focus</h2>
        ${a.suggestions.length ? `<ul class="insights warn">${a.suggestions.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : `<p class="small">No concerns detected. 🎉</p>`}</section>
    </div><br>

    <h2 class="section-h">Workload now</h2>
    <div class="summary-tiles">
      ${tile(w.open, "Open tasks")}
      ${tile(w.overdue, "Overdue", w.overdue ? "t-danger" : "")}
      ${tile(w.due_this_week, "Due this week")}
      ${tile(w.blocked_now, "Blocked", w.blocked_now ? "t-warn" : "")}
      ${tile(w.awaiting_review, "Awaiting review", "t-violet")}
      ${tile(`${w.remaining_hours} h`, "Estimated work remaining", "", w.unestimated_open ? `${w.unestimated_open} task(s) without estimate` : "")}
      ${tile(pct(load), "Load, next 14 days", load != null && load > 100 ? "t-danger" : load != null && load > 80 ? "t-warn" : "", `${w.next_14_days.hours_due} h due / ~${w.next_14_days.capacity_hours} h available`)}
    </div>
    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-wh"><h2 id="h-wh">Health of open tasks</h2>
        ${["On track", "At risk", "Behind", "Awaiting review"].map((h) => `<div class="bucket-row"><span>${healthChip(h)}</span>${progressBar(Math.round(((w.health[h] || 0) * 100) / Math.max(1, w.open)), { label: h })}<strong class="num">${w.health[h] || 0}</strong></div>`).join("")}
        <p class="small muted">Average progress of open tasks: ${pct(w.avg_open_progress_pct)}</p></section>
      <section class="card" aria-labelledby="h-wp"><h2 id="h-wp">Open tasks by priority and status</h2>
        ${barList(["urgent", "high", "medium", "low"].map((k) => ({ label: k[0].toUpperCase() + k.slice(1), value: w.by_priority[k] || 0 })), { total: Math.max(1, w.open) })}
        <h3>By status</h3>${Object.keys(w.by_status).length ? barList(Object.entries(w.by_status).map(([k, v]) => ({ label: k, value: v })), { total: Math.max(1, w.open) }) : `<p class="small muted">No open tasks.</p>`}</section>
    </div><br>

    <h2 class="section-h">Delivery ${esc(fmtDate(a.range.start))} – ${esc(fmtDate(a.range.end))}</h2>
    <div class="summary-tiles">
      ${tile(d.completed, "Completed (approved)")}
      ${tile(pct(d.completion_rate_pct), "Completion rate", d.completion_rate_pct != null && d.completion_rate_pct < 60 ? "t-warn" : "", `${d.due_in_range_completed} of ${d.due_in_range} due in period`)}
      ${tile(pct(d.on_time_pct), "On time", d.on_time_pct != null && d.on_time_pct < 50 ? "t-warn" : "", d.late ? `${d.late} late, avg ${d.avg_days_late} d` : "")}
      ${tile(num(d.avg_cycle_days, " d"), "Average time to complete", "", d.median_cycle_days != null ? `median ${d.median_cycle_days} d` : "")}
      ${tile(pct(rv.first_pass_pct), "Approved first time", "", rv.changes_requested ? `${rv.changes_requested} change request(s)` : "")}
      ${tile(pct(e.accuracy_pct), "Estimates within ±20%", "", e.avg_ratio != null ? `actual ÷ estimate ${e.avg_ratio}×` : "")}
      ${tile(`${tm.hours_logged} h`, "Time logged", "", tm.days_with_time ? `${tm.days_with_time} day(s), ${tm.avg_hours_per_logged_day} h/day` : "")}
    </div>
    <section class="card" aria-labelledby="h-trend"><h2 id="h-trend">Weekly trend</h2>
      ${weeklyChartSvg(a.weekly, [{ key: "assigned", name: "New tasks", cls: "s-a" }, { key: "completed", name: "Completed", cls: "s-b" }, { key: "late", name: "Completed late", cls: "s-c" }], { label: "Tasks per week: new, completed and completed late" })}
      ${tm.hours_logged ? `<h3>Hours logged per week</h3>${weeklyChartSvg(a.weekly, [{ key: "hours_logged", name: "Hours logged", cls: "s-d" }], { label: "Hours logged per week", unit: " h" })}` : ""}
    </section><br>

    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-est"><h2 id="h-est">Estimates vs actual</h2>
        ${e.tasks_compared ? `<p>${e.tasks_compared} completed task(s) compared: <strong>${e.estimated_hours} h</strong> estimated, <strong>${e.actual_hours} h</strong> actual.</p>
          ${barList([{ label: "Within ±20%", value: e.within_20pct }, { label: "Took longer (>20%)", value: e.over }, { label: "Took less (<-20%)", value: e.under }], { total: e.tasks_compared })}
          <p class="small muted">Average ratio ${e.avg_ratio}× · median ${e.median_ratio}× (1.0 = exactly as estimated)</p>`
          : `<p class="small muted">No completed tasks with both an estimate and actual hours in this period.</p>`}
        ${e.completed_without_estimate ? `<p class="small">${e.completed_without_estimate} completed task(s) had no estimate.</p>` : ""}</section>
      <section class="card" aria-labelledby="h-rev"><h2 id="h-rev">Reviews</h2>
        <p>${rv.decisions} review decision(s) in the period · average ${num(rv.avg_review_rounds)} round(s) per task · waited ${num(rv.avg_wait_for_review_days, " d")} for review on average.</p>
        ${rv.recent_feedback.length ? `<h3>Recent change requests</h3><ul class="feedback">${rv.recent_feedback.map((f) => `<li><a href="#/tasks/${f.task_id}">${esc(f.title)}</a> <span class="small muted">${fmtDate(f.date)}</span><div class="small">“${esc(f.comment)}”</div></li>`).join("")}</ul>` : `<p class="small muted">No change requests in this period.</p>`}</section>
    </div><br>

    <div class="grid grid-2">
      <section class="card" aria-labelledby="h-blk"><h2 id="h-blk">Blockers</h2>
        <p>Blocked ${b.times_blocked} time(s), ${b.total_blocked_days} day(s) in total.</p>
        ${b.blocked_now.length ? `<ul>${b.blocked_now.map((x) => `<li><a href="#/tasks/${x.task_id}">${esc(x.title)}</a> — blocked ${x.days} d${x.reason ? `: <span class="small">${esc(x.reason)}</span>` : ""}</li>`).join("")}</ul>` : `<p class="small muted">Nothing is blocked right now.</p>`}
        <h3>Certificates &amp; evidence</h3>
        ${ev.required ? `<p>${ev.provided} of ${ev.required} provided · ${ev.approved} approved.</p>${ev.missing.length ? `<p class="small">Missing: ${ev.missing.map((m) => `<a href="#/tasks/${m.task_id}">${esc(m.title)}</a>`).join(" · ")}</p>` : ""}` : `<p class="small muted">No tasks need evidence.</p>`}</section>
      <section class="card" aria-labelledby="h-tc"><h2 id="h-tc">Where the time went</h2>
        ${tm.by_category.length ? barList(tm.by_category.map((c) => ({ label: c.category, value: c.hours, display: `${c.hours} h` })), { total: tm.hours_logged }) : `<p class="small muted">No time logged in this period. Hours logged on tasks appear here by category.</p>`}
        <p class="small muted">${a.activity.comments_in_range} comment(s) written in the period.</p></section>
    </div><br>

    <section class="card" aria-labelledby="h-cats"><h2 id="h-cats">By category</h2>
      ${a.categories.length ? `<div class="table-wrap"><table><caption class="sr-only">By category</caption><thead><tr><th scope="col">Category</th><th scope="col" class="num">Open</th><th scope="col" class="num">Completed</th><th scope="col" class="num">On time</th><th scope="col" class="num">Avg days to complete</th><th scope="col" class="num">Hours logged</th></tr></thead>
        <tbody>${a.categories.map((c) => `<tr><th scope="row">${esc(c.category)}</th><td class="num">${c.open}</td><td class="num">${c.completed}</td><td class="num">${pct(c.on_time_pct)}</td><td class="num">${num(c.avg_cycle_days)}</td><td class="num">${c.hours_logged}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small muted">No tasks.</p>`}</section><br>

    <section class="card" aria-labelledby="h-open"><h2 id="h-open">Open tasks <span class="count">${a.open_tasks.length}</span></h2>
      ${a.open_tasks.length ? `<div class="table-wrap"><table><caption class="sr-only">Open tasks, highest risk first</caption><thead><tr><th scope="col">Task</th><th scope="col">Health</th><th scope="col" class="num">Risk</th><th scope="col">Progress</th><th scope="col">Due</th><th scope="col">Forecast</th><th scope="col" class="num">Est. / logged h</th><th scope="col" class="num">Idle</th></tr></thead><tbody>
        ${a.open_tasks.map((t) => `<tr><td><a href="#/tasks/${t.task_id}">${esc(t.title)}</a> <span class="muted small mono">#${t.task_id}</span><div class="small muted">${statusBadge(t.status)} ${prioBadge(t.priority)} · ${esc(t.category)}</div>${t.main_risk ? `<div class="small">${esc(t.main_risk)}</div>` : ""}</td>
          <td>${healthChip(t.health)}</td><td class="num"><strong>${t.risk_score}</strong></td>
          <td><div class="progress-row">${progressBar(t.progress_pct, { expected: t.expected_progress_pct, label: `Progress of task ${t.task_id}` })}<span class="progress-num">${t.progress_pct}%</span></div></td>
          <td>${fmtDate(t.due_date)}${t.days_left != null && t.days_left < 0 ? `<div class="small danger-text">${-t.days_left} d late</div>` : ""}</td>
          <td>${t.forecast_date ? fmtDate(t.forecast_date) : "—"}</td><td class="num">${num(t.estimated_hours)} / ${t.hours_logged}</td>
          <td class="num">${t.idle_days == null ? "—" : `${t.idle_days} d`}</td></tr>`).join("")}</tbody></table></div>` : emptyHtml("✅", "No open tasks.")}</section><br>

    <section class="card" aria-labelledby="h-done"><h2 id="h-done">Completed in the period <span class="count">${a.completed_tasks.length}</span></h2>
      ${a.completed_tasks.length ? `<div class="table-wrap"><table><caption class="sr-only">Completed tasks</caption><thead><tr><th scope="col">Task</th><th scope="col">Completed</th><th scope="col">Due</th><th scope="col">Timing</th><th scope="col" class="num">Days to complete</th><th scope="col" class="num">Reviews</th><th scope="col" class="num">Est. / actual h</th></tr></thead><tbody>
        ${a.completed_tasks.map((t) => `<tr><td><a href="#/tasks/${t.task_id}">${esc(t.title)}</a> <span class="muted small mono">#${t.task_id}</span><div class="small muted">${prioBadge(t.priority)} · ${esc(t.category)}</div></td>
          <td>${fmtDate(t.completed_on)}</td><td>${fmtDate(t.due_date)}</td>
          <td>${t.days_late == null ? "—" : t.days_late > 0 ? `<span class="flag flag-overdue">${t.days_late} d late</span>` : t.days_late < 0 ? `<span class="flag flag-ok">${-t.days_late} d early</span>` : `<span class="flag flag-ok">On the day</span>`}</td>
          <td class="num">${num(t.cycle_days)}</td><td class="num">${t.review_rounds}${t.changes_requested ? ` <span class="small muted">(${t.changes_requested} changes)</span>` : ""}</td>
          <td class="num">${num(t.estimated_hours)} / ${num(t.actual_hours)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="small muted">Nothing completed in this period.</p>`}</section><br>
    <div class="callout">${a.notes.map(esc).join("<br>")}</div>`;
  applyBars(main());

  const go = (pid, s, e2) => { location.hash = `#/analysis/people/${pid}?${new URLSearchParams({ start: s, end: e2 })}`; };
  $("#paForm").addEventListener("submit", (ev2) => {
    ev2.preventDefault(); const f = ev2.target;
    if (!validateForm(f, (fm) => (fm.start.value > fm.end.value ? { end: "End date must be after the start date." } : {}))) return;
    go(f.person ? f.person.value : a.person.id, f.start.value, f.end.value);
  });
  $("#pa-person")?.addEventListener("change", (ev2) => go(ev2.target.value, $("#pa-start").value, $("#pa-end").value));
  $$("[data-days]").forEach((btn) => btn.addEventListener("click", () => {
    const n = Number(btn.dataset.days);
    go($("#pa-person") ? $("#pa-person").value : a.person.id, new Date(Date.now() - (n - 1) * 86400000).toLocaleDateString("en-CA"), todayISO());
  }));
  $("#paAi").addEventListener("click", async (ev2) => {
    const card = $("#paAiCard"); card.hidden = false; card.innerHTML = loadingHtml("Writing a summary…");
    try {
      const r = await withBusy(ev2.currentTarget, () => api("POST", `/api/analysis/people/${a.person.id}/ai?${p}`, { mode: "auto" }));
      card.innerHTML = `<h2>AI summary <span class="small muted">· ${esc(r.provider === "builtin" ? "built-in (no AI model configured)" : r.provider)}</span></h2>
        <div class="narrative">${esc(r.narrative).replace(/\n/g, "<br>")}</div>
        <p class="small muted">Generated from the figures on this page. Use it to prepare a conversation, not as a rating.</p>`;
      card.focus?.();
    } catch (e2) { card.innerHTML = errorHtml(e2, false); }
  });
}
