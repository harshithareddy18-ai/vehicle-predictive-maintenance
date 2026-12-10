import pytest

from preprocessing import validate_datasets as vd
from tests.conftest import PROJECT_ROOT


@pytest.mark.parametrize("relative_path", sorted(vd.EXPECTED_FILES))
def test_csv_exists_non_empty_and_readable(relative_path):
    report = vd.FileReport(relative_path)
    df = vd.read_csv_checked(relative_path, report)
    assert report.ok, report.errors
    assert df is not None and len(df) > 0
    missing = [c for c in vd.EXPECTED_FILES[relative_path] if c not in df.columns]
    assert not missing


def test_full_dataset_validation_passes():
    reports = vd.validate_all()
    problems = {r.path: r.errors for r in reports if not r.ok}
    assert not problems, problems


@pytest.mark.parametrize("domain", ["aircraft", "truck", "ev"])
def test_training_target_is_binary_with_both_classes(domain):
    import pandas as pd
    df = pd.read_csv(PROJECT_ROOT / "ml_models" / "data" / f"{domain}_data.csv")
    assert set(df[vd.TARGET].unique()) == {0, 1}


def test_empty_csv_is_reported(monkeypatch, tmp_path):
    (tmp_path / "empty.csv").write_text("")
    monkeypatch.setattr(vd, "PROJECT_ROOT", tmp_path)
    report = vd.FileReport("empty.csv")
    assert vd.read_csv_checked("empty.csv", report) is None
    assert not report.ok and "empty" in report.errors[0]


def test_missing_csv_is_reported(monkeypatch, tmp_path):
    monkeypatch.setattr(vd, "PROJECT_ROOT", tmp_path)
    report = vd.FileReport("nope.csv")
    assert vd.read_csv_checked("nope.csv", report) is None
    assert "not found" in report.errors[0]
