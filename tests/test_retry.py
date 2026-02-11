"""
Tests for retry logic and exponential backoff.
"""

from app.models import Task, TaskStatus
from worker.engine import handle_retry_or_fail, mark_success, _backoff_delay


def _make_task(db_session, **overrides):
    defaults = dict(task_type="sleep_task", payload={"duration": 1}, max_retries=3)
    defaults.update(overrides)
    task = Task(**defaults)
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return task


# ── Backoff formula ─────────────────────────────────────────────────────────

def test_backoff_exponential():
    """Delay should be 2^retry_count seconds."""
    assert _backoff_delay(0) == 1
    assert _backoff_delay(1) == 2
    assert _backoff_delay(2) == 4
    assert _backoff_delay(3) == 8


def test_backoff_caps_at_300():
    """Delay should never exceed 300 seconds."""
    assert _backoff_delay(100) == 300


# ── Retry → re-queue ───────────────────────────────────────────────────────

def test_retry_requeues_as_pending(db_session):
    """After a retriable failure, status should revert to PENDING."""
    task = _make_task(db_session, status=TaskStatus.RUNNING)
    error = RuntimeError("temporary glitch")

    handle_retry_or_fail(db_session, task, error)
    db_session.refresh(task)

    assert task.status == TaskStatus.PENDING
    assert task.retry_count == 1
    assert task.next_run_at is not None
    assert task.worker_id is None
    assert task.lease_expires_at is None
    assert "temporary glitch" in task.error_message


# ── Max retries exhausted → FAILED ─────────────────────────────────────────

def test_task_fails_after_max_retries(db_session):
    """When retry_count reaches max_retries the task should be FAILED."""
    task = _make_task(
        db_session,
        status=TaskStatus.RUNNING,
        retry_count=2,  # already failed twice, max_retries=3
        max_retries=3,
    )
    error = RuntimeError("permanent error")

    handle_retry_or_fail(db_session, task, error)
    db_session.refresh(task)

    assert task.status == TaskStatus.FAILED
    assert task.retry_count == 3


# ── Success clears transient fields ────────────────────────────────────────

def test_mark_success_clears_lease(db_session):
    """After success, lease and error fields should be cleared."""
    task = _make_task(db_session, status=TaskStatus.RUNNING)
    mark_success(db_session, task, {"slept_for": 1})
    db_session.refresh(task)

    assert task.status == TaskStatus.SUCCESS
    assert task.result == {"slept_for": 1}
    assert task.lease_expires_at is None
    assert task.error_message is None
