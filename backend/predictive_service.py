
"""
ML inference for the Vehicle Predictive Maintenance System.

Uses the six existing trained artifacts in ml_models/saved_models/
({aircraft,truck,ev}_{random_forest,xgboost}.joblib). Models are loaded
lazily, read-only, and cached per process. Nothing in this module writes,
retrains or replaces a model.
"""

import logging
import math
import pickle
import threading
from pathlib import Path

import joblib
import pandas as pd


logger = logging.getLogger(__name__)


# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

MODEL_DIR = BASE_DIR / "ml_models" / "saved_models"


# --------------------------------------------------
# SENSOR FEATURE CONFIGURATION
# --------------------------------------------------

DOMAIN_FEATURES = {

    "aircraft": [
        "oil_pressure_psi",
        "operating_load",
        "vibration_mm_s",
        "system_pressure_bar",
        "fuel_flow_kg_s",
        "operating_hours",
        "component_temperature_c",
        "exhaust_gas_temperature_c",
        "engine_core_speed_rpm",
        "speed_kmh"
    ],

    "truck": [
        "air_leak_rate_l_min",
        "operating_load",
        "vibration_mm_s",
        "system_pressure_bar",
        "brake_pressure_bar",
        "operating_hours",
        "component_temperature_c",
        "engine_rpm",
        "fuel_rate_l_100km",
        "speed_kmh"
    ],

    "ev": [
        "battery_voltage_v",
        "state_of_charge_pct",
        "state_of_health_pct",
        "charge_current_a",
        "motor_rpm",
        "operating_load",
        "vibration_mm_s",
        "system_pressure_bar",
        "operating_hours",
        "component_temperature_c",
        "speed_kmh"
    ]
}

SUPPORTED_DOMAINS = tuple(DOMAIN_FEATURES)
SUPPORTED_MODEL_TYPES = ("random_forest", "xgboost")
FAILURE_CLASS = 1


# --------------------------------------------------
# ERRORS
# --------------------------------------------------

class PredictionInputError(ValueError):
    """Invalid request: unknown domain/model type or bad sensor data."""


class ModelUnavailableError(RuntimeError):
    """A saved model is missing, unreadable or incompatible (server-side)."""


class ModelNotFoundError(ModelUnavailableError, FileNotFoundError):
    """The expected .joblib artifact does not exist."""


class ModelLoadError(ModelUnavailableError):
    """The artifact exists but could not be deserialised or is invalid."""


class ModelFeatureMismatchError(ModelUnavailableError):
    """The artifact was trained on different features than configured."""


# --------------------------------------------------
# VALIDATION
# --------------------------------------------------

def validate_domain_and_model(domain: str, model_type: str) -> None:
    if domain not in DOMAIN_FEATURES:
        raise PredictionInputError(
            f"Unsupported vehicle domain: {domain!r}. "
            f"Supported domains: {list(SUPPORTED_DOMAINS)}"
        )
    if model_type not in SUPPORTED_MODEL_TYPES:
        raise PredictionInputError(
            f"Unsupported model type: {model_type!r}. "
            f"Supported model types: {list(SUPPORTED_MODEL_TYPES)}"
        )


def model_path_for(domain: str, model_type: str) -> Path:
    validate_domain_and_model(domain, model_type)
    return MODEL_DIR / f"{domain}_{model_type}.joblib"


def validate_sensor_data(domain: str, sensor_data: dict) -> dict:
    """Return {feature: float} for the domain's features, or raise."""
    if domain not in DOMAIN_FEATURES:
        raise PredictionInputError(f"Unsupported vehicle domain: {domain!r}")

    if not isinstance(sensor_data, dict):
        raise PredictionInputError("sensor_data must be an object of numeric readings.")

    expected_features = DOMAIN_FEATURES[domain]

    missing = [f for f in expected_features if f not in sensor_data]
    if missing:
        raise PredictionInputError(
            f"Missing sensor features for domain '{domain}': {missing}. "
            f"Required features: {expected_features}"
        )

    values = {}
    invalid = []
    for feature in expected_features:
        raw = sensor_data[feature]
        try:
            if isinstance(raw, bool):
                raise TypeError
            value = float(raw)
        except (TypeError, ValueError):
            invalid.append(feature)
            continue
        if not math.isfinite(value):
            invalid.append(feature)
            continue
        values[feature] = value

    if invalid:
        raise PredictionInputError(
            f"Sensor features must be finite numbers: {invalid}"
        )

    return values


