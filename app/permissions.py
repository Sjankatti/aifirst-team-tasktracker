"""Single source of truth for authorization.

Every HTTP endpoint *and every AI tool* calls these functions with the signed-in user.
The LLM never decides what a user may see or do.
"""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from .models import Task, User


def team_ids(db: Session, manager: User) -> list[int]:
    """Direct reports of a manager (active and inactive, so history stays visible)."""
    if not manager.is_manager:
        return []
    return list(db.scalars(select(User.id).where(User.manager_id == manager.id)))


def visible_user_ids(db: Session, user: User) -> list[int]:
    return [user.id, *team_ids(db, user)] if user.is_manager else [user.id]


def visible_tasks_query(db: Session, user: User) -> Select:
    """SELECT of all tasks the user is allowed to read."""
    q = select(Task)
    if user.is_manager:
        ids = visible_user_ids(db, user)
        return q.where(or_(Task.assignee_id.in_(ids), Task.creator_id.in_(ids)))
    return q.where(or_(Task.assignee_id == user.id, Task.creator_id == user.id))


def can_view_task(db: Session, user: User, task: Task) -> bool:
    if task.assignee_id == user.id or task.creator_id == user.id:
        return True
    if user.is_manager:
        ids = set(team_ids(db, user))
        return task.assignee_id in ids or task.creator_id in ids
    return False


def get_visible_task(db: Session, user: User, task_id: int) -> Task:
    task = db.get(Task, task_id)
    # 404 (not 403) so the existence of other people's tasks is not leaked
    if not task or not can_view_task(db, user, task):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return task


def is_manager_of_task(db: Session, user: User, task: Task) -> bool:
    if not user.is_manager:
        return False
    ids = set(team_ids(db, user)) | {user.id}
    return task.assignee_id in ids or task.creator_id in ids


def can_edit_core_fields(db: Session, user: User, task: Task) -> bool:
    """Title, description, priority, category, estimate, dates."""
    if is_manager_of_task(db, user, task):
        return True
    # Employees may fully edit tasks they identified themselves (not manager-assigned ones)
    return task.creator_id == user.id and task.source in {"self", "proposed"} and task.status not in {"approved"}


def can_update_progress(db: Session, user: User, task: Task) -> bool:
    """Status changes (other than review decisions), actual effort, reminder."""
    return task.assignee_id == user.id or is_manager_of_task(db, user, task)


def can_assign(db: Session, user: User, task: Task, assignee_id: int | None) -> bool:
    if not is_manager_of_task(db, user, task):
        return False
    return assignee_id is None or assignee_id in assignable_user_ids(db, user)


def assignable_user_ids(db: Session, user: User) -> set[int]:
    if not user.is_manager:
        return {user.id}
    ids = set(db.scalars(select(User.id).where(User.manager_id == user.id, User.is_active.is_(True),
                                               User.deleted_at.is_(None))))
    return ids | {user.id}


def can_review(db: Session, user: User, task: Task) -> bool:
    """Approve / request changes. Only a human manager; never the submitter themself."""
    if not user.is_manager or task.assignee_id == user.id:
        return False
    return task.assignee_id in set(team_ids(db, user)) or (task.creator_id == user.id and task.assignee_id is not None)


def can_review_intake(db: Session, user: User, task: Task) -> bool:
    """Accept/decline a task an employee created: only that employee's manager."""
    if not user.is_manager or task.creator_id == user.id:
        return False
    return task.creator_id in set(team_ids(db, user))


def can_view_user(db: Session, viewer: User, target_id: int) -> bool:
    return target_id in visible_user_ids(db, viewer)


def require(cond: bool, msg: str = "You do not have permission to do that") -> None:
    if not cond:
        raise HTTPException(status.HTTP_403_FORBIDDEN, msg)
