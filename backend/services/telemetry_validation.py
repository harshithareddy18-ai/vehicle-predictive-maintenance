"""Validation of owner-uploaded telemetry CSVs, plus templates and samples.

Ported from the project's earlier telemetry validator and extended. The whole
file is validated; rows are never silently dropped or repaired.

Accepted columns for a vehicle of domain D:
  required  timestamp + the model features DOMAIN_FEATURES[D]
  optional  record_id, vehicle_id, component_id, sensor_domain
            (vehicle_id must equal the selected vehicle; component_id must be a
             component of it and is required only when it has several)
  refused   failure_within_next_24h, failure_type, anomaly_label and other
            target/label fields: they are training labels, and accepting them
            next to the inputs would invite target leakage
  refused   any other column, so a file for another vehicle category is not
            half-read
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from backend.predictive_service import DOMAIN_FEATURES

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MAX_CSV_ROWS = 5000
MAX_ERRORS_REPORTED = 100

IDENTITY_COLUMNS = {"record_id", "vehicle_id", "component_id", "timestamp"}
METADATA_COLUMNS = {"sensor_domain"}
FORBIDDEN_COLUMNS = {
    "failure_within_next_24h", "failure_type", "anomaly_label",
    "failure_timestamp", "future_maintenance",
}
DOMAIN_SENSOR_DOMAINS = {"aircraft": "turbofan", "truck": "heavy_truck", "ev": "electric_vehicle"}
CATEGORY_LABELS = {"aircraft": "Aircraft", "truck": "Truck", "ev": "Electric Vehicle"}
SAMPLE_SOURCES = {d: PROJECT_ROOT / "datasets" / d / f"{d}_telemetry_synthetic.csv" for d in DOMAIN_FEATURES}


def max_upload_bytes() -> int:
    raw = os.getenv("UPLOAD_MAX_BYTES", "")
    try:
        value = int(raw) if raw.strip() else 5 * 1024 * 1024
    except ValueError:
        raise ValueError("UPLOAD_MAX_BYTES must be an integer number of bytes.") from None
    return max(1024, value)


@dataclass
class ValidationResult:
    domain: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    total_rows: int = 0
    headers: list[str] = field(default_factory=list)
    duplicate_rows: int = 0

    @property
    def valid_rows(self) -> int:
        return len(self.rows)

    @property
    def ok(self) -> bool:
        return not self.errors and bool(self.rows)

    def error(self, row: int | None, message: str) -> None:
        self.errors.append({"row": row, "error": message})

    def as_dict(self, preview_rows: int = 10) -> dict:
        return {
            "domain": self.domain,
            "category": CATEGORY_LABELS.get(self.domain, self.domain),
            "total_rows": self.total_rows,
            "valid_rows": self.valid_rows,
            "invalid_rows": max(0, self.total_rows - self.valid_rows),
            "duplicate_rows": self.duplicate_rows,
            "columns": self.headers,
            "errors": self.errors[:MAX_ERRORS_REPORTED],
            "error_count": len(self.errors),
            "warnings": self.warnings,
            "preview": [
                {"timestamp": r["timestamp"].isoformat(), "component_id": r["component_id"], **r["sensor_data"]}
                for r in self.rows[:preview_rows]
            ],
            "can_process": self.ok,
        }


def _bounded_sensor_value(feature: str, value: float) -> str | None:
    """Physical/unit invariants only; not undocumented safety thresholds."""
    if not math.isfinite(value):
        return "must be a finite number"
    if feature == "operating_load" and not 0 <= value <= 1:
        return "must be a fraction between 0 and 1"
    if feature in {"state_of_charge_pct", "state_of_health_pct"} and not 0 <= value <= 100:
        return "must be between 0 and 100 percent"
    if feature in {
        "operating_hours", "speed_kmh", "vibration_mm_s", "system_pressure_bar",
        "fuel_flow_kg_s", "oil_pressure_psi", "exhaust_gas_temperature_c",
        "engine_core_speed_rpm", "air_leak_rate_l_min", "brake_pressure_bar",
        "engine_rpm", "fuel_rate_l_100km", "motor_rpm",
    } and value < 0:
        return "must be non-negative for the declared unit"
    if feature == "battery_voltage_v" and value <= 0:
        return "must be greater than zero volts"
    if feature == "component_temperature_c" and value < -273.15:
        return "cannot be below absolute zero"
    return None


def canonical_record_id(vehicle_id: str, component_id: str, timestamp: datetime,
                        sensor_data: dict[str, float]) -> str:
    material = json.dumps([vehicle_id, component_id, timestamp.isoformat(), sensor_data],
                          sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return "CSV-" + hashlib.sha256(material).hexdigest()


def guess_domain(headers: set[str]) -> str | None:
    """Which category's feature set best matches these headers (for error hints)."""
    scores = {d: len(headers & set(f)) / len(f) for d, f in DOMAIN_FEATURES.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 0.6 else None


def parse_timestamp(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)  # project CSVs use naive UTC
    return parsed.astimezone(timezone.utc)


def validate_csv_bytes(content: bytes, *, filename: str, domain: str, vehicle_id: str,
                       component_ids: list[str]) -> ValidationResult:
    """Validate an entire upload. Never raises for bad input; reports errors instead."""
    result = ValidationResult(domain=domain)
    if domain not in DOMAIN_FEATURES:
        result.error(None, "Unsupported vehicle category.")
        return result
    if not filename or not filename.lower().endswith(".csv"):
        result.error(None, "Only .csv files are accepted.")
        return result
    if not content:
        result.error(None, "The CSV file is empty.")
        return result
    if len(content) > max_upload_bytes():
        result.error(None, f"The file exceeds the {max_upload_bytes() // (1024 * 1024)} MiB upload limit.")
        return result
    if b"\x00" in content[:4096]:
        result.error(None, "The file is not a text CSV (binary content detected).")
        return result
    try:
        decoded = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        result.error(None, "The CSV must be UTF-8 encoded.")
        return result

    try:
        reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
        raw_headers = next(reader, None)
        if not raw_headers or not any(h.strip() for h in raw_headers):
            result.error(1, "The CSV header row is missing.")
            return result
        headers = [h.strip() for h in raw_headers]
        result.headers = headers
        if len(set(headers)) != len(headers) or any(not h for h in headers):
            result.error(1, "Column names must be non-empty and unique.")
            return result

        expected = DOMAIN_FEATURES[domain]
        header_set = set(headers)
        required = {"timestamp", *expected}
        missing = sorted(required - header_set)
        forbidden = sorted(header_set & FORBIDDEN_COLUMNS)
        allowed = IDENTITY_COLUMNS | METADATA_COLUMNS | set(expected) | FORBIDDEN_COLUMNS
        unsupported = sorted(header_set - allowed)
        if missing:
            result.error(1, "Missing required columns: " + ", ".join(missing))
        if forbidden:
            result.error(1, "Target/label columns are not accepted (they are not model inputs): "
                            + ", ".join(forbidden) + ". Remove them and upload again.")
        if unsupported:
            result.error(1, "Unsupported columns: " + ", ".join(unsupported))
        if missing or unsupported:
            guessed = guess_domain(header_set)
            if guessed and guessed != domain:
                result.error(1, f"This file looks like {CATEGORY_LABELS[guessed]} telemetry, but the "
                                f"vehicle is registered as {CATEGORY_LABELS[domain]}. Download the "
                                f"{CATEGORY_LABELS[domain]} template.")
        if "component_id" not in header_set and len(component_ids) != 1:
            result.error(1, "component_id column is required because this vehicle has "
                            f"{len(component_ids)} components.")
        if result.errors:
            result.total_rows = sum(1 for _ in reader)
            return result

        default_component = component_ids[0] if len(component_ids) == 1 else None
        seen_natural: set[tuple[str, str]] = set()
        seen_ids: set[str] = set()
        for line, values in enumerate(reader, start=2):
            result.total_rows += 1
            if result.total_rows > MAX_CSV_ROWS:
                result.error(line, f"The CSV exceeds the {MAX_CSV_ROWS} row limit.")
                break
            if not values or not any(v.strip() for v in values):
                result.error(line, "Blank rows are not accepted.")
                continue
            if len(values) != len(headers):
                result.error(line, "Row has a different number of fields than the header.")
                continue
            row = {k: v.strip() for k, v in zip(headers, values)}
            row_errors = []
            row_vehicle = row.get("vehicle_id") or vehicle_id
            component_id = row.get("component_id") or default_component
            if row_vehicle != vehicle_id:
                row_errors.append(f"vehicle_id '{row_vehicle}' does not match the selected vehicle {vehicle_id}")
            if component_id not in component_ids:
                row_errors.append(f"component_id '{component_id}' is not a component of {vehicle_id}")
            if row.get("sensor_domain") and row["sensor_domain"].lower() != DOMAIN_SENSOR_DOMAINS[domain]:
                row_errors.append("sensor_domain does not match the vehicle category")
            timestamp = parse_timestamp(row.get("timestamp", ""))
            if timestamp is None:
                row_errors.append("timestamp must be a valid ISO-8601 date/time")
            sensor_data: dict[str, float] = {}
            for feature in expected:
                raw = row.get(feature, "")
                if raw == "":
                    row_errors.append(f"{feature} is missing")
                    continue
                try:
                    value = float(raw)
                except ValueError:
                    row_errors.append(f"{feature} must be numeric (got '{raw[:30]}')")
                    continue
                problem = _bounded_sensor_value(feature, value)
                if problem:
                    row_errors.append(f"{feature} {problem}")
                else:
                    sensor_data[feature] = value
            if row_errors:
                result.error(line, "; ".join(row_errors))
                continue
            natural = (component_id, timestamp.isoformat())
            if natural in seen_natural:
                result.duplicate_rows += 1
                result.error(line, "Duplicate record: same component and timestamp as an earlier row.")
                continue
            seen_natural.add(natural)
            record_id = row.get("record_id") or canonical_record_id(vehicle_id, component_id, timestamp, sensor_data)
            if len(record_id) > 200 or any(ord(ch) < 32 for ch in record_id):
                result.error(line, "record_id must be at most 200 printable characters.")
                continue
            if record_id in seen_ids:
                result.duplicate_rows += 1
                result.error(line, "Duplicate record_id in this CSV.")
                continue
            seen_ids.add(record_id)
            result.rows.append({"record_id": record_id, "vehicle_id": vehicle_id,
                                "component_id": component_id, "timestamp": timestamp,
                                "original_timestamp": row["timestamp"], "sensor_data": sensor_data})
    except csv.Error as error:
        result.rows.clear()
        result.error(None, f"Malformed CSV: {error}")
        return result

    if result.total_rows == 0:
        result.error(None, "The CSV contains a header but no telemetry rows.")
    # A file with any error is rejected as a whole (result.ok is False): no
    # partial processing of a bad file.
    return result


def template_columns(domain: str, multi_component: bool = False) -> list[str]:
    columns = ["timestamp", *DOMAIN_FEATURES[domain]]
    return (["component_id"] + columns) if multi_component else columns


def template_csv(domain: str) -> str:
    """Header-only template with the exact required columns."""
    return ",".join(template_columns(domain)) + "\n"


def sample_csv(domain: str, scenario: str = "normal", rows: int = 6) -> str:
    """Sample built from the project's synthetic telemetry (feature columns only).

    scenario="normal": consecutive failure-free readings; scenario="failure":
    readings labelled as preceding a failure in the synthetic data. Labels are
    used only to pick rows and are NOT included in the output.
    """
    source = SAMPLE_SOURCES[domain]
    frame = pd.read_csv(source)
    target = 1 if scenario == "failure" else 0
    vehicle = sorted(frame["vehicle_id"].unique())[0]
    subset = frame[(frame["failure_within_next_24h"] == target)]
    subset = subset[subset["vehicle_id"] == subset["vehicle_id"].iloc[0]] if scenario == "failure" else \
        subset[subset["vehicle_id"] == vehicle]
    subset = subset.sort_values("timestamp").head(rows)
    return subset[template_columns(domain)].to_csv(index=False)
