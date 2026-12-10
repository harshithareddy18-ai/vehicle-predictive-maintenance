"""The scripts that could overwrite models/data must refuse by default.

Each test replaces the expensive/destructive step with a function that fails
loudly, so even if a guard were broken nothing would be trained or written.
"""

import importlib.util
import sys

import pytest

from tests.conftest import EXPECTED_MODELS, MODEL_DIR, PROJECT_ROOT


def load_script(relative_path, name):
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def must_not_run(*args, **kwargs):
    raise AssertionError("destructive step was reached")


def test_train_refuses_to_overwrite_existing_models(monkeypatch, capsys):
    if not all((MODEL_DIR / name).exists() for name in EXPECTED_MODELS):
        pytest.skip("saved models missing; guard only applies when they exist")
    train = load_script("ml_models/train.py", "train_under_test")
    monkeypatch.setattr(train, "train_domain", must_not_run)
    monkeypatch.setattr(train.joblib, "dump", must_not_run)
    monkeypatch.setattr(sys, "argv", ["train.py"])
    with pytest.raises(SystemExit) as info:
        train.main()
    assert info.value.code == 1
    assert "Refusing to retrain" in capsys.readouterr().out
    assert len(train.existing_model_files()) == 6


def test_prepare_data_does_not_overwrite_existing_csvs(monkeypatch, capsys):
    prepare = load_script("ml_models/prepare_data.py", "prepare_under_test")
    monkeypatch.setattr(prepare, "load_telemetry", must_not_run)
    monkeypatch.setattr(prepare.pd.DataFrame, "to_csv", must_not_run)
    monkeypatch.setattr(prepare, "client", type("C", (), {"close": lambda self: None})())
    monkeypatch.setattr(sys, "argv", ["prepare_data.py"])
    prepare.main()
    assert capsys.readouterr().out.count("already exists") == 3
