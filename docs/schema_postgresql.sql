-- TaskTracker schema (postgresql). Generated from app/models.py by scripts/export_schema.py

CREATE TABLE users (
	id SERIAL NOT NULL, 
	email VARCHAR(254) NOT NULL, 
	full_name VARCHAR(120) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	role VARCHAR(20) NOT NULL, 
	manager_id INTEGER, 
	job_title VARCHAR(120), 
	is_active BOOLEAN NOT NULL, 
	failed_logins INTEGER NOT NULL, 
	locked_until TIMESTAMP WITHOUT TIME ZONE, 
	notify_in_app BOOLEAN NOT NULL, 
	notify_email BOOLEAN NOT NULL, 
	due_soon_hours INTEGER NOT NULL, 
	overdue_reminders BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(manager_id) REFERENCES users (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE INDEX ix_users_manager_id ON users (manager_id);

CREATE TABLE ai_messages (
	id SERIAL NOT NULL, 
	conversation_id VARCHAR(40) NOT NULL, 
	user_id INTEGER NOT NULL, 
	role VARCHAR(12) NOT NULL, 
	content TEXT NOT NULL, 
	provider VARCHAR(30), 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_messages_conversation_id ON ai_messages (conversation_id);

CREATE INDEX ix_ai_messages_user_id ON ai_messages (user_id);

CREATE TABLE ai_proposals (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	conversation_id VARCHAR(40), 
	kind VARCHAR(30) NOT NULL, 
	payload JSON NOT NULL, 
	summary VARCHAR(300) NOT NULL, 
	rationale TEXT NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	result JSON NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	decided_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_ai_proposals_conversation_id ON ai_proposals (conversation_id);

CREATE INDEX ix_ai_proposals_user_id ON ai_proposals (user_id);

CREATE TABLE audit_events (
	id SERIAL NOT NULL, 
	actor_id INTEGER, 
	action VARCHAR(60) NOT NULL, 
	entity_type VARCHAR(40), 
	entity_id INTEGER, 
	details JSON NOT NULL, 
	ai_related BOOLEAN NOT NULL, 
	ip VARCHAR(64), 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_audit_events_action ON audit_events (action);

CREATE INDEX ix_audit_events_actor_id ON audit_events (actor_id);

CREATE INDEX ix_audit_events_ai_related ON audit_events (ai_related);

CREATE INDEX ix_audit_events_created_at ON audit_events (created_at);

CREATE TABLE performance_summaries (
	id SERIAL NOT NULL, 
	subject_user_id INTEGER NOT NULL, 
	period_start DATE NOT NULL, 
	period_end DATE NOT NULL, 
	metrics JSON NOT NULL, 
	task_ids JSON NOT NULL, 
	note TEXT NOT NULL, 
	created_by_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(subject_user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(created_by_id) REFERENCES users (id)
);

CREATE INDEX ix_performance_summaries_subject_user_id ON performance_summaries (subject_user_id);

CREATE TABLE sessions (
	id VARCHAR(64) NOT NULL, 
	user_id INTEGER NOT NULL, 
	csrf_token VARCHAR(64) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	ip VARCHAR(64), 
	user_agent VARCHAR(255), 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE INDEX ix_sessions_user_id ON sessions (user_id);

CREATE TABLE tasks (
	id SERIAL NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	description TEXT NOT NULL, 
	assignee_id INTEGER, 
	creator_id INTEGER NOT NULL, 
	parent_id INTEGER, 
	priority VARCHAR(10) NOT NULL, 
	category VARCHAR(60) NOT NULL, 
	estimated_hours FLOAT, 
	actual_hours FLOAT, 
	start_date DATE, 
	due_date DATE, 
	reminder_at TIMESTAMP WITHOUT TIME ZONE, 
	status VARCHAR(20) NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	requires_review BOOLEAN NOT NULL, 
	submitted_at TIMESTAMP WITHOUT TIME ZONE, 
	completed_at TIMESTAMP WITHOUT TIME ZONE, 
	reviewed_by_id INTEGER, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(assignee_id) REFERENCES users (id), 
	FOREIGN KEY(creator_id) REFERENCES users (id), 
	FOREIGN KEY(parent_id) REFERENCES tasks (id) ON DELETE SET NULL, 
	FOREIGN KEY(reviewed_by_id) REFERENCES users (id)
);

CREATE INDEX ix_tasks_assignee_id ON tasks (assignee_id);

CREATE INDEX ix_tasks_assignee_status ON tasks (assignee_id, status);

CREATE INDEX ix_tasks_created_at ON tasks (created_at);

CREATE INDEX ix_tasks_creator_id ON tasks (creator_id);

CREATE INDEX ix_tasks_due_date ON tasks (due_date);

CREATE INDEX ix_tasks_parent_id ON tasks (parent_id);

CREATE INDEX ix_tasks_status ON tasks (status);

CREATE TABLE approvals (
	id SERIAL NOT NULL, 
	task_id INTEGER NOT NULL, 
	submitted_by_id INTEGER NOT NULL, 
	submitted_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	submission_note TEXT NOT NULL, 
	actual_hours FLOAT, 
	decision VARCHAR(20) NOT NULL, 
	reviewer_id INTEGER, 
	decision_comment TEXT, 
	decided_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE, 
	FOREIGN KEY(submitted_by_id) REFERENCES users (id), 
	FOREIGN KEY(reviewer_id) REFERENCES users (id)
);

CREATE INDEX ix_approvals_task_id ON approvals (task_id);

CREATE TABLE notifications (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	task_id INTEGER, 
	kind VARCHAR(30) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	body TEXT NOT NULL, 
	dedupe_key VARCHAR(160) NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	read_at TIMESTAMP WITHOUT TIME ZONE, 
	emailed_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_notification_dedupe UNIQUE (dedupe_key), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE
);

CREATE INDEX ix_notifications_created_at ON notifications (created_at);

CREATE INDEX ix_notifications_user_id ON notifications (user_id);

CREATE TABLE reminders (
	id SERIAL NOT NULL, 
	user_id INTEGER NOT NULL, 
	task_id INTEGER, 
	remind_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	note VARCHAR(300) NOT NULL, 
	source VARCHAR(20) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	created_by_id INTEGER NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	sent_at TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE, 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE, 
	FOREIGN KEY(created_by_id) REFERENCES users (id)
);

CREATE INDEX ix_reminders_remind_at ON reminders (remind_at);

CREATE INDEX ix_reminders_task_id ON reminders (task_id);

CREATE INDEX ix_reminders_user_id ON reminders (user_id);

CREATE TABLE task_comments (
	id SERIAL NOT NULL, 
	task_id INTEGER NOT NULL, 
	author_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	body TEXT NOT NULL, 
	via_ai BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE, 
	FOREIGN KEY(author_id) REFERENCES users (id)
);

CREATE INDEX ix_task_comments_task_id ON task_comments (task_id);

CREATE TABLE task_events (
	id SERIAL NOT NULL, 
	task_id INTEGER NOT NULL, 
	actor_id INTEGER NOT NULL, 
	event_type VARCHAR(30) NOT NULL, 
	from_value VARCHAR(200), 
	to_value VARCHAR(200), 
	note TEXT, 
	via_ai BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(task_id) REFERENCES tasks (id) ON DELETE CASCADE, 
	FOREIGN KEY(actor_id) REFERENCES users (id)
);

CREATE INDEX ix_task_events_created_at ON task_events (created_at);

CREATE INDEX ix_task_events_task_id ON task_events (task_id);
