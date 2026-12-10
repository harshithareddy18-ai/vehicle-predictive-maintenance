import hashlib
import pickle

import joblib
import numpy as np
import pandas as pd
import pytest

from backend import predictive_service as ps
from tests.conftest import EXPECTED_MODELS, MODEL_DIR, PROJECT_ROOT, require_model


@pytest.fixture(autouse=True)
def fresh_cache():
    ps.clear_model_cache()
    yield
    ps.clear_model_cache()


def sample_row(domain, target_value=None):
    """A real telemetry row from the model training data (read-only)."""
    df = pd.read_csv(PROJECT_ROOT / "ml_models" / "data" / f"{domain}_data.csv")
    if target_value is not None:
        df = df[df["failure_within_next_24h"] == target_value]
    return {f: float(df.iloc[0][f]) for f in ps.DOMAIN_FEATURES[domain]}


# ---------------- artifacts ----------------

@pytest.mark.parametrize("name", EXPECTED_MODELS)
def test_model_file_exists_and_is_not_empty(name):
    path = require_model(name)
    assert path.stat().st_size > 0


def test_verify_models_loads_all_six_read_only():
    for name in EXPECTED_MODELS:
        require_model(name)
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in MODEL_DIR.glob("*.joblib")}
    mtimes = {p.name: p.stat().st_mtime_ns for p in MODEL_DIR.glob("*.joblib")}

    report = ps.verify_models()

    failures = {e["model"]: e["error"] for e in report if not e["ok"]}
    assert not failures, failures
    assert len(report) == 6
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in MODEL_DIR.glob("*.joblib")}
    assert before == after, "model artifacts must not be modified"
    assert mtimes == {p.name: p.stat().st_mtime_ns for p in MODEL_DIR.glob("*.joblib")}
    assert ps._model_cache == {}, "verification must not populate the inference cache"


def test_model_dir_is_absolute():
    assert ps.MODEL_DIR.is_absolute()
    assert ps.MODEL_DIR == PROJECT_ROOT / "ml_models" / "saved_models"


# ---------------- cache ----------------

def test_model_is_loaded_once_and_cached(monkeypatch):
    require_model("truck_xgboost.joblib")
    calls = []
    real_load = joblib.load

    def counting_load(path, *args, **kwargs):
        calls.append(path)
        return real_load(path, *args, **kwargs)

    monkeypatch.setattr(ps.joblib, "load", counting_load)
    first = ps.get_model("truck", "xgboost")
    second = ps.get_model("truck", "xgboost")
    assert first is second
    assert len(calls) == 1

    ps.clear_model_cache()
    ps.get_model("truck", "xgboost")
    assert len(calls) == 2


# ---------------- validation ----------------

def test_unsupported_domain():
    with pytest.raises(ps.PredictionInputError, match="Unsupported vehicle domain"):
        ps.predict_vehicle_failure("V", "C", "boat", "xgboost", {})


def test_unsupported_model_type():
    with pytest.raises(ps.PredictionInputError, match="Unsupported model type"):
        ps.predict_vehicle_failure("V", "C", "ev", "svm", sample_row("ev"))


def test_missing_sensor_features_are_listed():
    data = sample_row("aircraft")
    del data["oil_pressure_psi"], data["speed_kmh"]
    with pytest.raises(ps.PredictionInputError) as info:
        ps.predict_vehicle_failure("V", "C", "aircraft", "random_forest", data)
    assert "oil_pressure_psi" in str(info.value) and "speed_kmh" in str(info.value)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "abc", None, True])
def test_non_finite_or_non_numeric_values_rejected(bad):
    data = sample_row("truck")
    data["engine_rpm"] = bad
    with pytest.raises(ps.PredictionInputError, match="engine_rpm"):
        ps.validate_sensor_data("truck", data)


def test_extra_sensor_fields_are_ignored():
    data = sample_row("ev")
    values = ps.validate_sensor_data("ev", {**data, "unrelated_sensor": 1.0})
    assert set(values) == set(ps.DOMAIN_FEATURES["ev"])


# ---------------- prediction ----------------

