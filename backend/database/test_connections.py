
"""
Read-only connectivity check for both databases.

PostgreSQL: `SELECT 1`. MongoDB: `ping`. Uses the same configuration as the
backend and never prints passwords or full connection strings.

Usage (from any directory):
    python backend/database/test_connections.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.config import ConfigurationError  # noqa: E402


def main() -> int:
    all_ok = True

    try:
        from backend.database.postgresql import check_postgres
        ok, message = check_postgres()
    except ConfigurationError as error:
        ok, message = False, f"PostgreSQL configuration error: {error}"
    print(("[OK  ] " if ok else "[FAIL] ") + message)
    all_ok &= ok

    try:
        from backend.database.mongodb import check_mongodb
        ok, message = check_mongodb()
    except ConfigurationError as error:
        ok, message = False, f"MongoDB configuration error: {error}"
    print(("[OK  ] " if ok else "[FAIL] ") + message)
    all_ok &= ok

    if not all_ok:
        print(
            "\nIf a database is unavailable, start the existing containers with "
            "`docker compose up -d` (this does not reset any data) and retry."
        )
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
