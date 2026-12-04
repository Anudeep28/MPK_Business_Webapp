"""Follow-up task endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.deps import DbSession, Paging
from app.errors import NotFoundError
from app.models import Contact, Task
from app.schemas.common import OkResponse, Page
from app.schemas.task import TaskCreate, TaskRead, TaskUpdate
from app.utils.crud import paginate
from app.utils.time import utcnow

router = APIRouter(prefix="/tasks", tags=["Tasks"])


@router.get("", response_model=Page[TaskRead])
def list_tasks(
    db: DbSession,
    paging: Paging,
    status: str | None = Query("open"),
    due: str | None = Query(None, description="today | overdue"),
):
    stmt = select(Task)
    if status:
        stmt = stmt.where(Task.status == status)
    if due == "today":
        stmt = stmt.where(Task.due_at.is_not(None))
    elif due == "overdue":
        stmt = stmt.where(Task.due_at.is_not(None), Task.due_at < utcnow(), Task.status == "open")
    stmt = stmt.order_by(Task.due_at.asc().nullslast(), Task.created_at.desc())
    tasks, total, pages = paginate(db, stmt, paging.page, paging.page_size)
    items: list[TaskRead] = []
    contact_ids = {task.contact_id for task in tasks if task.contact_id}
    names: dict[int, str] = {}
    if contact_ids:
        rows = db.execute(select(Contact.id, Contact.name, Contact.phone_e164).where(Contact.id.in_(contact_ids))).all()
        names = {row[0]: (row[1] or row[2] or f"Contact #{row[0]}") for row in rows}
    for task in tasks:
        item = TaskRead.model_validate(task)
        item.contact_name = names.get(task.contact_id or 0)
        items.append(item)
    return Page[TaskRead](items=items, total=total, page=paging.page, page_size=paging.page_size, pages=pages)


@router.post("", response_model=TaskRead, status_code=201)
def create_task(payload: TaskCreate, db: DbSession) -> TaskRead:
    task = Task(**payload.model_dump(exclude_unset=True))
    db.add(task)
    db.flush()
    return TaskRead.model_validate(task)


@router.patch("/{task_id}", response_model=TaskRead)
def update_task(task_id: int, payload: TaskUpdate, db: DbSession) -> TaskRead:
    task = db.get(Task, task_id)
    if task is None:
        raise NotFoundError("Task not found")
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(task, key, value)
    if data.get("status") == "done" and not task.completed_at:
        task.completed_at = utcnow()
    if data.get("status") == "open":
        task.completed_at = None
    db.flush()
    return TaskRead.model_validate(task)


@router.delete("/{task_id}", response_model=OkResponse)
def delete_task(task_id: int, db: DbSession) -> OkResponse:
    task = db.get(Task, task_id)
    if task is None:
        return OkResponse(message="Task already removed")
    db.delete(task)
    return OkResponse(message="Task deleted")
