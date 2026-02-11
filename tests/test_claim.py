"""
Tests for the task claiming logic.
"""

from datetime import datetime, timedelta, timezone

from app.models import Task, TaskStatus
from worker.engine import claim_task


def _make_task(db_session, **overrides):
    """Helper to insert a task with optional overrides."""
    defaults = dict(task_type="sleep_task", payload={"duration": 1})
    defaults.update(overrides)
    task = Task(**defaults)
    db_session.add(task)
    db_session.commit()
    db_session.refresh(task)
    return task


# ── Basic claim ─────────────────────────────────────────────────────────────

def test_claim_returns_pending_task(db_session):
    """Claiming should pick up a PENDING task."""
    _make_task(db_session)
    claimed = claim_task(db_session, "worker-test")

    assert claimed is not None
    assert claimed.status == TaskStatus.RUNNING
    assert claimed.worker_id == "worker-test"
    assert claimed.lease_expires_at is not None


def test_claim_returns_none_when_empty(db_session):
    """Claiming from an empty queue should return None."""
    assert claim_task(db_session, "worker-test") is None


def test_claim_skips_already_running(db_session):
    """A task that is RUNNING with a valid lease should NOT be re-claimed."""
    _make_task(
        db_session,
        status=TaskStatus.RUNNING,
        worker_id="worker-other",
        lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    assert claim_task(db_session, "worker-test") is None


# ── Expired lease recovery ──────────────────────────────────────────────────

def test_claim_picks_up_expired_lease(db_session):
    """A RUNNING task whose lease has expired should be re-claimed."""
    _make_task(
        db_session,
        status=TaskStatus.RUNNING,
        worker_id="worker-dead",
        lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=10),
    )

    claimed = claim_task(db_session, "worker-new")
    assert claimed is not None
    assert claimed.worker_id == "worker-new"
    assert claimed.status == TaskStatus.RUNNING


# ── Ordering ────────────────────────────────────────────────────────────────

def test_claim_oldest_first(db_session):
    """Claims should pick the oldest PENDING task."""
    t1 = _make_task(db_session)
    t2 = _make_task(db_session)

    claimed = claim_task(db_session, "worker-test")
    assert claimed.id == t1.id


# ── next_run_at ─────────────────────────────────────────────────────────────

def test_claim_skips_task_with_future_next_run_at(db_session):
    """A PENDING task whose next_run_at is in the future should be skipped."""
    _make_task(
        db_session,
        next_run_at=datetime.now(timezone.utc) + timedelta(minutes=5),
    )
    assert claim_task(db_session, "worker-test") is None


def test_claim_picks_up_task_with_past_next_run_at(db_session):
    """A PENDING task whose next_run_at has passed should be claimable."""
    _make_task(
        db_session,
        next_run_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )
    claimed = claim_task(db_session, "worker-test")
    assert claimed is not None