@pytest.mark.parametrize("domain", ["aircraft", "truck", "ev"])
@pytest.mark.parametrize("model_type", ["random_forest", "xgboost"])
def test_prediction_structure_and_class_one_probability(domain, model_type):
    require_model(f"{domain}_{model_type}.joblib")
    data = sample_row(domain, target_value=1)

    result = ps.predict_vehicle_failure("VEH-1", "COMP-1", domain, model_type, data)

    assert set(result) == {
        "vehicle_id", "component_id", "domain", "model_type",
        "failure_prediction", "failure_probability", "prediction_status", "message",
    }
    assert result["failure_prediction"] in (0, 1)
    assert 0.0 <= result["failure_probability"] <= 1.0
    assert result["prediction_status"] == ("HIGH_RISK" if result["failure_prediction"] == 1 else "NORMAL")

    # Independently compute P(class 1) with the model's own feature order.
    model = ps.get_model(domain, model_type)
    order = [str(f) for f in model.feature_names_in_]
    frame = pd.DataFrame([data])[order]
    index = [int(c) for c in model.classes_].index(1)
    expected = float(model.predict_proba(frame)[0][index])
    assert result["failure_probability"] == round(expected, 4)
    assert result["failure_prediction"] == int(model.predict(frame)[0])


def test_feature_order_of_input_does_not_matter():
    require_model("ev_random_forest.joblib")
    data = sample_row("ev", target_value=1)
    reversed_data = dict(reversed(list(data.items())))
    a = ps.predict_vehicle_failure("V", "C", "ev", "random_forest", data)
    b = ps.predict_vehicle_failure("V", "C", "ev", "random_forest", reversed_data)
    assert a == b


# ---------------- artifact error handling ----------------

def test_missing_model_file(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    with pytest.raises(ps.ModelNotFoundError, match="aircraft_xgboost.joblib"):
        ps.get_model("aircraft", "xgboost")


def test_empty_model_file(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    (tmp_path / "aircraft_xgboost.joblib").write_bytes(b"")
    with pytest.raises(ps.ModelLoadError, match="empty"):
        ps.get_model("aircraft", "xgboost")


def test_corrupted_model_file(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    (tmp_path / "aircraft_xgboost.joblib").write_bytes(b"this is not a pickle")
    with pytest.raises(ps.ModelLoadError, match="aircraft_xgboost.joblib"):
        ps.get_model("aircraft", "xgboost")


def test_truncated_model_file(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    real = (MODEL_DIR / "truck_random_forest.joblib").read_bytes()
    (tmp_path / "truck_random_forest.joblib").write_bytes(real[: len(real) // 3])
    with pytest.raises(ps.ModelLoadError):
        ps.get_model("truck", "random_forest")


@pytest.mark.parametrize("error", [
    ModuleNotFoundError("No module named 'sklearn.ensemble._forest_old'"),
    EOFError(),
    pickle.UnpicklingError("bad"),
])
def test_deserialisation_errors_are_explained(monkeypatch, tmp_path, error):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    (tmp_path / "ev_xgboost.joblib").write_bytes(b"x")

    def failing_load(*args, **kwargs):
        raise error

    monkeypatch.setattr(ps.joblib, "load", failing_load)
    with pytest.raises(ps.ModelLoadError, match="ev_xgboost.joblib"):
        ps.get_model("ev", "xgboost")


class FakeModel:
    def __init__(self, features, classes=(0, 1)):
        self.feature_names_in_ = np.array(features)
        self.classes_ = np.array(classes)

    def predict(self, frame):
        return np.array([1])

    def predict_proba(self, frame):
        return np.array([[0.2, 0.8]])


def test_feature_mismatch_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    (tmp_path / "ev_xgboost.joblib").write_bytes(b"x")
    monkeypatch.setattr(ps.joblib, "load", lambda *a, **k: FakeModel(["a", "b"]))
    with pytest.raises(ps.ModelFeatureMismatchError):
        ps.get_model("ev", "xgboost")


def test_model_without_failure_class_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(ps, "MODEL_DIR", tmp_path)
    (tmp_path / "ev_xgboost.joblib").write_bytes(b"x")
    monkeypatch.setattr(
        ps.joblib, "load",
        lambda *a, **k: FakeModel(ps.DOMAIN_FEATURES["ev"], classes=(0, 2)),
    )
    with pytest.raises(ps.ModelLoadError, match="failure class 1"):
        ps.get_model("ev", "xgboost")


def test_probability_uses_class_one_column_even_if_reordered(monkeypatch):
    model = FakeModel(ps.DOMAIN_FEATURES["truck"], classes=(1, 0))
    monkeypatch.setattr(ps, "get_model", lambda d, m: model)
    result = ps.predict_vehicle_failure("V", "C", "truck", "xgboost", sample_row("truck"))
    assert result["failure_probability"] == 0.2  # column of class 1, not index 1
