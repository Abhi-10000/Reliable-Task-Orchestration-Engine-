"""
API routes for the Task Orchestrator.
"""

from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Task, TaskStatus
from app.schemas import HealthResponse, TaskCreate, TaskResponse
from app.tasks.registry import TASK_REGISTRY

router = APIRouter()


# ── Health ──────────────────────────────────────────────────────────────────
@router.get("/health", response_model=HealthResponse, tags=["system"])
def health_check():
    return HealthResponse()


# ── Create Task ─────────────────────────────────────────────────────────────
@router.post("/tasks", response_model=TaskResponse, status_code=201, tags=["tasks"])
def create_task(body: TaskCreate, db: Session = Depends(get_db)):
    # Validate task type exists in registry
    if body.task_type not in TASK_REGISTRY:
        available = ", ".join(sorted(TASK_REGISTRY.keys()))
        raise HTTPException(
            status_code=400,
            detail=f"Unknown task_type '{body.task_type}'. Available: {available}",
        )

    task = Task(
        task_type=body.task_type,
        payload=body.payload,
        max_retries=body.max_retries,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task


# ── Get Task by ID ──────────────────────────────────────────────────────────
@router.get("/tasks/{task_id}", response_model=TaskResponse, tags=["tasks"])
def get_task(task_id: uuid.UUID, db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.id == task_id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


# ── List Tasks ──────────────────────────────────────────────────────────────
@router.get("/tasks", response_model=list[TaskResponse], tags=["tasks"])
def list_tasks(
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Task)
    if status:
        status_upper = status.upper()
        valid = {TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.SUCCESS, TaskStatus.FAILED}
        if status_upper not in valid:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid status '{status}'. Valid: {', '.join(sorted(valid))}",
            )
        query = query.filter(Task.status == status_upper)

    tasks = query.order_by(Task.created_at.desc()).offset(offset).limit(limit).all()
    return tasks
