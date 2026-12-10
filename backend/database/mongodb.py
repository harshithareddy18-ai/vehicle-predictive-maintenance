
"""MongoDB client.

Configuration comes from backend/config.py: MONGO_URL (or the alias
MONGO_URI), MONGO_DATABASE (default "vehicle_telemetry") and
MONGO_TIMEOUT_MS (default 5000). MongoClient connects lazily, so importing
this module does not require MongoDB to be running.
"""

import logging
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from backend.config import ConfigurationError, get_mongo_settings, mask_url

logger = logging.getLogger(__name__)

_settings = get_mongo_settings()

MONGO_DATABASE = _settings.database
MONGO_TIMEOUT_MS = _settings.timeout_ms

client = MongoClient(
    _settings.uri,
    serverSelectionTimeoutMS=MONGO_TIMEOUT_MS,
    connectTimeoutMS=MONGO_TIMEOUT_MS,
)

db = client[MONGO_DATABASE]


def safe_target() -> str:
    return f"{mask_url(_settings.uri)} (database: {MONGO_DATABASE})"


def check_mongodb() -> tuple[bool, str]:
    """Run `ping`. Returns (ok, message)."""
    try:
        db.command("ping")
        return True, f"MongoDB reachable at {safe_target()}"
    except PyMongoError as error:
        logger.warning("MongoDB check failed: %s", type(error).__name__)
        return False, f"MongoDB unavailable at {safe_target()} ({type(error).__name__})"


def get_mongo_db():
    """FastAPI dependency returning the telemetry database (overridable in tests)."""
    return db


def test_mongodb():
    ok, message = check_mongodb()
    print(message)
    return ok


__all__ = [
    "ConfigurationError",
    "MONGO_DATABASE",
    "check_mongodb",
    "client",
    "db",
    "get_mongo_db",
    "safe_target",
]


if __name__ == "__main__":
    sys.exit(0 if test_mongodb() else 1)
