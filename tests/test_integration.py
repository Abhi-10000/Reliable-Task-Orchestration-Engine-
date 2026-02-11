"""
Integration test — end-to-end: create a task via API, run the worker loop
for a short burst, and verify the task reaches SUCCESS in the database.
"""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import get_db
from app.main import app
from app.models import Base, Task, TaskStatus
from worker.engine import claim_task, execute_task, mark_success, handle_retry_or_fail


@pytest.fixture()
def integration_env(tmp_path):
    """Set up a file-based SQLite DB (shared across API + worker thread)."""
    db_path = tmp_path / "test.db"
    db_url = f"sqlite:///{db_path}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def _override_get_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    client = TestClient(app)

    yield client, TestSession, engine

    app.dependency_overrides.clear()
    engine.dispose()


def test_end_to_end_sleep_task(integration_env):
    """Submit a sleep_task(0.1s) → worker claims & executes → status is SUCCESS."""
    client, TestSession, engine = integration_env

    # 1. Create task via API
    resp = client.post("/tasks", json={
        "task_type": "sleep_task",
        "payload": {"duration": 0.1},
    })
    assert resp.status_code == 201
    task_id = resp.json()["id"]

    # 2. Simulate a single worker iteration
    session = TestSession()
    task = claim_task(session, "worker-integration")
    assert task is not None
    assert str(task.id) == task_id

    result = execute_task(task)
    mark_success(session, task, result)
    session.close()

    # 3. Verify via API
    get_resp = client.get(f"/tasks/{task_id}")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["status"] == "SUCCESS"
    assert data["result"] == {"slept_for": 0.1}


def test_end_to_end_file_write_task(integration_env, tmp_path, monkeypatch):
    """Submit a file_write_task → worker executes → file exists on disk."""
    client, TestSession, engine = integration_env

    # Redirect task output to tmp_path
    import app.tasks.file_write as fw
    monkeypatch.setattr(fw, "OUTPUT_DIR", tmp_path / "output")

    resp = client.post("/tasks", json={
        "task_type": "file_write_task",
        "payload": {"filename": "hello.txt", "content": "hello world"},
    })
    assert resp.status_code == 201
    task_id = resp.json()["id"]

    session = TestSession()
    task = claim_task(session, "worker-integration")
    result = execute_task(task)
    mark_success(session, task, result)
    session.close()

    # Verify file was written
    written_file = tmp_path / "output" / "hello.txt"
    assert written_file.exists()
    assert written_file.read_text(encoding="utf-8") == "hello world"

    # Verify via API
    data = client.get(f"/tasks/{task_id}").json()
    assert data["status"] == "SUCCESS"


def test_retry_on_failure(integration_env):
    """A failing task should be re-queued as PENDING with incremented retry_count."""
    client, TestSession, engine = integration_env

    resp = client.post("/tasks", json={
        "task_type": "http_call_task",
        "payload": {"url": "http://nonexistent.invalid"},
        "max_retries": 3,
    })
    assert resp.status_code == 201
    task_id = resp.json()["id"]

    session = TestSession()
    task = claim_task(session, "worker-integration")
    assert task is not None

    # Execute will fail (DNS resolution failure)
    try:
        execute_task(task)
        mark_success(session, task, {})
    except Exception as exc:
        handle_retry_or_fail(session, task, exc)

    session.close()

    data = client.get(f"/tasks/{task_id}").json()
    assert data["status"] == "PENDING"
    assert data["retry_count"] == 1
    assert data["error_message"] is not None
