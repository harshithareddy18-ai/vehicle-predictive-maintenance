
"""PostgreSQL engine and session factory.

Configuration comes from backend/config.py (POSTGRES_URL or the individual
POSTGRES_* variables in the project-root .env). Creating the engine does not
open a connection; connections are opened lazily and checked with
pool_pre_ping before use.
"""

import logging
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    # Allows `python backend/database/<script>.py` from any directory.
    sys.path.insert(0, str(_PROJECT_ROOT))

from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from backend.config import (
    ConfigurationError,
    get_postgres_connect_timeout,
    get_postgres_url,
    mask_url,
)

logger = logging.getLogger(__name__)

DATABASE_URL = get_postgres_url()

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
    pool_recycle=1800,
    connect_args={
        "connect_timeout": get_postgres_connect_timeout(),
        # All application timestamps are UTC; this makes TIMESTAMP and
        # TIMESTAMPTZ columns behave the same regardless of server settings.
        "options": "-c timezone=UTC",
    },
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine
)


def get_db():
    """FastAPI dependency: yields a session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def safe_target() -> str:
    """Connection target without credentials, for messages and logs."""
    return mask_url(engine.url.render_as_string(hide_password=True))


def describe_db_error(error: Exception) -> str:
    """Short, credential-free description of a database error."""
    original = getattr(error, "orig", None) or error
    first_line = str(original).strip().splitlines()[0] if str(original).strip() else ""
    return f"{type(original).__name__}: {first_line}"[:300]


def check_postgres() -> tuple[bool, str]:
    """Run a read-only `SELECT 1`. Returns (ok, message)."""
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True, f"PostgreSQL reachable at {safe_target()}"
    except SQLAlchemyError as error:
        logger.warning("PostgreSQL check failed: %s", describe_db_error(error))
        return False, f"PostgreSQL unavailable at {safe_target()} ({describe_db_error(error)})"


def test_postgres():
    ok, message = check_postgres()
    print(message)
    if ok:
        with engine.connect() as connection:
            print("Server version:", connection.execute(text("SHOW server_version")).scalar())
    return ok


__all__ = [
    "ConfigurationError",
    "DATABASE_URL",
    "SessionLocal",
    "check_postgres",
    "describe_db_error",
    "engine",
    "get_db",
    "safe_target",
]


if __name__ == "__main__":
    sys.exit(0 if test_postgres() else 1)
