"""
Apply the additive SQL migrations in backend/database/migrations/ in order.

* DRY RUN by default: lists applied and pending migrations, changes nothing.
* --apply: runs each pending migration in its own transaction, together with
  its row in schema_migrations, under a PostgreSQL advisory lock, so a
  migration is either fully applied or not at all.
* Migrations are additive and idempotent (IF NOT EXISTS); applied files are
  checksummed and a changed file is reported instead of being re-run.

Usage (from any directory):
    python backend/database/migrate.py            # show status only
    python backend/database/migrate.py --apply    # apply pending migrations

Take a backup first when targeting a database with real data, e.g.
    docker exec vehicle_postgres pg_dump -U <postgres-user> -d vehicle_db -Fc > backups/vehicle_db.dump
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Engine  # noqa: E402

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
LOCK_KEY = 815_224_001  # arbitrary constant for pg_advisory_xact_lock

BOOKKEEPING = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version VARCHAR(100) PRIMARY KEY,
    checksum CHAR(64) NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
)
"""


def migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql"))


def checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def applied_migrations(engine: Engine) -> dict[str, str]:
    with engine.connect() as connection:
        exists = connection.execute(text("SELECT to_regclass('public.schema_migrations')")).scalar()
        if not exists:
            return {}
        rows = connection.execute(text("SELECT version, checksum FROM schema_migrations")).all()
    return {version: digest.strip() for version, digest in rows}


def status(engine: Engine) -> list[dict]:
    applied = applied_migrations(engine)
    report = []
    for path in migration_files():
        version = path.stem
        digest = checksum(path)
        if version not in applied:
            state = "pending"
        elif applied[version] != digest:
            state = "CHANGED SINCE APPLIED"
        else:
            state = "applied"
        report.append({"version": version, "state": state, "path": path})
    return report


def apply_migrations(engine: Engine) -> list[str]:
    """Apply every pending migration. Returns the versions applied."""
    done = []
    for entry in status(engine):
        if entry["state"] == "CHANGED SINCE APPLIED":
            raise RuntimeError(
                f"Migration {entry['version']} was modified after it was applied; "
                "create a new migration instead of editing an applied one."
            )
        if entry["state"] != "pending":
            continue
        sql = entry["path"].read_text(encoding="utf-8")
        with engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LOCK_KEY})
            connection.exec_driver_sql(BOOKKEEPING)
            already = connection.execute(
                text("SELECT 1 FROM schema_migrations WHERE version = :v"), {"v": entry["version"]}
            ).first()
            if already:
                continue  # applied concurrently by another process
            connection.exec_driver_sql(sql)
            connection.execute(
                text("INSERT INTO schema_migrations (version, checksum) VALUES (:v, :c)"),
                {"v": entry["version"], "c": checksum(entry["path"])},
            )
        done.append(entry["version"])
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply additive database migrations.")
    parser.add_argument("--apply", action="store_true", help="apply pending migrations (default: dry run)")
    args = parser.parse_args()

    from backend.database.postgresql import engine, safe_target

    print(f"Target: {safe_target()}")
    report = status(engine)
    for entry in report:
        print(f"  {entry['version']:<28} {entry['state']}")
    pending = [e for e in report if e["state"] == "pending"]

    if not args.apply:
        print(f"\nDry run: {len(pending)} pending migration(s). Nothing was changed. Use --apply to apply.")
        return 0

    applied = apply_migrations(engine)
    print(f"\nApplied {len(applied)} migration(s): {', '.join(applied) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
