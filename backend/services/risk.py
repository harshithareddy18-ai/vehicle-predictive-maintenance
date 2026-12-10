"""Risk levels, vehicle health score, sensor indicators and recommendations.

Everything here is a documented, configurable policy layer on top of the
existing ML models. It never changes the models or their outputs.

RISK LEVEL (from the model's class-1 probability, "risk score")
    HEALTHY  < RISK_MODERATE_THRESHOLD (default 0.40)
    MODERATE < RISK_HIGH_THRESHOLD     (default 0.70)
    HIGH     < RISK_CRITICAL_THRESHOLD (default 0.90)
    CRITICAL >= RISK_CRITICAL_THRESHOLD
  0.40 / 0.70 are the "elevated" / "high" bands the original dashboard already
  used; the classifiers' own decision threshold (predict) is 0.5, so every
  "failure predicted" result is at least MODERATE. 0.90 is a policy choice.
  The scores are raw, uncalibrated outputs of models trained on synthetic data;
  they are not certainties.

UPLOAD ASSESSMENT
  Every valid CSV row is scored. Because the models predict failure "within
  the next 24 hours", the vehicle's risk score is the highest score among the
  readings in the final 24 hours of the upload (latest timestamp - 24 h ...
  latest timestamp). Peak/mean over the whole file are reported as context.

HEALTH SCORE (0-100, NOT an ML output)
  health = W * (100 * (1 - risk_score)) + (1 - W) * sensor_health
  W = HEALTH_MODEL_WEIGHT (default 0.7).
  sensor_health = 100 * (1 - mean deviation of the latest reading's sensors
  from their normal band). The normal band of each sensor is the 1st-99th
  percentile of the failure-free rows (target == 0) of the model's own
  training table ml_models/data/<domain>_data.csv. Deviation is 0 inside the
  band and grows with the distance outside it, relative to the band width,
  capped at 1.
  Categories: GOOD >= 80, FAIR >= 60, POOR >= 40, CRITICAL < 40.
"""

from __future__ import annotations

import math
import os
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

from backend.predictive_service import DOMAIN_FEATURES

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRAINING_DATA_DIR = PROJECT_ROOT / "ml_models" / "data"
TARGET = "failure_within_next_24h"

RISK_LEVELS = ("HEALTHY", "MODERATE", "HIGH", "CRITICAL")
RISK_LABELS = {
    "HEALTHY": "Healthy / Low Risk",
    "MODERATE": "Moderate Risk",
    "HIGH": "High Risk",
    "CRITICAL": "Critical Risk",
}
# Notification severities already defined by the notifications table.
SEVERITY_FOR_RISK = {"MODERATE": "INFO", "HIGH": "WARNING", "CRITICAL": "CRITICAL"}
ASSESSMENT_WINDOW = timedelta(hours=24)

