"""
SQLAlchemy ORM model for the tasks table — the single source of truth.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.types import TypeDecorator, CHAR
from sqlalchemy.orm import DeclarativeBase
import json
from sqlalchemy.types import TEXT as SA_TEXT


# ---------------------------------------------------------------------------
# Custom UUID type that works on both PostgreSQL and SQLite
# ---------------------------------------------------------------------------
class GUID(TypeDecorator):
    """Platform-independent UUID type.
    Uses PostgreSQL's native UUID when available, otherwise stores as CHAR(36).
    """

    impl = CHAR(36)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            if isinstance(value, uuid.UUID):
                return str(value)
            return str(uuid.UUID(value))
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            return uuid.UUID(value)
        return value


# ---------------------------------------------------------------------------
# Custom JSON type that works on both PostgreSQL and SQLite
# ---------------------------------------------------------------------------
class JSONType(TypeDecorator):
    """Stores JSON as TEXT on SQLite, uses native JSON on PostgreSQL."""

    impl = SA_TEXT
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None:
            return json.dumps(value)
        return value

    def process_result_value(self, value, dialect):
        if value is not None:
            if isinstance(value, str):
                return json.loads(value)
            return value
        return value


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------
class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Task status constants
# ---------------------------------------------------------------------------
class TaskStatus:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


# ---------------------------------------------------------------------------
# Task model
# ---------------------------------------------------------------------------
class Task(Base):
    """Represents a single unit of work tracked by the orchestrator."""

    __tablename__ = "tasks"

    id = Column(GUID, primary_key=True, default=uuid.uuid4)
    task_type = Column(String(64), nullable=False, index=True)
    payload = Column(JSONType, nullable=False, default=dict)
    status = Column(
        String(16), nullable=False, default=TaskStatus.PENDING, index=True
    )
    retry_count = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=3)
    next_run_at = Column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    worker_id = Column(String(128), nullable=True)
    result = Column(JSONType, nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def __repr__(self) -> str:
        return (
            f"<Task id={self.id} type={self.task_type} "
            f"status={self.status} retries={self.retry_count}/{self.max_retries}>"
        )
