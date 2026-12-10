"""
Shared test setup.

Default (unit) mode: the real .env is NOT loaded. Both databases point at an
unreachable local port, so no test can read or modify real data, and tests
are deterministic whether or not Docker is running.

Integration mode (VPM_INTEGRATION=1): the real .env is used and read-only
checks run against the live databases (SELECT / EXPLAIN / ping only).

Platform mode (VPM_PLATFORM_TEST=1): the role-based platform tests
(tests/test_platform_*.py) write to DISPOSABLE databases given by
VPM_TEST_POSTGRES_URL and VPM_TEST_MONGO_URL. A guard refuses anything that
does not look like a throwaway local test database. Run them with
scripts/run_platform_tests.sh.
"""

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

INTEGRATION = os.getenv("VPM_INTEGRATION") == "1"
PLATFORM = os.getenv("VPM_PLATFORM_TEST") == "1"
PROTECTED_PORTS = {"5432", "27017", "27018"}  # the project's real database ports


def _guard_disposable(url: str, kind: str) -> None:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    host, port = parts.hostname or "", str(parts.port or "")
    name = parts.path.strip("/")
    if host not in ("127.0.0.1", "localhost") or port in PROTECTED_PORTS or not port:
        raise SystemExit(f"Refusing platform tests: {kind} must be a local disposable "
                         f"database on a non-default port.")
    if kind == "PostgreSQL" and "test" not in name:
        raise SystemExit("Refusing platform tests: the PostgreSQL database name must contain 'test'.")


if INTEGRATION and PLATFORM:
    raise SystemExit("Use either VPM_INTEGRATION=1 or VPM_PLATFORM_TEST=1, not both.")

if PLATFORM:
    _pg = os.environ.get("VPM_TEST_POSTGRES_URL", "")
    _mongo = os.environ.get("VPM_TEST_MONGO_URL", "")
    if not _pg or not _mongo:
        raise SystemExit("Platform tests need VPM_TEST_POSTGRES_URL and VPM_TEST_MONGO_URL.")
    _guard_disposable(_pg, "PostgreSQL")
    _guard_disposable(_mongo, "MongoDB")
    os.environ["VPM_ENV_FILE"] = str(PROJECT_ROOT / "tests" / "__no_env_file__")
    os.environ["POSTGRES_URL"] = _pg
    os.environ["MONGO_URL"] = _mongo
    os.environ["MONGO_DATABASE"] = "vehicle_telemetry_platform_test"
    os.environ["MONGO_TIMEOUT_MS"] = "3000"
elif not INTEGRATION:
    # Must happen before any backend module is imported.
    os.environ["VPM_ENV_FILE"] = str(PROJECT_ROOT / "tests" / "__no_env_file__")
    os.environ["POSTGRES_URL"] = "postgresql+psycopg://test_user:test_pass@127.0.0.1:1/test_db"
    os.environ["POSTGRES_CONNECT_TIMEOUT"] = "1"
    os.environ["MONGO_URL"] = "mongodb://127.0.0.1:1/"
    os.environ["MONGO_DATABASE"] = "vehicle_telemetry_test"
    os.environ["MONGO_TIMEOUT_MS"] = "300"

import pytest  # noqa: E402

MODEL_DIR = PROJECT_ROOT / "ml_models" / "saved_models"
EXPECTED_MODELS = [
    f"{domain}_{model_type}.joblib"
    for domain in ("aircraft", "truck", "ev")
    for model_type in ("random_forest", "xgboost")
]

CONFIG_VARS = [
    "POSTGRES_URL", "POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB",
    "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_CONNECT_TIMEOUT",
    "MONGO_URL", "MONGO_URI", "MONGO_DATABASE", "MONGO_TIMEOUT_MS",
]


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Remove all DB config vars and point VPM_ENV_FILE at an empty temp file."""
    for name in CONFIG_VARS:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("")
    monkeypatch.setenv("VPM_ENV_FILE", str(env_file))
    return env_file


def require_model(name):
    path = MODEL_DIR / name
    if not path.is_file():
        pytest.skip(f"Model artifact not available: {path} (restore it from backup)")
    return path


def pytest_collection_modifyitems(config, items):
    """In platform mode run only the platform suites (others assume other databases)."""
    if not PLATFORM:
        return
    skip = pytest.mark.skip(reason="platform mode runs only tests/test_platform_*.py")
    for item in items:
        if not Path(str(item.fspath)).name.startswith("test_platform_"):
            item.add_marker(skip)