FEATURE_LABELS = {
    "operating_hours": "Operating hours (h)",
    "operating_load": "Operating load (fraction)",
    "speed_kmh": "Speed (km/h)",
    "component_temperature_c": "Component temperature (°C)",
    "vibration_mm_s": "Vibration (mm/s)",
    "system_pressure_bar": "System pressure (bar)",
    "fuel_flow_kg_s": "Fuel flow (kg/s)",
    "oil_pressure_psi": "Oil pressure (psi)",
    "exhaust_gas_temperature_c": "Exhaust gas temperature (°C)",
    "engine_core_speed_rpm": "Engine core speed (rpm)",
    "air_leak_rate_l_min": "Air leak rate (L/min)",
    "brake_pressure_bar": "Brake pressure (bar)",
    "engine_rpm": "Engine speed (rpm)",
    "fuel_rate_l_100km": "Fuel rate (L/100 km)",
    "battery_voltage_v": "Battery voltage (V)",
    "state_of_charge_pct": "State of charge (%)",
    "state_of_health_pct": "Battery state of health (%)",
    "charge_current_a": "Charge current (A)",
    "motor_rpm": "Motor speed (rpm)",
}
# operating_hours is cumulative usage, not a condition signal: excluded from
# the sensor-health part of the score (still shown as an indicator).
NON_CONDITION_FEATURES = {"operating_hours"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number between 0 and 1.") from None
    if not 0 <= value <= 1:
        raise ValueError(f"{name} must be between 0 and 1.")
    return value


def thresholds() -> dict:
    t = {
        "moderate": _env_float("RISK_MODERATE_THRESHOLD", 0.40),
        "high": _env_float("RISK_HIGH_THRESHOLD", 0.70),
        "critical": _env_float("RISK_CRITICAL_THRESHOLD", 0.90),
    }
    if not 0 < t["moderate"] < t["high"] < t["critical"] <= 1:
        raise ValueError("Risk thresholds must satisfy 0 < moderate < high < critical <= 1.")
    return t


def health_model_weight() -> float:
    return _env_float("HEALTH_MODEL_WEIGHT", 0.7)


def classify_risk(score: float | None) -> str | None:
    if score is None or (isinstance(score, float) and math.isnan(score)):
        return None
    t = thresholds()
    if score >= t["critical"]:
        return "CRITICAL"
    if score >= t["high"]:
        return "HIGH"
    if score >= t["moderate"]:
        return "MODERATE"
    return "HEALTHY"


def health_category(score: float | None) -> str | None:
    if score is None:
        return None
    if score >= 80:
        return "GOOD"
    if score >= 60:
        return "FAIR"
    if score >= 40:
        return "POOR"
    return "CRITICAL"


@lru_cache(maxsize=3)
def reference_bands(domain: str) -> dict[str, tuple[float, float]]:
    """1st-99th percentile of each feature over failure-free training rows."""
    path = TRAINING_DATA_DIR / f"{domain}_data.csv"
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(f"Reference training data is unavailable: {path.name}")
    frame = pd.read_csv(path, usecols=[TARGET, *DOMAIN_FEATURES[domain]])
    healthy = frame[frame[TARGET] == 0]
    bands = {}
    for feature in DOMAIN_FEATURES[domain]:
        low, high = healthy[feature].quantile([0.01, 0.99]).tolist()
        bands[feature] = (float(low), float(high))
    return bands


def sensor_indicators(domain: str, reading: dict[str, float]) -> list[dict]:
    bands = reference_bands(domain)
    indicators = []
    for feature in DOMAIN_FEATURES[domain]:
        value = float(reading[feature])
        low, high = bands[feature]
        width = max(high - low, 1e-9)
        if value > high:
            status, deviation = "ABOVE_NORMAL", min(1.0, (value - high) / width)
        elif value < low:
            status, deviation = "BELOW_NORMAL", min(1.0, (low - value) / width)
        else:
            status, deviation = "NORMAL", 0.0
        indicators.append({
            "feature": feature, "label": FEATURE_LABELS.get(feature, feature),
            "value": round(value, 4), "normal_low": round(low, 4), "normal_high": round(high, 4),
            "status": status, "deviation": round(deviation, 4),
            "counts_toward_health": feature not in NON_CONDITION_FEATURES,
        })
    return indicators


def health_score(risk_score: float, indicators: list[dict]) -> dict:
    weight = health_model_weight()
    condition = [i for i in indicators if i["counts_toward_health"]]
    mean_deviation = sum(i["deviation"] for i in condition) / len(condition) if condition else 0.0
    sensor_health = 100.0 * (1.0 - mean_deviation)
    model_health = 100.0 * (1.0 - risk_score)
    score = round(max(0.0, min(100.0, weight * model_health + (1 - weight) * sensor_health)), 1)
    return {
        "health_score": score,
        "health_category": health_category(score),
        "model_component": round(model_health, 1),
        "sensor_component": round(sensor_health, 1),
        "model_weight": weight,
        "method": "health = W*(100*(1-risk_score)) + (1-W)*sensor_health; see backend/services/risk.py",
    }


def assess(domain: str, timestamps: pd.Series, readings: pd.DataFrame,
           probabilities: list[float], predictions: list[int]) -> dict:
    """Aggregate per-row model outputs of one upload into a vehicle assessment."""
    frame = readings.copy()
    frame["_ts"] = pd.to_datetime(list(timestamps), utc=True)
    frame["_p"] = probabilities
    frame["_y"] = predictions
    latest_ts = frame["_ts"].max()
    window = frame[frame["_ts"] >= latest_ts - ASSESSMENT_WINDOW]
    risk_score = float(window["_p"].max())
    latest = frame.loc[frame["_ts"].idxmax()]
    reading = {f: float(latest[f]) for f in DOMAIN_FEATURES[domain]}
    indicators = sensor_indicators(domain, reading)
    health = health_score(risk_score, indicators)
    level = classify_risk(risk_score)
    return {
        "risk_score": round(risk_score, 4),
        "risk_level": level,
        "risk_label": RISK_LABELS[level],
        "thresholds": thresholds(),
        "rows_scored": int(len(frame)),
        "window_start": window["_ts"].min().isoformat(),
        "window_end": latest_ts.isoformat(),
        "window_rows": int(len(window)),
        "failure_predicted_rows": int(frame["_y"].sum()),
        "failure_predicted_rows_in_window": int(window["_y"].sum()),
        "peak_risk_score": round(float(frame["_p"].max()), 4),
        "mean_risk_score": round(float(frame["_p"].mean()), 4),
        "latest_reading_risk_score": round(float(latest["_p"]), 4),
        "latest_reading_timestamp": latest_ts.isoformat(),
        "latest_reading": reading,
        "sensor_indicators": indicators,
        **health,
        "component_level_prediction": (
            "Not available: each model predicts only whether the monitored component "
            "fails within 24 hours; it does not identify failure types or other components."
        ),
        "calibration": "Raw, uncalibrated scores from models trained on synthetic data.",
    }


def recommendations(risk_level: str, component_name: str | None,
                    indicators: list[dict]) -> list[dict]:
    """Rule-based maintenance actions derived from the risk level and sensors."""
    component = component_name or "the monitored component"
    base = {
        "CRITICAL": ("Remove from service and inspect immediately",
                     "CRITICAL",
                     f"The model's failure risk score is in the critical band. Do not operate "
                     f"until {component} has been inspected by a qualified technician."),
        "HIGH": ("Schedule an inspection within 24 hours", "HIGH",
                 f"High predicted failure risk for {component} within the next 24 hours."),
        "MODERATE": ("Inspect at the next service and monitor closely", "MEDIUM",
                     f"Moderate predicted risk for {component}; upload fresh telemetry after "
                     "the next operating period."),
        "HEALTHY": ("Continue routine condition monitoring", "LOW",
                    "No elevated failure risk was predicted for the assessed period."),
    }[risk_level]
    actions = [{"action": base[0], "priority": base[1], "explanation": base[2]}]
    for item in indicators:
        if item["status"] == "NORMAL" or not item["counts_toward_health"]:
            continue
        direction = "above" if item["status"] == "ABOVE_NORMAL" else "below"
        actions.append({
            "action": f"Check {item['label']}",
            "priority": "MEDIUM" if risk_level in ("HEALTHY", "MODERATE") else "HIGH",
            "explanation": (f"Latest value {item['value']} is {direction} the normal band "
                            f"[{item['normal_low']}, {item['normal_high']}] observed in "
                            "failure-free training data."),
        })
    return actions
