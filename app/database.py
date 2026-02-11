"""
Database engine, session factory, and initialisation helpers.
Supports both SQLite (local dev) and PostgreSQL (production).
"""

from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from app.config import settings
from app.models import Base


def _build_engine():
    """Create the SQLAlchemy engine from the configured DATABASE_URL."""
    connect_args = {}
    if settings.DATABASE_URL.startswith("sqlite"):
        # SQLite needs this for multi-threaded access
        connect_args["check_same_thread"] = False

    engine = create_engine(
        settings.DATABASE_URL,
        connect_args=connect_args,
        pool_pre_ping=True,
    )

    # Enable WAL mode for SQLite (better concurrent read/write)
    if settings.DATABASE_URL.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_conn, _connection_record):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=5000;")
            cursor.close()

    return engine


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def init_db() -> None:
    """Create all tables if they don't exist yet."""
    Base.metadata.create_all(bind=engine)


@contextmanager
def get_db_session():
    """Context-manager that yields a session and handles commit/rollback."""
    session: Session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db():
    """FastAPI dependency — yields a session per request."""
    session: Session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
