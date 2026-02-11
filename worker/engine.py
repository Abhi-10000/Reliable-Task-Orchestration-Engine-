"""
Worker engine — the heart of the orchestrator.

Responsibilities:
  1. Claim a task via lease-based locking
  2. Execute the task function
  3. Mark success or handle retry / failure
  4. Recover crashed tasks whose leases have expired

Supports both PostgreSQL (FOR UPDATE SKIP LOCKED) and SQLite (optimistic UPDATE).
"""

from __future__ import annotations

import logging
import signal
import socket
import os
import time
import traceback
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, or_, text, update
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import Task, TaskStatus
from app.tasks.registry import get_task_fn

logger = logging.getLogger("worker")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _worker_id() -> str:
    """Generate a human-readable, unique worker identifier."""
    return f"worker-{socket.gethostname()}-{os.getpid()}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_postgres(session: Session) -> bool:
    """Check if the current DB backend is PostgreSQL."""
    return "postgresql" in str(session.bind.url)


def _backoff_delay(retry_count: int) -> float:
    """Exponential backoff: 2^retry_count seconds (capped at 5 min)."""
    return min(2 ** retry_count, 300)


# ---------------------------------------------------------------------------
# Claim — PostgreSQL path (FOR UPDATE SKIP LOCKED)
# ---------------------------------------------------------------------------

def _claim_task_postgres(session: Session, worker: str) -> Task | None:
    """Atomically claim one task using PostgreSQL row-level locking."""
    now = _now()

    task = (
        session.query(Task)
        .filter(
            or_(
                # Ready to run
                and_(
                    Task.status == TaskStatus.PENDING,
                    or_(Task.next_run_at.is_(None), Task.next_run_at <= now),
                ),
                # Lease expired (crashed worker)
                and_(
                    Task.status == TaskStatus.RUNNING,
                    Task.lease_expires_at < now,
                ),
            )
        )
        .order_by(Task.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
        .first()
    )

    if task is None:
        return None

    task.status = TaskStatus.RUNNING
    task.worker_id = worker
    task.lease_expires_at = now + timedelta(seconds=settings.LEASE_DURATION_SECONDS)
    task.updated_at = now
    session.commit()
    return task


# ---------------------------------------------------------------------------
# Claim — SQLite path (optimistic UPDATE … WHERE)
# ---------------------------------------------------------------------------

def _claim_task_sqlite(session: Session, worker: str) -> Task | None:
    """Claim one task using SQLite-compatible optimistic locking.

    SQLite serialises writes at the database level, so we simply
    UPDATE the first eligible row and check rowcount.
    """
    now = _now()

    # Find a candidate
    candidate = (
        session.query(Task)
        .filter(
            or_(
                and_(
                    Task.status == TaskStatus.PENDING,
                    or_(Task.next_run_at.is_(None), Task.next_run_at <= now),
                ),
                and_(
                    Task.status == TaskStatus.RUNNING,
                    Task.lease_expires_at < now,
                ),
            )
        )
        .order_by(Task.created_at)
        .first()
    )

    if candidate is None:
        return None

    # Optimistic update — only succeeds if status hasn't changed
    old_status = candidate.status
    result = session.execute(
        update(Task)
        .where(
            and_(
                Task.id == candidate.id,
                Task.status == old_status,
            )
        )
        .values(
            status=TaskStatus.RUNNING,
            worker_id=worker,
            lease_expires_at=now + timedelta(seconds=settings.LEASE_DURATION_SECONDS),
            updated_at=now,
        )
    )
    session.commit()

    if result.rowcount == 0:
        # Another worker grabbed it — try again next poll
        return None

    # Refresh to get the updated row
    session.refresh(candidate)
    return candidate


# ---------------------------------------------------------------------------
# Public claim function
# ---------------------------------------------------------------------------

def claim_task(session: Session, worker: str) -> Task | None:
    """Claim the next available task (auto-detects DB backend)."""
    if _is_postgres(session):
        return _claim_task_postgres(session, worker)
    return _claim_task_sqlite(session, worker)


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def execute_task(task: Task) -> dict:
    """Look up and run the task function, returning its result dict."""
    fn = get_task_fn(task.task_type)
    return fn(task.payload)


# ---------------------------------------------------------------------------
# Post-execution handlers
# ---------------------------------------------------------------------------

def mark_success(session: Session, task: Task, result: dict) -> None:
    """Mark a task as successfully completed."""
    task.status = TaskStatus.SUCCESS
    task.result = result
    task.error_message = None
    task.lease_expires_at = None
    task.updated_at = _now()
    session.commit()
    logger.info("Task %s completed successfully.", task.id)


def handle_retry_or_fail(session: Session, task: Task, error: Exception) -> None:
    """Increment retry count; re-queue if retries remain, else fail."""
    task.retry_count += 1
    task.error_message = f"{type(error).__name__}: {error}\n{traceback.format_exc()}"
    task.worker_id = None
    task.lease_expires_at = None
    task.updated_at = _now()

    if task.retry_count < task.max_retries:
        delay = _backoff_delay(task.retry_count)
        task.status = TaskStatus.PENDING
        task.next_run_at = _now() + timedelta(seconds=delay)
        session.commit()
        logger.warning(
            "Task %s failed (attempt %d/%d). Retrying in %.0fs.",
            task.id,
            task.retry_count,
            task.max_retries,
            delay,
        )
    else:
        task.status = TaskStatus.FAILED
        session.commit()
        logger.error(
            "Task %s permanently failed after %d attempts.",
            task.id,
            task.retry_count,
        )


# ---------------------------------------------------------------------------
# Lease renewal (for long-running tasks)
# ---------------------------------------------------------------------------

def renew_lease(session: Session, task: Task) -> None:
    """Extend the lease so other workers don't reclaim this task."""
    task.lease_expires_at = _now() + timedelta(seconds=settings.LEASE_DURATION_SECONDS)
    task.updated_at = _now()
    session.commit()


# ---------------------------------------------------------------------------
# Main worker loop
# ---------------------------------------------------------------------------

class WorkerLoop:
    """Encapsulates the poll → claim → execute → report cycle."""

    def __init__(self, worker_id: str | None = None):
        self.worker_id = worker_id or _worker_id()
        self._running = True

        # Graceful shutdown on SIGINT / SIGTERM
        signal.signal(signal.SIGINT, self._shutdown)
        signal.signal(signal.SIGTERM, self._shutdown)

    def _shutdown(self, signum, frame):
        logger.info("Worker %s received signal %s — shutting down.", self.worker_id, signum)
        self._running = False

    def run(self) -> None:
        """Start the infinite poll loop."""
        logger.info("Worker %s starting.", self.worker_id)

        while self._running:
            session: Session = SessionLocal()
            try:
                task = claim_task(session, self.worker_id)
                if task is None:
                    session.close()
                    time.sleep(settings.POLL_INTERVAL_SECONDS)
                    continue

                logger.info(
                    "Worker %s claimed task %s [%s].",
                    self.worker_id,
                    task.id,
                    task.task_type,
                )

                try:
                    result = execute_task(task)
                    mark_success(session, task, result)
                except Exception as exc:
                    handle_retry_or_fail(session, task, exc)

            except Exception:
                logger.exception("Worker %s encountered an unexpected error.", self.worker_id)
                session.rollback()
                time.sleep(settings.POLL_INTERVAL_SECONDS)
            finally:
                session.close()

        logger.info("Worker %s stopped.", self.worker_id)
