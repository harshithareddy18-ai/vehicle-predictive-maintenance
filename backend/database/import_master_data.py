
"""
FIRST-TIME SETUP: import datasets/master_data/*.csv into PostgreSQL.

Rows are upserted by their source IDs. Because re-running would overwrite
database rows with the CSV values, the script refuses to run when the
vehicle table already has data unless --force is given.

Usage:
    python backend/database/import_master_data.py [--force]
"""

import argparse
import csv
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import text

from backend.database.postgresql import engine, safe_target


# Project root: vehicle-predictive-maintenance/
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MASTER_DATA = PROJECT_ROOT / "datasets" / "master_data"


def read_csv(filename):
    file_path = MASTER_DATA / filename

    if not file_path.exists():
        raise FileNotFoundError(f"CSV file not found: {file_path}")

    if file_path.stat().st_size == 0:
        raise ValueError(
            f"CSV file is empty (0 bytes): {file_path}. Restore it from your "
            "backup before importing."
        )

    with file_path.open("r", newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def required(row, column):
    value = row.get(column, "").strip()

    if not value:
        raise ValueError(f"Missing required value for '{column}': {row}")

    return value


def import_vehicle_types(connection):
    rows = read_csv("vehicle_types.csv")

    for row in rows:
        source_id = required(row, "vehicle_type_id")

        connection.execute(
            text("""
                INSERT INTO vehicle_type
                    (name, description, source_vehicle_type_id)
                VALUES
                    (:name, :description, :source_id)
                ON CONFLICT (source_vehicle_type_id)
                DO UPDATE SET
                    name = EXCLUDED.name,
                    description = EXCLUDED.description
            """),
            {
                "name": required(row, "name"),
                "description": row.get("description", "").strip(),
                "source_id": source_id,
            },
        )

    print(f"Vehicle types imported: {len(rows)}")


def import_vehicles(connection):
    rows = read_csv("vehicles.csv")

    for row in rows:
        source_id = required(row, "vehicle_id")
        type_source_id = required(row, "vehicle_type_id")

        vehicle_type_id = connection.execute(
            text("""
                SELECT vehicle_type_id
                FROM vehicle_type
                WHERE source_vehicle_type_id = :source_id
            """),
            {"source_id": type_source_id},
        ).scalar_one_or_none()

        if vehicle_type_id is None:
            raise ValueError(
                f"Vehicle type '{type_source_id}' not found "
                f"for vehicle '{source_id}'"
            )

        year = row.get("manufacturing_year", "").strip()

        connection.execute(
            text("""
                INSERT INTO vehicle (
                    registration_no,
                    make,
                    model_name,
                    manufacturing_year,
                    vehicle_type_id,
                    source_vehicle_id
                )
                VALUES (
                    :registration_no,
                    :make,
                    :model_name,
                    :year,
                    :vehicle_type_id,
                    :source_id
                )
                ON CONFLICT (source_vehicle_id)
                DO UPDATE SET
                    registration_no = EXCLUDED.registration_no,
                    make = EXCLUDED.make,
                    model_name = EXCLUDED.model_name,
                    manufacturing_year = EXCLUDED.manufacturing_year,
                    vehicle_type_id = EXCLUDED.vehicle_type_id
            """),
            {
                "registration_no": required(row, "registration_no"),
                "make": row.get("make", "").strip(),
                "model_name": row.get("model_name", "").strip(),
                "year": int(year) if year else None,
                "vehicle_type_id": vehicle_type_id,
                "source_id": source_id,
            },
        )

    print(f"Vehicles imported: {len(rows)}")


def import_components(connection):
    rows = read_csv("components.csv")

    for row in rows:
        source_id = required(row, "component_id")
        vehicle_source_id = required(row, "vehicle_id")

        vehicle_id = connection.execute(
            text("""
                SELECT vehicle_id
                FROM vehicle
                WHERE source_vehicle_id = :source_id
            """),
            {"source_id": vehicle_source_id},
        ).scalar_one_or_none()

        if vehicle_id is None:
            raise ValueError(
                f"Vehicle '{vehicle_source_id}' not found "
                f"for component '{source_id}'"
            )

        installation_date = row.get("installation_date", "").strip()

        connection.execute(
            text("""
                INSERT INTO component (
                    component_name,
                    installation_date,
                    status,
                    vehicle_id,
                    source_component_id
                )
                VALUES (
                    :component_name,
                    :installation_date,
                    :status,
                    :vehicle_id,
                    :source_id
                )
                ON CONFLICT (source_component_id)
                DO UPDATE SET
                    component_name = EXCLUDED.component_name,
                    installation_date = EXCLUDED.installation_date,
                    status = EXCLUDED.status,
                    vehicle_id = EXCLUDED.vehicle_id
            """),
            {
                "component_name": required(row, "component_name"),
                "installation_date": (
                    date.fromisoformat(installation_date)
                    if installation_date else None
                ),
                "status": row.get("status", "Active").strip() or "Active",
                "vehicle_id": vehicle_id,
                "source_id": source_id,
            },
        )

    print(f"Components imported: {len(rows)}")


def import_maintenance_records(connection):
    rows = read_csv("maintenance_records.csv")

    for row in rows:
        source_id = required(row, "maintenance_id")
        vehicle_source_id = required(row, "vehicle_id")
        component_source_id = required(row, "component_id")

        vehicle_id = connection.execute(
            text("""
                SELECT vehicle_id FROM vehicle
                WHERE source_vehicle_id = :source_id
            """),
            {"source_id": vehicle_source_id},
        ).scalar_one_or_none()

        component_id = connection.execute(
            text("""
                SELECT component_id FROM component
                WHERE source_component_id = :source_id
            """),
            {"source_id": component_source_id},
        ).scalar_one_or_none()

        if vehicle_id is None or component_id is None:
            raise ValueError(
                f"Missing vehicle/component for maintenance record '{source_id}'"
            )

        if not connection.execute(
            text("""
                SELECT 1 FROM component
                WHERE component_id = :component_id
                  AND vehicle_id = :vehicle_id
            """),
            {"component_id": component_id, "vehicle_id": vehicle_id},
        ).first():
            raise ValueError(
                f"Component '{component_source_id}' does not belong "
                f"to vehicle '{vehicle_source_id}'"
            )

        maintenance_date = datetime.fromisoformat(
            required(row, "maintenance_date")
        )

        connection.execute(
            text("""
                INSERT INTO maintenance_record (
                    vehicle_id,
                    component_id,
                    maintenance_date,
                    maintenance_type,
                    description,
                    status,
                    source_maintenance_id
                )
                VALUES (
                    :vehicle_id,
                    :component_id,
                    :maintenance_date,
                    :maintenance_type,
                    :description,
                    :status,
                    :source_id
                )
                ON CONFLICT (source_maintenance_id)
                DO UPDATE SET
                    vehicle_id = EXCLUDED.vehicle_id,
                    component_id = EXCLUDED.component_id,
                    maintenance_date = EXCLUDED.maintenance_date,
                    maintenance_type = EXCLUDED.maintenance_type,
                    description = EXCLUDED.description,
                    status = EXCLUDED.status
            """),
            {
                "vehicle_id": vehicle_id,
                "component_id": component_id,
                "maintenance_date": maintenance_date,
                "maintenance_type": row.get("maintenance_type", "").strip(),
                "description": row.get("description", "").strip(),
                "status": row.get("status", "").strip(),
                "source_id": source_id,
            },
        )

    print(f"Maintenance records imported: {len(rows)}")


def import_failure_records(connection):
    rows = read_csv("failure_records.csv")

    for row in rows:
        source_id = required(row, "failure_id")
        vehicle_source_id = required(row, "vehicle_id")
        component_source_id = required(row, "component_id")

        vehicle_id = connection.execute(
            text("""
                SELECT vehicle_id FROM vehicle
                WHERE source_vehicle_id = :source_id
            """),
            {"source_id": vehicle_source_id},
        ).scalar_one_or_none()

        component_id = connection.execute(
            text("""
                SELECT component_id FROM component
                WHERE source_component_id = :source_id
            """),
            {"source_id": component_source_id},
        ).scalar_one_or_none()

        if vehicle_id is None or component_id is None:
            raise ValueError(
                f"Missing vehicle/component for failure record '{source_id}'"
            )

        if not connection.execute(
            text("""
                SELECT 1 FROM component
                WHERE component_id = :component_id
                  AND vehicle_id = :vehicle_id
            """),
            {"component_id": component_id, "vehicle_id": vehicle_id},
        ).first():
            raise ValueError(
                f"Component '{component_source_id}' does not belong "
                f"to vehicle '{vehicle_source_id}'"
            )

        failure_timestamp = datetime.fromisoformat(
            required(row, "failure_timestamp")
        )

        connection.execute(
            text("""
                INSERT INTO failure_record (
                    vehicle_id,
                    component_id,
                    failure_timestamp,
                    failure_type,
                    source,
                    severity,
                    source_failure_id
                )
                VALUES (
                    :vehicle_id,
                    :component_id,
                    :failure_timestamp,
                    :failure_type,
                    :source,
                    :severity,
                    :source_id
                )
                ON CONFLICT (source_failure_id)
                DO UPDATE SET
                    vehicle_id = EXCLUDED.vehicle_id,
                    component_id = EXCLUDED.component_id,
                    failure_timestamp = EXCLUDED.failure_timestamp,
                    failure_type = EXCLUDED.failure_type,
                    source = EXCLUDED.source,
                    severity = EXCLUDED.severity
            """),
            {
                "vehicle_id": vehicle_id,
                "component_id": component_id,
                "failure_timestamp": failure_timestamp,
                "failure_type": row.get("failure_type", "").strip(),
                "source": row.get("source", "").strip(),
                "severity": row.get("severity", "").strip(),
                "source_id": source_id,
            },
        )

    print(f"Failure records imported: {len(rows)}")


def main(force=False):
    print(f"Target: {safe_target()}")

    with engine.connect() as connection:
        existing = connection.execute(text("SELECT COUNT(*) FROM vehicle")).scalar()

    if existing and not force:
        print(
            f"The vehicle table already contains {existing} rows. Nothing was "
            "imported. Use --force to upsert the CSV master data again "
            "(existing rows with the same source IDs will be updated)."
        )
        return

    print("Starting master-data import...")

    # A single transaction ensures all-or-nothing import.
    with engine.begin() as connection:
        import_vehicle_types(connection)
        import_vehicles(connection)
        import_components(connection)
        import_maintenance_records(connection)
        import_failure_records(connection)

    print("\nMaster-data import completed successfully!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import master data CSVs into PostgreSQL.")
    parser.add_argument("--force", action="store_true", help="import even if data already exists")
    main(force=parser.parse_args().force)
