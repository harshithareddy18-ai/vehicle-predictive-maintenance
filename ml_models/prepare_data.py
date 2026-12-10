
"""
Export MongoDB telemetry into ml_models/data/{domain}_data.csv.

SAFETY: these CSVs are the data the saved models were trained on. Existing
non-empty files are never overwritten unless --overwrite is given.

Usage:
    python ml_models/prepare_data.py [--overwrite]
"""

import os
import sys
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database.mongodb import client, db  # noqa: E402

OUTPUT_DIR = PROJECT_ROOT / "ml_models" / "data"

DOMAINS = ["aircraft", "truck", "ev"]


def load_telemetry(domain):
    collection = db["telemetry_records"]

    records = list(
        collection.find(
            {"domain": domain},
            {"_id": 0}
        ).sort("timestamp", 1)
    )

    if not records:
        print(f"No records found for {domain}")
        return None

    rows = []

    for record in records:
        row = {
            "record_id": record["record_id"],
            "vehicle_id": record["vehicle_id"],
            "component_id": record["component_id"],
            "timestamp": record["timestamp"],
            "failure_within_next_24h": record[
                "failure_within_next_24h"
            ],
        }

        row.update(record["sensor_data"])
        rows.append(row)

    return pd.DataFrame(rows)


def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    overwrite = "--overwrite" in sys.argv

    for domain in DOMAINS:
        output_path = OUTPUT_DIR / f"{domain}_data.csv"

        if output_path.exists() and output_path.stat().st_size > 0 and not overwrite:
            print(
                f"\nSkipping {domain}: {output_path.relative_to(PROJECT_ROOT)} "
                "already exists (use --overwrite to replace it)."
            )
            continue

        print(f"\nLoading {domain} telemetry...")

        df = load_telemetry(domain)

        if df is None:
            continue
        df.to_csv(output_path, index=False)

        print(f"Records: {len(df)}")
        print(f"Features: {len(df.columns)}")
        print("Target distribution:")
        print(df["failure_within_next_24h"].value_counts())
        print(f"Saved to: {output_path}")

    client.close()


if __name__ == "__main__":
    main()
