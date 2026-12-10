"""
Read-only verification of the six saved ML models.

Loads each artifact in ml_models/saved_models/, checks that it is a fitted
classifier with failure class 1 and the expected sensor features, and prints
the installed library versions. Does NOT save, retrain or modify anything.

Usage (from any directory):
    python ml_models/verify_models.py
"""

import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.predictive_service import verify_models  # noqa: E402


def library_versions():
    result = {}
    for package in ("scikit-learn", "xgboost", "numpy", "joblib", "pandas"):
        try:
            result[package] = version(package)
        except PackageNotFoundError:
            result[package] = "NOT INSTALLED"
    return result


def main() -> int:
    print(f"Python {sys.version.split()[0]}")
    for package, installed in library_versions().items():
        print(f"  {package:<13} {installed}")
    print()

    report = verify_models()
    for entry in report:
        if entry["ok"]:
            print(f"[OK  ] {entry['model']:<24} {entry['type']:<24} {entry['size_bytes']:>9} bytes")
        else:
            print(f"[FAIL] {entry['model']:<24} {entry['error']}")

    failed = sum(not e["ok"] for e in report)
    print(f"\n{len(report) - failed}/{len(report)} models loaded successfully (read-only).")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
