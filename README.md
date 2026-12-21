# TaskTracker

A secure, responsive web app for employees and managers to plan, assign, track, review and analyse daily work. It includes an agentic AI assistant that **proposes** actions but never makes task decisions or approvals on anyone's behalf.

**Stack:** Python 3.11+ · FastAPI · SQLAlchemy 2 · SQLite (prototype) or PostgreSQL (deployment) · dependency-free HTML/CSS/JS front end (no build step) · pluggable LLM backend (OpenAI-compatible, Anthropic, Ollama, or a built-in fallback).

---

## Quick start (about 2 minutes)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # optional: works with defaults
uvicorn app.main:app --reload
```

Open <http://localhost:8000>. On first start the app creates the database and loads the **AI FIRST Team**
(Dayananda Sagar University): Dr. Prakash S as manager, with 5 team leads, 12 team members and 9 interns reporting to him.
There is no demo data. Everyone, the manager included, starts with the task **Certificate completion** (due in 30 days;
evidence such as the certificate file or a verification link is required before it can be submitted).

* Each person signs in with their `@aifirst.dsu` email and the temporary password from the private sign-in sheet
  (only password hashes are stored in `app/team_roster.json`) and must choose a new password at first sign-in.
* Anyone can change their password from the account menu → **Change password**, and update their own details under
  **My profile**: name (with title), phone, staff ID, department, office, areas of expertise, a short bio, and their
  sign-in email (confirmed with their password). Role and job title stay with the manager (Team page → Edit).
* The manager adds people on the **Team** page (**+ Add employee**, with a temporary password to share privately) and can
  **Edit**, **Reset password**, **Deactivate** or **Delete** them. Deleting reassigns their unfinished tasks to the manager
  and keeps completed work in the history.

Wipe all data and reload the team with `python -m app.team_seed --reset`. API docs are at `/api/docs` (turned off when `APP_ENV=production`).

Run the tests with `pytest` (see **Testing** below: 455 tests across unit, integration, fuzz and browser suites). The tests use their own fictional data in `tests/demo_seed.py`. To run them on
PostgreSQL, set `TEST_DATABASE_URL=postgresql+psycopg://user:pass@host/db`.

### PostgreSQL deployment

```bash
cp .env.example .env     # set SECRET_KEY, APP_ENV=production, COOKIE_SECURE=true (behind HTTPS)
docker compose up --build
```

Or point `DATABASE_URL` at any PostgreSQL instance: `postgresql+psycopg://user:pass@host:5432/tasktracker`. Tables are created on startup. The DDL is in `docs/schema_postgresql.sql` and `docs/schema_sqlite.sql`; regenerate it with `python scripts/export_schema.py`. For long-lived production use, add Alembic migrations before you change the schema.

---

## Integrations that need external credentials

