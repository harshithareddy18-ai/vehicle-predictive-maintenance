
"""
FIRST-TIME SETUP: import the telemetry CSVs into MongoDB (telemetry_records).

Documents are upserted by record_id, after checking every vehicle/component
ID against PostgreSQL. The script refuses to run when the collection already
has documents unless --force is given.

Usage:
    python backend/database/import_telemetry.py [--force]
"""

import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pymongo import UpdateOne
from sqlalchemy import text

from backend.database.mongodb import db, safe_target as mongo_target
from backend.database.postgresql import engine


PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATASETS = [
    ("aircraft", "aircraft_telemetry_synthetic.csv"),
    ("truck", "truck_telemetry_synthetic.csv"),
    ("ev", "ev_telemetry_synthetic.csv"),
]

COLLECTION_NAME = "telemetry_records"
BATCH_SIZE = 500

collection = db[COLLECTION_NAME]


def get_valid_source_ids():
    """Load valid vehicle and component IDs from PostgreSQL."""

    with engine.connect() as connection:
        vehicle_ids = set(
            connection.execute(
                text("SELECT source_vehicle_id FROM vehicle")
            ).scalars().all()
        )

        component_ids = set(
            connection.execute(
                text("SELECT source_component_id FROM component")
            ).scalars().all()
        )

    return vehicle_ids, component_ids


def convert_value(column, value):
    """Convert CSV strings into appropriate Python data types."""

    if value == "":
        return None

    if column == "timestamp":
        return datetime.fromisoformat(value)

    if column in ("failure_within_next_24h", "anomaly_label"):
        return int(value)

    if column == "operating_hours":
        return float(value)

    try:
        return float(value)
    except ValueError:
        return value


def build_document(row, domain, vehicle_ids, component_ids):
    record_id = row["record_id"].strip()
    vehicle_id = row["vehicle_id"].strip()
    component_id = row["component_id"].strip()

    if vehicle_id not in vehicle_ids:
        raise ValueError(
            f"Unknown vehicle ID '{vehicle_id}' in record '{record_id}'"
        )

    if component_id not in component_ids:
        raise ValueError(
            f"Unknown component ID '{component_id}' in record '{record_id}'"
        )

    converted = {
        key: convert_value(key, value.strip())
        for key, value in row.items()
    }

    sensor_fields = {
        "operating_hours",
        "operating_load",
        "speed_kmh",
        "component_temperature_c",
        "vibration_mm_s",
        "system_pressure_bar",
        "fuel_flow_kg_s",
        "oil_pressure_psi",
        "exhaust_gas_temperature_c",
        "engine_core_speed_rpm",
        "air_leak_rate_l_min",
        "brake_pressure_bar",
        "engine_rpm",
        "fuel_rate_l_100km",
        "battery_voltage_v",
        "state_of_charge_pct",
        "state_of_health_pct",
        "charge_current_a",
        "motor_rpm",
    }

    sensor_data = {
        field: converted[field]
        for field in sensor_fields
        if field in converted
    }

    return {
        "_id": record_id,
        "record_id": record_id,
        "vehicle_id": vehicle_id,
        "component_id": component_id,
        "timestamp": converted["timestamp"],
        "domain": domain,
        "sensor_domain": converted["sensor_domain"],
        "sensor_data": sensor_data,
        "failure_within_next_24h": converted["failure_within_next_24h"],
        "failure_type": converted["failure_type"],
        "anomaly_label": converted["anomaly_label"],
    }


def import_dataset(domain, filename, vehicle_ids, component_ids):
    file_path = PROJECT_ROOT / "datasets" / domain / filename

    if not file_path.exists():
        raise FileNotFoundError(f"Dataset not found: {file_path}")

    if file_path.stat().st_size == 0:
        raise ValueError(
            f"Dataset is empty (0 bytes): {file_path}. Restore it from your "
            "backup before importing."
        )

    operations = []
    imported_count = 0

    with file_path.open(
        "r", newline="", encoding="utf-8-sig"
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:
            document = build_document(
                row, domain, vehicle_ids, component_ids
            )

            operations.append(
                UpdateOne(
                    {"_id": document["_id"]},
                    {"$set": document},
                    upsert=True
                )
            )

            if len(operations) >= BATCH_SIZE:
                collection.bulk_write(operations, ordered=True)
                imported_count += len(operations)
                operations.clear()

        if operations:
            collection.bulk_write(operations, ordered=True)
            imported_count += len(operations)

    print(f"{domain.capitalize()} telemetry imported: {imported_count}")


def main(force=False):
    print(f"Target: {mongo_target()}")

    # Ensure MongoDB is reachable.
    db.client.admin.command("ping")

    existing = collection.estimated_document_count()
    if existing and not force:
        print(
            f"Collection '{COLLECTION_NAME}' already contains {existing} "
            "documents. Nothing was imported. Use --force to upsert again."
        )
        return

    print("Starting telemetry import...")

    # Validate references against PostgreSQL.
    vehicle_ids, component_ids = get_valid_source_ids()

    # Enforce unique record IDs.
    collection.create_index("record_id", unique=True)
    collection.create_index(
        [("vehicle_id", 1), ("timestamp", 1)]
    )
    collection.create_index(
        [("failure_within_next_24h", 1)]
    )

    for domain, filename in DATASETS:
        import_dataset(
            domain,
            filename,
            vehicle_ids,
            component_ids
        )

    total = collection.count_documents({})

    print("\nTelemetry import completed successfully!")
    print(f"Total documents in MongoDB: {total}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import telemetry CSVs into MongoDB.")
    parser.add_argument("--force", action="store_true", help="import even if documents already exist")
    main(force=parser.parse_args().force)
