"""
Pydantic schemas for request / response serialisation.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ── Requests ────────────────────────────────────────────────────────────────
class TaskCreate(BaseModel):
    """POST /tasks body."""

    task_type: str = Field(..., examples=["sleep_task"])
    payload: dict[str, Any] = Field(default_factory=dict, examples=[{"duration": 5}])
    max_retries: int = Field(default=3, ge=0, le=20)


# ── Responses ───────────────────────────────────────────────────────────────
class TaskResponse(BaseModel):
    """Serialised task returned by the API."""

    id: uuid.UUID
    task_type: str
    payload: dict[str, Any]
    status: str
    retry_count: int
    max_retries: int
    next_run_at: Optional[datetime] = None
    lease_expires_at: Optional[datetime] = None
    worker_id: Optional[str] = None
    result: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class HealthResponse(BaseModel):
    status: str = "ok"
    version: str = "0.1.0"