| Integration | Variables | Without it |
|---|---|---|
| **LLM provider**: OpenAI or any OpenAI-compatible endpoint (Azure proxy, OpenRouter, Groq, vLLM…), or Anthropic | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `LLM_BASE_URL` | The built-in rule-based assistant answers. It uses the same tools and has the same safety rules. |
| **Ollama** (local; needs no key, only a running server) | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1`, `LLM_BASE_URL` | – |
| **Email reminders** (SMTP) | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | In-app notifications only. The email option is greyed out in Settings. |
| **Chat webhook** (Slack, Teams or Google Chat incoming webhook) | `NOTIFY_WEBHOOK_URL` | Off. When set, it posts overdue alerts and approval requests. |

API keys are read only on the server and are never sent to the browser.

---

## Features

**Roles and access**
- Login uses scrypt password hashing, server-side sessions in HttpOnly SameSite=Strict cookies, and a CSRF token on every state-changing request. Accounts lock after repeated failed logins. Security headers include a strict CSP.
- A **manager** adds and deactivates employees, assigns and reassigns work, sets priority and due dates, approves or requests changes, and views team reports.
- An **employee** sees only tasks assigned to them or created by them. They update status, add work they identified themselves (doing it themselves, or proposing it unassigned to their manager), and submit work for approval.
- All authorization lives in `app/permissions.py`. HTTP routes **and every AI tool** call it. Inaccessible items return 404, so the app does not reveal that they exist.

**Tasks**: title, description, assignee, creator, priority, category, estimated and actual effort, start and due dates, optional reminder, and six statuses (Not Started, In Progress, Blocked, Submitted for Approval, Approved, Needs Changes). Tasks can have subtasks, and comments are typed as comment, progress or blocker. A state machine enforces valid transitions. Blocking a task requires a reason and notifies the manager. Approved work can be reopened only by a manager.

**History**: `task_events` is an append-only timeline of creation, status changes, assignments, edits, comments, submissions and decisions. Each entry records who acted, when, and whether the change came from a confirmed AI proposal.

**Daily view**: overdue, due today, due within 2 days, blocked, needs changes, in progress, not started and awaiting approval. Managers see their team by default and have a "Waiting for your review" queue.

**Reminders**
- Users can set their own reminders.
- Automatic due-soon reminders use each user's time window. Overdue reminders go to the assignee once per day, and the manager is told once per task.
- Reminders appear in the app, and by email or webhook when those are configured.
- Every notification has a unique `dedupe_key` and each user has an hourly cap, so duplicates and floods are impossible. The engine runs every minute, and managers can trigger it from the Reminders page.

**Approvals**: employees submit with a summary and their actual effort. Managers approve, or request changes with a required comment. The `approvals` table records the reviewer, the decision, the comment and the timestamps. A top-level manager's own work, with nobody above them, is recorded as "self-completed" rather than approved through the review action.

**Reports**
- Covers a chosen date range, filterable by person and category: completed (meaning approved within the range), in progress, overdue, blocked and awaiting approval.
- Also shows a weekly created-vs-completed trend, workload per person, on-time completion, recurring blocker themes (keyword and category analysis of blocker notes) and estimated vs actual effort.
- **Every number links to the tasks behind it** and shows its date range. People are listed alphabetically with explicit coaching-not-ranking notes, and every chart has a data-table alternative.
- Exports to CSV. Managers can save a *performance summary* snapshot (metrics plus task IDs plus notes) for 1:1s.

**Accessibility and UX**
- Semantic landmarks, a skip link, and focus moved to the page heading on navigation.
- Native `<dialog>` for modals, which traps focus and closes with Esc.
- Every control works from the keyboard.
- Validation messages are inline and linked to their fields with `aria-describedby`, and focus moves to the first invalid field.
- Statuses use an icon plus text, never colour alone. Toasts are announced through live regions.
- The layout is responsive down to 360 px, with dark mode and support for `prefers-reduced-motion`.
- Pages show loading, empty and error states with retry.

---

## Task completion, analysis, local/cloud models and knowledge base

* **Completion** — every task has progress (set by hand, or from its checklist), a checklist, and evidence
  (uploaded files up to 3.5 MB, stored in the database, or links). Managers can require evidence before a task can be
  submitted; the initial "Certificate completion" tasks require it. Files are always served as downloads.
* **Analysis** — per task: health (On track / At risk / Behind), a 0-100 risk score with its reasons, progress against
  time used, a straight-line finish forecast, effort, blockers, review rounds and suggested next steps. "Explain with AI"
  turns the figures into a short narrative. The **Analysis** page shows team completion rate, on-time rate, cycle and
  review time, progress distribution, certificate/evidence status, tasks needing attention, and breakdowns by person and category.
* **Local and cloud models** — managers open *AI settings* (account menu) to add a **local** model server (Ollama or any
  OpenAI-compatible server such as vLLM or LM Studio, e.g. on a lab machine or the DGX) and/or a **cloud** provider
  (Anthropic, OpenAI, or OpenAI-compatible). Keys are encrypted with `SECRET_KEY`. Each person picks
  Automatic / Local / Cloud / Built-in in the assistant panel; if the chosen model is down the other one is tried, then
  the built-in assistant. The hosted server must be able to reach a local model's address (use a public or tunnel URL
  on Vercel). The `LLM_*` environment variables still work as the default.
* **Knowledge base (RAG)** — the **Knowledge** page takes PDF, Word (.docx), text, Markdown and CSV files or pasted notes,
  shared with the team or private. Questions are answered from numbered passages with [n] citations, drawn from the
  documents and the tasks the person can open (access is checked before retrieval). BM25 keyword search always runs;
  with an embedding model (e.g. `nomic-embed-text` on Ollama or `text-embedding-3-small`) meaning-based search is
  merged in with reciprocal-rank fusion. The assistant has a `search_knowledge` tool. Without a model, the most
  relevant sentences are quoted with their sources.

## Time log, repeating tasks, @mentions, bulk actions and calendar export

* **Time log** — on a task's page, the assignee (or their manager) logs hours spent, with a date and a short note.
  The task's *actual effort* becomes the total, and the card shows time used against the estimate (with an
  "Over estimate" flag). Limits: no future dates, at most 90 days back, at most 24 hours per person per day across all
  tasks. Entries lock once the task is approved; people remove their own entries, managers anyone's.
* **Repeating tasks** — give a task a due date, then *Repeat → daily / weekly / monthly, every N, until (optional)*.
  When the task is approved, the next one is created automatically: same owner, checklist copied unticked, evidence
  rule kept, due date moved on (monthly dates clamp to the month end, e.g. 31 Jan → 28 Feb; a task approved late catches
  up to today). It happens once per task even if it is reopened and approved again, and the series stops at the end
  date or with *Stop repeating*. If the owner has left, the next occurrence is unassigned for the manager to assign.
* **@mentions** — type `@Full Name`, `@First` (when unique) or `@email-handle` in a comment to notify that person.
  Only people who can open the task (its assignee, creator and their managers) can be mentioned, so nothing leaks. The
  comment box lists who can be mentioned; click a name to insert it.
* **Bulk actions (managers)** — on the Tasks page, tick tasks (or *select all*) and assign, change priority, due date
  or status, or add the same comment. Each task is checked and saved separately; any that can't be changed are listed
  with the reason.
* **Duplicate** — copy any task you can see (with or without its checklist); the copy follows the normal rules for who
  it is assigned to.
* **Export to calendar** — *Tasks → Export to calendar* downloads an `.ics` file of your open tasks with due dates
  (all-day events) for Google Calendar, Outlook or Apple Calendar. `?scope=all` includes everything you can see.

API: `GET/POST /api/tasks/{id}/timelogs`, `DELETE /api/tasks/{id}/timelogs/{entry}`,
`GET/PUT/DELETE /api/tasks/{id}/recurrence`, `GET /api/tasks/{id}/mentionable`, `POST /api/tasks/{id}/duplicate`,
`POST /api/tasks/bulk`, `GET /api/tasks/export.ics`. New tables (`task_time_logs`, `task_recurrence`) are created
automatically on start-up; existing tables are unchanged.

## Detailed employee analysis

*Analysis → select a person* (or *Team → Analysis*, or *My detailed analysis* for employees) opens a full report on one
person's tasks for any period up to a year (presets: 30 days, 90 days, 6 months, 1 year):

* **What is going well / Where to focus** — rule-based observations written for a supportive one-to-one (overdue work,
  late delivery, overload, blockers, estimate drift, change requests, idle tasks, missing estimates, evidence, time logging).
* **Workload now** — open, overdue, due this week, blocked, awaiting review, estimated work remaining, and the load for
  the next 14 days against capacity (about 6 focused hours per working day); health, priority and status breakdowns.
* **Delivery** — completed, completion rate, on-time % with average days late/early, average and median days to
  complete, first-time approval rate, estimate accuracy (actual ÷ estimate; within ±20 % counts as accurate), time logged.
* **Weekly trend chart** — new, completed and late tasks per week, and hours logged per week (each with a table view).
* **Estimates vs actual, reviews (with recent change-request feedback), blockers (current blockers and reasons),
  certificates and evidence, where the time went (hours by category), a by-category table**, and full tables of open
  tasks (highest risk first, with forecast and idle days) and completed tasks (late/early, review rounds, estimate vs actual).
* **AI summary** — the figures put into words for a one-to-one (Overview, What is going well, Where to focus, Questions),
  using the configured local or cloud model or the built-in writer. It uses only the computed figures, never ranks or
  compares people, and is recorded in the AI activity log.
* **Download CSV** of all the person's tasks in the period.

Employees can open only their own analysis; managers only people in their team (others get 403).
API: `GET /api/analysis/people/{id}?start=&end=`, `POST /api/analysis/people/{id}/ai`, `GET /api/analysis/people/{id}/export.csv`.

CSV exports (this one and *Reports → Export CSV*) now neutralise cells starting with `=`, `+`, `-` or `@`, so a task
title or name cannot run as a spreadsheet formula when the file is opened in Excel or Google Sheets.

## Testing

```bash
pip install -r requirements-dev.txt
pytest -m "not fuzz and not e2e"     # unit + integration: fast (~1 min)
pytest -m fuzz                        # fuzzing (~4 min); deeper: FUZZ_EXAMPLES=200 pytest -m fuzz
pytest -m e2e                         # browser tests (needs `playwright install chromium` or CHROME_PATH)
pytest                                # everything
```

| Suite | Files | What it covers |
|---|---|---|
| **Unit** | `tests/test_unit.py` | Date maths for repeats (month ends, leap years), the @mention parser, calendar escaping and line folding, request validation, password hashing and strength, session-token tampering and expiry, workflow transition table, due/overdue flags, progress rules, time-log and repeat services, and that the task list query and the per-task permission check always agree. |
| **Integration** | `tests/test_features.py`, `test_person_analysis.py`, `test_core.py`, `test_profile.py`, `test_accounts_intake.py`, `test_ai.py`, `test_completion_ai.py`, `test_team_seed.py` | The HTTP API against a real database: every new feature end to end including permissions (other employees and other teams get 404), validation, limits and edge cases, plus the original auth, roles, workflow, reminders, reports, AI-safety, completion and knowledge-base tests. |
| **Fuzz** | `tests/test_fuzz.py` | *API fuzzing* with Schemathesis: every endpoint in the OpenAPI schema receives generated valid and invalid input, as a manager, as an employee and signed out; no request may cause a server error, and signed-out requests must always be refused. *Property tests* with Hypothesis for the parsers and date maths. *Stateful fuzzing*: random sequences of status changes, submissions, reviews, assignments, time logs and repeat rules by four different people, checking after every step that statuses and approval records agree, nobody reviews their own work, a repeating task creates at most one next occurrence, and someone from another team never changes anything. |
| **End-to-end** | `tests/test_e2e_browser.py` | A real server and headless Chrome: log time, set a repeat, duplicate, insert an @mention, bulk-change priority, download the calendar file, check employees see no bulk controls, and open the detailed analysis page (chart, AI summary, period presets, person switcher, CSV). Fails on any JavaScript error or failed request. |

All suites pass on SQLite and PostgreSQL 16 (`TEST_DATABASE_URL=...`).

### Bugs found by the new tests and fixed
* **Server errors on out-of-range numbers** — any ID larger than the database integer (e.g. `/api/tasks/9223372036854775808`,
  or such a number as `parent_id` or `assignee_id`) crashed with a 500 on about 40 endpoints. These now return 422.
* **NUL characters** — text containing `\x00` is accepted by SQLite but makes PostgreSQL (Supabase) fail with a 500.
  All request text is now validated and such input gets a clear 422.
* **Lost changes on duplicate notifications** — when two notifications with the same key raced, the code rolled back the
  whole database transaction, silently discarding the caller's other changes. It now uses a savepoint, so only the
  duplicate notification is dropped.
* **Search wildcards** — searching for `%` or `_` matched every task; they are now matched literally.
* **List limit** — `limit=0` or a negative limit returned wrong results; it must now be 1–500.

## Agentic AI design

```
Browser ──chat──▶ /api/ai/chat ──▶ agent loop ──▶ LLM provider (configurable)
                                     │   ▲
                         tool calls  ▼   │ tool results (permission-filtered, PII-redacted)
                               app/ai/tools.py ──▶ app/permissions.py (backend authorization)
                                     │
                     propose_* tools ▼
                              ai_proposals (status = pending)
                                     │  user presses Confirm (can edit first)
                                     ▼
                     app/ai/proposals.py ──▶ normal task services (permissions re-checked) ──▶ audit log
