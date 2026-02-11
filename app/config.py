"""
Application configuration via environment variables with sensible defaults.
"""

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """All tuneable knobs live here. Override via env vars or a .env file."""

    # ── Database ────────────────────────────────────────────────────────
    # Default: local SQLite file.  Set to a PostgreSQL URL for production.
    DATABASE_URL: str = "sqlite:///./task_orchestrator.db"

    # ── Worker ──────────────────────────────────────────────────────────
    LEASE_DURATION_SECONDS: int = 30
    POLL_INTERVAL_SECONDS: float = 1.0
    WORKER_COUNT: int = 2

    # ── Tasks ───────────────────────────────────────────────────────────
    DEFAULT_MAX_RETRIES: int = 3

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
