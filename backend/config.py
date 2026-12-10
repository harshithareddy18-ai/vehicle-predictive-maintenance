"""
Central configuration for the Vehicle Predictive Maintenance System.

* Loads the project-root ``.env`` by absolute path, so the backend, dashboard
  and scripts behave the same no matter which directory they are launched from.
* Builds the PostgreSQL URL from ``POSTGRES_URL`` or from the individual
  ``POSTGRES_*`` variables (credentials are URL-encoded).
* Resolves the MongoDB URI from ``MONGO_URL`` or its alias ``MONGO_URI``.
* Never prints or logs passwords / full connection strings: use
  :func:`mask_url` whenever a connection target must be shown.

Environment variables already set in the process take precedence over values
in ``.env``. Set ``VPM_ENV_FILE`` to load a different file (used by tests).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from sqlalchemy.engine import make_url


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"

DEFAULT_MONGO_DATABASE = "vehicle_telemetry"
DEFAULT_MONGO_TIMEOUT_MS = 5000
DEFAULT_POSTGRES_CONNECT_TIMEOUT_S = 5


class ConfigurationError(RuntimeError):
    """Raised when required configuration is missing or invalid.

    Messages name the missing variables only; they never contain secrets.
    """


def env_file_path() -> Path:
    override = os.getenv("VPM_ENV_FILE")
    return Path(override).expanduser().resolve() if override else DEFAULT_ENV_FILE


def load_environment() -> Path:
    """Load the project ``.env`` (if present) without overriding real env vars."""
    path = env_file_path()
    if path.is_file():
        load_dotenv(dotenv_path=path, override=False)
    return path


def _get(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


# --------------------------------------------------
# POSTGRESQL
# --------------------------------------------------

POSTGRES_PART_VARS = (
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "POSTGRES_DB",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
)


def build_postgres_url(
    host: str,
    port: str | int,
    database: str,
    user: str,
    password: str,
    driver: str = "postgresql+psycopg",
) -> str:
    """Build a SQLAlchemy URL with safely URL-encoded credentials."""
    try:
        port_number = int(port)
    except (TypeError, ValueError):
        raise ConfigurationError(
            "POSTGRES_PORT must be an integer."
        ) from None

    return (
        f"{driver}://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{port_number}/{quote(database, safe='')}"
    )


def get_postgres_url() -> str:
    """Return the PostgreSQL URL.

    ``POSTGRES_URL`` wins if set; otherwise the URL is built from the
    individual ``POSTGRES_*`` variables. A bare ``postgresql://`` URL is
    upgraded to the psycopg 3 driver that the project installs.
    """
    load_environment()

    url = _get("POSTGRES_URL")
    if url:
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://"):
            url = "postgresql+psycopg://" + url[len("postgresql://"):]
        try:
            make_url(url)
        except Exception:
            raise ConfigurationError(
                "POSTGRES_URL is set but is not a valid database URL."
            ) from None
        return url

    values = {name: _get(name) for name in POSTGRES_PART_VARS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigurationError(
            "PostgreSQL is not configured. Set POSTGRES_URL, or all of "
            f"{', '.join(POSTGRES_PART_VARS)} in {env_file_path()} "
            f"(missing: {', '.join(missing)}). See .env.example."
        )

    return build_postgres_url(
        host=values["POSTGRES_HOST"],
        port=values["POSTGRES_PORT"],
        database=values["POSTGRES_DB"],
        user=values["POSTGRES_USER"],
        password=values["POSTGRES_PASSWORD"],
    )


def get_postgres_connect_timeout() -> int:
    raw = _get("POSTGRES_CONNECT_TIMEOUT")
    try:
        return int(raw) if raw else DEFAULT_POSTGRES_CONNECT_TIMEOUT_S
    except ValueError:
        raise ConfigurationError(
            "POSTGRES_CONNECT_TIMEOUT must be an integer number of seconds."
        ) from None


# --------------------------------------------------
# MONGODB
# --------------------------------------------------

@dataclass(frozen=True)
class MongoSettings:
    uri: str
    database: str
    timeout_ms: int

    def __repr__(self) -> str:  # never leak the URI in logs/tracebacks
        return (
            f"MongoSettings(uri={mask_url(self.uri)!r}, "
            f"database={self.database!r}, timeout_ms={self.timeout_ms})"
        )


def get_mongo_settings() -> MongoSettings:
    """Return MongoDB settings. ``MONGO_URL`` wins; ``MONGO_URI`` is an alias."""
    load_environment()

    uri = _get("MONGO_URL") or _get("MONGO_URI")
    if not uri:
        raise ConfigurationError(
            "MongoDB is not configured. Set MONGO_URL (or MONGO_URI) in "
            f"{env_file_path()}. See .env.example."
        )

    raw_timeout = _get("MONGO_TIMEOUT_MS")
    try:
        timeout_ms = int(raw_timeout) if raw_timeout else DEFAULT_MONGO_TIMEOUT_MS
    except ValueError:
        raise ConfigurationError(
            "MONGO_TIMEOUT_MS must be an integer number of milliseconds."
        ) from None

    return MongoSettings(
        uri=uri,
        database=_get("MONGO_DATABASE") or DEFAULT_MONGO_DATABASE,
        timeout_ms=timeout_ms,
    )


# --------------------------------------------------
# SAFE DISPLAY
# --------------------------------------------------

def mask_url(url: str | None) -> str:
    """Return ``scheme://host:port/db`` with user and password removed."""
    if not url:
        return "<not set>"
    try:
        scheme, rest = url.split("://", 1)
    except ValueError:
        return "<invalid url>"
    netloc, _, path = rest.partition("/")
    host_part = netloc.rsplit("@", 1)[-1]
    database = path.split("?", 1)[0]
    return f"{scheme}://{host_part}/{database}" if database else f"{scheme}://{host_part}"
