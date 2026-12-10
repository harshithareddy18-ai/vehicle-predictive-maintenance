"""
Read-only validation of the project's CSV datasets.

Checks existence, non-zero size, readability, required columns, row counts,
missing values, target availability, domain consistency, vehicle/component
ID consistency with the master data, and feature consistency with the
trained models' configured features. Never writes or regenerates any file.

Usage (from any directory):
    python preprocessing/validate_datasets.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.predictive_service import DOMAIN_FEATURES  # noqa: E402

TARGET = "failure_within_next_24h"
DATASETS = PROJECT_ROOT / "datasets"
ML_DATA = PROJECT_ROOT / "ml_models" / "data"

SENSOR_DOMAIN = {"aircraft": "turbofan", "truck": "heavy_truck", "ev": "electric_vehicle"}

TELEMETRY_BASE_COLUMNS = [
    "record_id", "vehicle_id", "component_id", "timestamp",
    "sensor_domain", TARGET, "failure_type", "anomaly_label",
]

EXPECTED_FILES = {
    # path relative to project root: required columns
    **{
        f"datasets/{d}/{d}_telemetry_synthetic.csv": TELEMETRY_BASE_COLUMNS + DOMAIN_FEATURES[d]
        for d in DOMAIN_FEATURES
    },
    **{
        f"ml_models/data/{d}_data.csv": ["record_id", "vehicle_id", "component_id", "timestamp", TARGET] + DOMAIN_FEATURES[d]
        for d in DOMAIN_FEATURES
    },
    "datasets/master_data/vehicle_types.csv": ["vehicle_type_id", "name", "description"],
    "datasets/master_data/vehicles.csv": ["vehicle_id", "registration_no", "make", "model_name", "manufacturing_year", "vehicle_type_id"],
    "datasets/master_data/components.csv": ["component_id", "vehicle_id", "component_name", "status", "installation_date"],
    "datasets/master_data/maintenance_records.csv": ["maintenance_id", "vehicle_id", "component_id", "maintenance_date", "maintenance_type", "description", "status"],
    "datasets/master_data/failure_records.csv": ["failure_id", "vehicle_id", "component_id", "failure_timestamp", "failure_type", "source", "severity"],
}


@dataclass
class FileReport:
    path: str
    ok: bool = True
    rows: int | None = None
    columns: int | None = None
    missing_values: int | None = None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.ok = False
        self.errors.append(message)


def read_csv_checked(relative_path: str, report: FileReport) -> pd.DataFrame | None:
    path = PROJECT_ROOT / relative_path
    if not path.is_file():
        report.fail(f"File not found: {relative_path}")
        return None
    if path.stat().st_size == 0:
        report.fail(
            f"File is empty (0 bytes): {relative_path}. Restore it from the "
            "original project/backup; it is not regenerated automatically."
        )
        return None
    try:
        df = pd.read_csv(path)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError, OSError) as error:
        report.fail(f"Unreadable CSV {relative_path}: {type(error).__name__}: {error}")
        return None
    report.rows, report.columns = len(df), len(df.columns)
    report.missing_values = int(df.isna().sum().sum())
    if df.empty:
        report.fail(f"CSV has a header but no rows: {relative_path}")
    return df


def validate_all() -> list[FileReport]:
    reports: dict[str, FileReport] = {}
    frames: dict[str, pd.DataFrame] = {}

    for relative_path, required in EXPECTED_FILES.items():
        report = reports[relative_path] = FileReport(relative_path)
        df = read_csv_checked(relative_path, report)
        if df is None:
            continue
        frames[relative_path] = df
        missing_cols = [c for c in required if c not in df.columns]
        if missing_cols:
            report.fail(f"Missing columns: {missing_cols}")
        if report.missing_values:
            report.warnings.append(f"{report.missing_values} missing values")

    vehicles = frames.get("datasets/master_data/vehicles.csv")
    components = frames.get("datasets/master_data/components.csv")
    vehicle_types = frames.get("datasets/master_data/vehicle_types.csv")

    # Master-data referential consistency
    if vehicles is not None and vehicle_types is not None:
        unknown = set(vehicles["vehicle_type_id"]) - set(vehicle_types["vehicle_type_id"])
        if unknown:
            reports["datasets/master_data/vehicles.csv"].fail(f"Unknown vehicle_type_id values: {sorted(unknown)}")
    if vehicles is not None:
        for name in ("components.csv", "maintenance_records.csv", "failure_records.csv"):
            key = f"datasets/master_data/{name}"
            df = frames.get(key)
            if df is not None and "vehicle_id" in df:
                unknown = set(df["vehicle_id"]) - set(vehicles["vehicle_id"])
                if unknown:
                    reports[key].fail(f"Unknown vehicle_id values: {sorted(unknown)[:10]}")
    if components is not None:
        pairs = set(zip(components["component_id"], components["vehicle_id"]))
        for name in ("maintenance_records.csv", "failure_records.csv"):
            key = f"datasets/master_data/{name}"
            df = frames.get(key)
            if df is not None and {"component_id", "vehicle_id"} <= set(df.columns):
                bad = set(zip(df["component_id"], df["vehicle_id"])) - pairs
                if bad:
                    reports[key].fail(f"Component/vehicle pairs not in components.csv: {sorted(bad)[:5]}")

    # Telemetry and ML training data
    for domain, features in DOMAIN_FEATURES.items():
        for key in (f"datasets/{domain}/{domain}_telemetry_synthetic.csv", f"ml_models/data/{domain}_data.csv"):
            df = frames.get(key)
            if df is None:
                continue
            report = reports[key]
            if TARGET in df:
                labels = set(df[TARGET].dropna().unique().tolist())
                if not labels <= {0, 1}:
                    report.fail(f"Target {TARGET} has non-binary values: {sorted(labels)}")
                elif labels != {0, 1}:
                    report.warnings.append(f"Target {TARGET} contains only {sorted(labels)}")
            if "vehicle_id" in df:
                prefix = f"{domain.upper()}-"
                wrong = sorted({v for v in df["vehicle_id"] if not str(v).startswith(prefix)})
                if wrong:
                    report.fail(f"Vehicle IDs from another domain: {wrong[:5]}")
                if vehicles is not None:
                    unknown = set(df["vehicle_id"]) - set(vehicles["vehicle_id"])
                    if unknown:
                        report.fail(f"Vehicle IDs not in master data: {sorted(unknown)[:5]}")
            if components is not None and "component_id" in df:
                unknown = set(df["component_id"]) - set(components["component_id"])
                if unknown:
                    report.fail(f"Component IDs not in master data: {sorted(unknown)[:5]}")
            if "sensor_domain" in df:
                values = set(df["sensor_domain"].unique())
                if values != {SENSOR_DOMAIN[domain]}:
                    report.fail(f"Unexpected sensor_domain values: {sorted(values)}")
            non_numeric = [f for f in features if f in df and not pd.api.types.is_numeric_dtype(df[f])]
            if non_numeric:
                report.fail(f"Model features are not numeric: {non_numeric}")

    return list(reports.values())


def main() -> int:
    reports = validate_all()
    for r in reports:
        status = "OK  " if r.ok else "FAIL"
        print(f"[{status}] {r.path}  rows={r.rows} cols={r.columns} missing={r.missing_values}")
        for e in r.errors:
            print(f"        ERROR: {e}")
        for w in r.warnings:
            print(f"        warning: {w}")
    failed = sum(not r.ok for r in reports)
    print(f"\n{len(reports) - failed}/{len(reports)} CSV files passed validation.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