# --------------------------------------------------
# MODEL LOADING (lazy, cached, read-only)
# --------------------------------------------------

_model_cache = {}
_cache_lock = threading.Lock()


def _load_artifact(model_path: Path):
    """Deserialise one artifact, converting failures into ModelLoadError."""
    name = model_path.name

    if not model_path.is_file():
        raise ModelNotFoundError(
            f"Model file not found: {name} (expected in {MODEL_DIR}). "
            "The saved models must not be regenerated automatically; restore "
            "the original artifact from your backup."
        )

    if model_path.stat().st_size == 0:
        raise ModelLoadError(
            f"Model file is empty (0 bytes): {name}. The artifact is corrupted "
            "or was not fully downloaded/synced; restore it from your backup."
        )

    try:
        model = joblib.load(model_path)
    except (EOFError, pickle.UnpicklingError) as error:
        raise ModelLoadError(
            f"Model file is truncated or not a valid joblib/pickle file: {name} "
            f"({type(error).__name__}: {error}). Restore the original artifact."
        ) from error
    except (ImportError, ModuleNotFoundError, AttributeError) as error:
        raise ModelLoadError(
            f"Model {name} could not be loaded with the installed libraries "
            f"({type(error).__name__}: {error}). This usually means a "
            "scikit-learn / XGBoost / NumPy version mismatch; install the "
            "versions pinned in requirements.txt."
        ) from error
    except (ValueError, TypeError, KeyError, IndexError, OSError) as error:
        raise ModelLoadError(
            f"Model {name} is unreadable, corrupted or incompatible "
            f"({type(error).__name__}: {error}). Restore the original artifact."
        ) from error
    except Exception as error:
        # Any other deserialisation failure is still reported, never hidden.
        raise ModelLoadError(
            f"Model {name} could not be loaded ({type(error).__name__}: {error})."
        ) from error

    for attribute in ("predict", "predict_proba", "classes_"):
        if not hasattr(model, attribute):
            raise ModelLoadError(
                f"Model {name} is not a fitted classifier "
                f"(missing '{attribute}'); loaded type: {type(model).__name__}."
            )

    classes = [int(c) for c in list(model.classes_)]
    if FAILURE_CLASS not in classes:
        raise ModelLoadError(
            f"Model {name} has no failure class {FAILURE_CLASS}; classes={classes}."
        )

    return model


def check_feature_compatibility(model, domain: str) -> list:
    """Return the feature order the model expects; raise on mismatch."""
    expected = DOMAIN_FEATURES[domain]

    if hasattr(model, "feature_names_in_"):
        model_features = [str(f) for f in model.feature_names_in_]
        if set(model_features) != set(expected):
            raise ModelFeatureMismatchError(
                f"Model feature mismatch for domain '{domain}'. "
                f"Model expects {sorted(model_features)}; "
                f"service is configured for {sorted(expected)}."
            )
        return model_features

    n_features = getattr(model, "n_features_in_", None)
    if n_features is not None and n_features != len(expected):
        raise ModelFeatureMismatchError(
            f"Model for domain '{domain}' expects {n_features} features, "
            f"but {len(expected)} are configured."
        )
    return list(expected)


def get_model(domain: str, model_type: str):
    """Return the cached model for (domain, model_type), loading it once."""
    model_key = f"{domain}_{model_type}"
    path = model_path_for(domain, model_type)

    cached = _model_cache.get(model_key)
    if cached is not None:
        return cached

    with _cache_lock:
        cached = _model_cache.get(model_key)
        if cached is None:
            cached = _load_artifact(path)
            check_feature_compatibility(cached, domain)
            _model_cache[model_key] = cached
            logger.info("Loaded ML model: %s", model_key)
    return cached


