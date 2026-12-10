"""Read-only checks against the live databases.

Skipped unless VPM_INTEGRATION=1. Only SELECT, EXPLAIN (without ANALYZE,
so nothing is executed) and ping are used: no data is written.
"""

import pytest
from sqlalchemy import inspect, text

from tests.conftest import INTEGRATION

pytestmark = pytest.mark.skipif(
    not INTEGRATION, reason="set VPM_INTEGRATION=1 to run read-only live database checks"
)

EXPECTED_TABLES = {
    "vehicle_type", "vehicle", "component", "maintenance_record",
    "failure_record", "dataset", "ml_model", "prediction", "recommendation",
}
EXPECTED_MODELS = {
    f"{d}_{m}" for d in ("aircraft", "truck", "ev") for m in ("random_forest", "xgboost")
}


def test_postgres_select_1():
    from backend.database.postgresql import check_postgres
    ok, message = check_postgres()
    assert ok, message


def test_mongodb_ping():
    from backend.database.mongodb import check_mongodb
    ok, message = check_mongodb()
    assert ok, message


def test_expected_tables_and_source_id_columns():
    from backend.database.postgresql import engine
    inspector = inspect(engine)
    assert EXPECTED_TABLES <= set(inspector.get_table_names())
    for table, column in [
        ("vehicle", "source_vehicle_id"),
        ("component", "source_component_id"),
        ("vehicle_type", "source_vehicle_type_id"),
    ]:
        assert column in {c["name"] for c in inspector.get_columns(table)}


def test_all_six_models_registered():
    from backend.database.postgresql import engine
    with engine.connect() as connection:
        names = set(connection.execute(text("SELECT model_name FROM ml_model")).scalars())
    assert EXPECTED_MODELS <= names


def test_prediction_insert_statement_matches_schema():
    """EXPLAIN plans the INSERT without executing it."""
    from backend.database.postgresql import engine
    from backend.main import INSERT_PREDICTION
    params = {
        "risk_score": 0.5, "predicted_failure": "0", "confidence": 0.5,
        "predicted_at": None, "source_vehicle_id": "__none__",
        "source_component_id": "__none__", "model_name": "__none__",
        "requested_by": None, "risk_level": "MODERATE", "health_score": 50.0, "assessment": None,
    }
    statement = INSERT_PREDICTION.text.replace("{scope}", "FALSE")
    with engine.connect() as connection:
        plan = connection.execute(text("EXPLAIN " + statement), params).all()
        connection.rollback()
    assert plan


def test_api_health_and_history_live():
    """Read-only: an Admin identity is injected, so no session row is written."""
    from fastapi.testclient import TestClient
    from backend.auth.security import AuthenticatedUser, require_any_role
    from backend.main import app
    app.dependency_overrides[require_any_role] = lambda: AuthenticatedUser(0, "readonly@test", "ADMIN", None, None)
    try:
        client = TestClient(app)
        assert client.get("/health").status_code == 200
        response = client.get("/predictions/AIRCRAFT-001")
        assert response.status_code == 200
        assert response.json()["vehicle_id"] == "AIRCRAFT-001"
        assert all("risk_level" in p for p in response.json()["predictions"])
    finally:
        app.dependency_overrides.clear()


def test_platform_migrations_applied_live():
    from backend.database.migrate import status
    from backend.database.postgresql import engine
    assert [m["state"] for m in status(engine)] == ["applied", "applied"]
