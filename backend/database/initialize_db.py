
"""
FIRST-TIME SETUP ONLY: create the PostgreSQL tables.

Runs schema.sql and then add_source_ids.sql. Both use IF NOT EXISTS, so they
never drop or truncate anything, but by default this script refuses to run
when the schema already exists, so an initialised database is not touched.

Usage:
    python backend/database/initialize_db.py           # empty database only
    python backend/database/initialize_db.py --force   # re-apply idempotent DDL
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import inspect, text

from backend.database.postgresql import engine, safe_target

SQL_DIR = Path(__file__).parent
SCHEMA_FILES = [SQL_DIR / "schema.sql", SQL_DIR / "add_source_ids.sql"]

EXPECTED_TABLES = {
    "vehicle_type", "vehicle", "component", "maintenance_record",
    "failure_record", "dataset", "ml_model", "prediction", "recommendation",
}


def existing_tables():
    return set(inspect(engine).get_table_names()) & EXPECTED_TABLES


def initialize_database(force: bool = False) -> int:
    print(f"Target: {safe_target()}")

    present = existing_tables()
    if present and not force:
        print(
            f"Database already contains {len(present)} project table(s): "
            f"{sorted(present)}.\nNothing was changed. This script is for "
            "first-time setup; use --force only to re-apply the idempotent "
            "CREATE ... IF NOT EXISTS statements."
        )
        return 0

    for sql_file in SCHEMA_FILES:
        print(f"Applying {sql_file.name}...")
        with engine.begin() as connection:
            connection.execute(text(sql_file.read_text()))

    print("PostgreSQL schema is ready:", sorted(existing_tables()))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--force", action="store_true", help="apply even if tables already exist")
    sys.exit(initialize_database(force=parser.parse_args().force))
