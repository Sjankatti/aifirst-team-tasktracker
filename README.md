# TaskTracker

A secure, responsive web app for employees and managers to plan, assign, track, review and analyse daily work. It includes an agentic AI assistant that **proposes** actions but never makes task decisions or approvals on anyone's behalf.

**Stack:** Python 3.11+ · FastAPI · MongoDB (Atlas or self-hosted, via PyMongo) · dependency-free HTML/CSS/JS front end (no build step) · pluggable LLM backend (OpenAI-compatible, Anthropic, Ollama, or a built-in fallback).

---

## Quick start (about 2 minutes)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                     # optional: works with defaults
uvicorn app.main:app --reload
```

Open <http://localhost:8000>. Without `MONGODB_URI` the app runs on an in-memory database and loads demo data, which is handy for a first look. Set `MONGODB_URI` in `.env` to keep your data.

| Role | Email | Password |
|---|---|---|
| Manager (team of 4) | `manager@example.com` | `Manager123!` |
| Employee | `priya@example.com` (also `rahul@`, `meera@`, `arjun@`) | `Employee123!` |
| Second manager (separate team, to show data isolation) | `manager2@example.com` | `Manager123!` |

Reset the demo data with `python -m app.seed --reset`. API docs are at `/api/docs` (turned off when `APP_ENV=production`).

Run the tests with `pytest`. There are 39 tests covering auth, accounts, RBAC, the workflow, reminders, reports and AI safety. They use an in-memory MongoDB by default; set `TEST_MONGODB_URI` to run them against a real server (use a throwaway database: the tests drop it).

### MongoDB

**MongoDB Atlas (free tier):** create a cluster, add a database user, and under *Network Access* allow `0.0.0.0/0` (serverless hosts such as Vercel have no fixed IP). Copy the `mongodb+srv://…` string into `MONGODB_URI`. On Vercel, add it as a *Sensitive* environment variable; never commit it.

**Self-hosted with Docker:**

```bash
cp .env.example .env     # set SECRET_KEY, APP_ENV=production, COOKIE_SECURE=true (behind HTTPS), SEED_DEMO_DATA=false
docker compose up --build
```

Collections and indexes (including unique e-mail and notification de-duplication keys) are created on startup. Record ids are integers drawn from a `counters` collection, so URLs stay short. The collection layout is described in `docs/collections.md`.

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
  db.py              MongoDB connection, small document mapper, indexes
  models.py          document models (users, tasks, task_comments, task_events, approvals,
                     reminders, notifications, audit_events, ai_proposals, ai_messages,
                     performance_summaries)
  permissions.py     all authorization rules
  security.py        hashing, sessions, CSRF, auth dependencies
  schemas.py         request validation
  services/          tasks (state machine and approvals), reminders, notify, reports, audit
  ai/                llm.py (providers), tools.py, agent.py, proposals.py, fallback.py, privacy.py
  routers/           auth, users, tasks, reminders, reports, ai, audit
  seed.py            demo data
static/              index.html, app.css, app.js
tests/               pytest suite (in-memory MongoDB by default, real server optional)
docs/                MongoDB collection reference
```

## Known limitations and next steps
- Schema changes need a migration tool; add Alembic before production schema changes.
- The reminder scheduler runs inside the web process. With several app replicas, run it in one dedicated worker by setting `SCHEDULER_ENABLED=false` on the others. Dedupe keys prevent double-sends either way.
- Times are stored in UTC and the browser displays them in local time. The "due today" boundary uses the server's date.
- Single-organisation model: one manager per employee, no SSO. OIDC/SAML can be added in `security.py`.
- The AI capacity heuristic assumes about 6 focused hours per working day. It is labelled as a heuristic in the output.
