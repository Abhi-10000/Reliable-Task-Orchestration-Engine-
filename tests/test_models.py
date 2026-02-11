"""
Tests for the Task model — creation, defaults, status transitions.
"""

import uuid

from app.models import Task, TaskStatus


def test_task_creation_defaults(db_session):
    """A new task should have sensible defaults."""
    task = Task(task_type="sleep_task", payload={"duration": 5})
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)

    assert task.id is not None
    assert isinstance(task.id, uuid.UUID)
    assert task.task_type == "sleep_task"
    assert task.payload == {"duration": 5}
    assert task.status == TaskStatus.PENDING
    assert task.retry_count == 0
    assert task.max_retries == 3
    assert task.lease_expires_at is None
    assert task.worker_id is None


def test_task_status_transition(db_session):
    """Status should be freely writeable (no ORM-level constraint)."""
    task = Task(task_type="sleep_task", payload={})
    db_session.add(task)
    db_session.commit()

    task.status = TaskStatus.RUNNING
    db_session.commit()
    db_session.refresh(task)
    assert task.status == TaskStatus.RUNNING

    task.status = TaskStatus.SUCCESS
    db_session.commit()
    db_session.refresh(task)
    assert task.status == TaskStatus.SUCCESS


def test_task_payload_roundtrip(db_session):
    """JSON payload should survive a write/read cycle."""
    payload = {"url": "https://example.com", "headers": {"X-Custom": "val"}}
    task = Task(task_type="http_call_task", payload=payload)
    db_session.add(task)
    db_session.commit()

    fetched = db_session.query(Task).filter(Task.id == task.id).one()
    assert fetched.payload == payload