```

- **Read tools:** `list_tasks`, `get_task`, `search_tasks`, `daily_summary`, `workload_overview` (conflicts: many tasks due the same day, hours over capacity, several urgent tasks), `recurring_blockers`, `list_people`, and `review_brief` (managers only, for submitted tasks).
- **Propose tools:** `propose_create_task`, `propose_subtasks`, `propose_update_task` (statuses limited to not started, in progress or blocked), `propose_assign_task` (managers), `propose_comment`, and `propose_notification` (drafts a reminder, status update or review summary to send).
- **Nothing changes without explicit confirmation.** Proposals are stored with status `pending`. The user reviews each one in a card and can edit it, then confirms or discards it. On confirmation the change runs through the same services as the UI, under the confirming user's identity, so permissions are checked a second time.
- **No approval path exists for the AI.** No tool approves, rejects, submits, deletes or manages users. `propose_update_task` rejects review statuses at schema level, and the system prompt and the fallback both refuse approval requests. Tests verify all of this.
- **Authorization is never delegated to the LLM.** Every tool call is validated with Pydantic and permission-checked in the backend. Unknown tools, invalid arguments and inaccessible data all come back to the model as errors.
- **Audit:** every chat, tool call, proposal, confirmation, discard and failure is written to `audit_events` with `ai_related=true`. The *Activity log → AI activity only* page shows it.
- **Data minimisation:** the model receives names, titles, statuses and dates, and never emails or passwords. Free text is redacted for emails, phone numbers, long ID numbers and secret-like tokens. Conversation history is capped, and each user has an hourly rate limit.
- **Output validation:** tool arguments are checked against strict schemas, replies are length-capped and rendered as text (never HTML), proposals are re-validated on confirmation, and a step budget stops runaway tool loops.
- **Fallback:** if no provider is configured, or the provider errors or times out, the built-in assistant answers using the same tools. It parses relative dates, priorities, estimates and assignees, generates template subtasks, writes summaries and briefs, and drafts reminders. The UI shows a notice when this happens.

---

## Project layout

```
app/
  main.py            FastAPI app, security headers, static SPA, scheduler start-up
  config.py          environment settings (.env supported)
  models.py          SQLAlchemy schema (users, sessions, tasks, task_comments, task_events,
                     approvals, reminders, notifications, audit_events, ai_proposals,
                     ai_messages, performance_summaries)
  permissions.py     all authorization rules
  security.py        hashing, sessions, CSRF, auth dependencies
  schemas.py         request validation
  services/          tasks (state machine, approvals, @mentions), worklog, recurrence, completion, analysis,
                     knowledge, reminders, notify, reports, audit
  ai/                llm.py (providers), tools.py, agent.py, proposals.py, fallback.py, privacy.py
  routers/           auth, users, tasks, extras (time log, repeat, bulk, duplicate, calendar), completion,
                     analysis, knowledge, profile, reminders, reports, ai, ai_settings, audit
  seed.py            demo data
static/              index.html, app.css, app.js
tests/               unit, integration, fuzz and browser tests (SQLite by default, PostgreSQL optional)
docs/                generated DDL for SQLite and PostgreSQL
```

## Known limitations and next steps
- Schema changes need a migration tool; add Alembic before production schema changes.
- The reminder scheduler runs inside the web process. With several app replicas, run it in one dedicated worker by setting `SCHEDULER_ENABLED=false` on the others. Dedupe keys prevent double-sends either way.
- Times are stored in UTC and the browser displays them in local time. The "due today" boundary uses the server's date.
- Single-organisation model: one manager per employee, no SSO. OIDC/SAML can be added in `security.py`.
- The AI capacity heuristic assumes about 6 focused hours per working day. It is labelled as a heuristic in the output.
