# MongoDB collections

The app creates these collections and indexes on startup (`app/db.py: init_db`). Every document's `_id` is an integer taken from the `counters` collection (one counter per collection), and references between documents (`*_id` fields) use those integers. A `locks` collection holds a single document used so that only one server instance loads the demo data.

## `ai_messages`

Assistant conversation history (redacted before it is sent to an LLM).

**Fields:** `conversation_id`, `user_id`, `role`, `content`, `provider`, `created_at`

**Indexes:** `conversation_id`

## `ai_proposals`

Changes the assistant has proposed. They take effect only when the user confirms, after permissions are checked again.

**Fields:** `user_id`, `conversation_id`, `kind`, `payload`, `summary`, `rationale`, `status`, `result`, `created_at`, `decided_at`

**Indexes:** `user_id`

## `approvals`

One record per submission for approval, with the manager's decision. Only a person can decide; the AI has no approve tool.

**Fields:** `task_id`, `submitted_by_id`, `submitted_at`, `submission_note`, `actual_hours`, `decision`, `reviewer_id`, `decision_comment`, `decided_at`

**Indexes:** `task_id`

## `audit_events`

Security and AI audit trail (who did what, and whether the AI proposed it).

**Fields:** `actor_id`, `action`, `entity_type`, `entity_id`, `details`, `ai_related`, `ip`, `created_at`

**Indexes:** `actor_id` + `_id`

## `notifications`

In-app (and optional e-mail) notifications. The unique `dedupe_key` stops the same reminder being sent twice.

**Fields:** `user_id`, `task_id`, `kind`, `title`, `body`, `dedupe_key`, `created_at`, `read_at`, `emailed_at`

**Indexes:** `dedupe_key` (unique), `user_id` + `created_at`

## `performance_summaries`

Saved, manager-written period summaries with the metrics they were based on.

**Fields:** `subject_user_id`, `period_start`, `period_end`, `metrics`, `task_ids`, `note`, `created_by_id`, `created_at`

**Indexes:** none beyond `_id`

## `reminders`

Scheduled reminders (custom, due-soon, overdue).

**Fields:** `user_id`, `task_id`, `remind_at`, `note`, `source`, `status`, `created_by_id`, `created_at`, `sent_at`

**Indexes:** `status` + `remind_at`

## `task_comments`

Notes, blockers and progress updates on a task.

**Fields:** `task_id`, `author_id`, `kind`, `body`, `via_ai`, `created_at`

**Indexes:** `task_id`

## `task_events`

Append-only change history for each task.

**Fields:** `task_id`, `actor_id`, `event_type`, `from_value`, `to_value`, `note`, `via_ai`, `created_at`

**Indexes:** `task_id`

## `tasks`

Work items. `status` is one of Not Started, In Progress, Blocked, Submitted for Approval, Approved, Needs Changes. `intake_status` (pending/accepted/declined) tracks manager acceptance of tasks employees create themselves. `start_date`/`due_date` are stored as midnight UTC datetimes.

**Fields:** `title`, `description`, `assignee_id`, `creator_id`, `parent_id`, `priority`, `category`, `estimated_hours`, `actual_hours`, `start_date`, `due_date`, `reminder_at`, `status`, `source`, `requires_review`, `intake_status`, `intake_note`, `intake_reviewed_by_id`, `intake_reviewed_at`, `submitted_at`, `completed_at`, `reviewed_by_id`, `created_at`, `updated_at`

**Indexes:** `assignee_id`, `creator_id`, `status`, `due_date`, `intake_status`, `parent_id`

## `users`

Managers and employees. `manager_id` links an employee to their manager; `session_version` is increased to sign a user out everywhere (password change or reset). Passwords are stored only as scrypt hashes.

**Fields:** `email`, `full_name`, `password_hash`, `role`, `manager_id`, `job_title`, `is_active`, `failed_logins`, `session_version`, `must_change_password`, `locked_until`, `notify_in_app`, `notify_email`, `due_soon_hours`, `overdue_reminders`, `created_at`

**Indexes:** `email` (unique), `manager_id`
