"""
Tests for the FastAPI endpoints.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import get_db
from app.main import app
from app.models import Base


@pytest.fixture()
def client():
    """TestClient backed by an in-memory SQLite database."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine)

    def _override_get_db():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    engine.dispose()


# ── Health ──────────────────────────────────────────────────────────────────

def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "version" in data


# ── Create task ─────────────────────────────────────────────────────────────

def test_create_task(client):
    resp = client.post("/tasks", json={
        "task_type": "sleep_task",
        "payload": {"duration": 3},
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["task_type"] == "sleep_task"
    assert data["status"] == "PENDING"
    assert data["payload"] == {"duration": 3}
    assert data["retry_count"] == 0


def test_create_task_unknown_type(client):
    resp = client.post("/tasks", json={
        "task_type": "nonexistent",
        "payload": {},
    })
    assert resp.status_code == 400
    assert "Unknown task_type" in resp.json()["detail"]


# ── Get task by ID ──────────────────────────────────────────────────────────

def test_get_task_by_id(client):
    create_resp = client.post("/tasks", json={
        "task_type": "file_write_task",
        "payload": {"filename": "test.txt", "content": "hi"},
    })
    task_id = create_resp.json()["id"]

    get_resp = client.get(f"/tasks/{task_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == task_id


def test_get_task_not_found(client):
    resp = client.get("/tasks/00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404


# ── List tasks ──────────────────────────────────────────────────────────────

def test_list_tasks(client):
    client.post("/tasks", json={"task_type": "sleep_task", "payload": {}})
    client.post("/tasks", json={"task_type": "sleep_task", "payload": {}})

    resp = client.get("/tasks")
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_list_tasks_filter_status(client):
    client.post("/tasks", json={"task_type": "sleep_task", "payload": {}})

    resp = client.get("/tasks?status=RUNNING")
    assert resp.status_code == 200
    assert len(resp.json()) == 0

    resp = client.get("/tasks?status=PENDING")
    assert resp.status_code == 200
    assert len(resp.json()) == 1


def test_list_tasks_invalid_status(client):
    resp = client.get("/tasks?status=BANANA")
    assert resp.status_code == 400
