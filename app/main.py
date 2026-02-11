"""
FastAPI application entry-point.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.database import init_db
from app.routes import router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: create tables.  Shutdown: nothing special needed."""
    init_db()
    yield


app = FastAPI(
    title="Task Orchestrator",
    description="Reliable single-machine task orchestration engine with lease-based claiming and exponential backoff retries.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(router)