def clear_model_cache() -> None:
    with _cache_lock:
        _model_cache.clear()


def verify_models() -> list:
    """Load every expected artifact read-only and report the result.

    Does not use or populate the inference cache and never writes files.
    """
    report = []
    for domain in SUPPORTED_DOMAINS:
        for model_type in SUPPORTED_MODEL_TYPES:
            path = model_path_for(domain, model_type)
            entry = {
                "model": f"{domain}_{model_type}",
                "path": str(path.relative_to(BASE_DIR)),
                "size_bytes": path.stat().st_size if path.exists() else None,
                "ok": False,
                "type": None,
                "error": None,
            }
            try:
                model = _load_artifact(path)
                check_feature_compatibility(model, domain)
                entry["ok"] = True
                entry["type"] = type(model).__name__
            except ModelUnavailableError as error:
                entry["error"] = str(error)
            report.append(entry)
    return report


# --------------------------------------------------
# BATCH SCORING (uploaded telemetry)
# --------------------------------------------------

def predict_batch(domain: str, model_type: str, readings: list) -> dict:
    """Score many readings with one existing model (no retraining).

    `readings` is a list of {feature: value} dicts. Returns the class-1
    probabilities and predicted classes in input order.
    """
    validate_domain_and_model(domain, model_type)
    if not readings:
        raise PredictionInputError("No telemetry readings to score.")
    rows = [validate_sensor_data(domain, reading) for reading in readings]
    model = get_model(domain, model_type)
    order = check_feature_compatibility(model, domain)
    frame = pd.DataFrame(rows)[order]
    classes = [int(c) for c in list(model.classes_)]
    probabilities = model.predict_proba(frame)[:, classes.index(FAILURE_CLASS)]
    predictions = model.predict(frame)
    return {
        "model_name": f"{domain}_{model_type}",
        "features": order,
        "probabilities": [float(p) for p in probabilities],
        "predictions": [int(p) for p in predictions],
    }


# --------------------------------------------------
# VEHICLE FAILURE PREDICTION
# --------------------------------------------------

def predict_vehicle_failure(
    vehicle_id: str,
    component_id: str,
    domain: str,
    model_type: str,
    sensor_data: dict
):

    # 1. Validate domain, model type and sensor readings
    validate_domain_and_model(domain, model_type)
    input_data = validate_sensor_data(domain, sensor_data)

    # 2. Load selected trained model (cached)
    model = get_model(domain, model_type)

    # 3. Match model training feature order
    model_features = check_feature_compatibility(model, domain)
    input_df = pd.DataFrame([input_data])[model_features]

    # 4. Generate failure prediction
    prediction = int(model.predict(input_df)[0])

    # 5. Get probability for failure class (1)
    classes = [int(c) for c in list(model.classes_)]
    failure_class_index = classes.index(FAILURE_CLASS)

    probability = float(
        model.predict_proba(input_df)[0][failure_class_index]
    )

    # 6. Generate risk status
    if prediction == 1:

        status = "HIGH_RISK"

        message = (
            "The model predicts a potential component "
            "failure within the next 24 hours. "
            "Schedule an inspection."
        )

    else:

        status = "NORMAL"

        message = (
            "The model does not predict a failure "
            "within the next 24 hours."
        )

    logger.info(
        "Prediction vehicle=%s component=%s model=%s_%s prediction=%s "
        "probability=%.4f status=%s",
        vehicle_id, component_id, domain, model_type,
        prediction, probability, status,
    )

    # 7. Return prediction
    return {
        "vehicle_id": vehicle_id,
        "component_id": component_id,
        "domain": domain,
        "model_type": model_type,
        "failure_prediction": prediction,
        "failure_probability": round(probability, 4),
        "prediction_status": status,
        "message": message
    }
