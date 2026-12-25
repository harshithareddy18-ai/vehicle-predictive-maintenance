"""Shared fixtures for the platform suites (disposable databases only).

Import with ``from tests.platform_support import *`` inside test_platform_*.py.
Every test creates its own users and vehicles with unique names, so tests are
independent and can run in any order on the same disposable database.
"""

from __future__ import annotations

import uuid

import pytest

from tests.conftest import PLATFORM

pytestmark = pytest.mark.skipif(not PLATFORM, reason="set VPM_PLATFORM_TEST=1 (see scripts/run_platform_tests.sh)")

ADMIN_EMAIL = "platform-admin@vpm-test.local"
ADMIN_PASSWORD = "Admin-Test-Password-1"
PASSWORD = "Owner-Test-Password-1"


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="session")
def platform_db():
    """Apply migrations to the disposable database and ensure one Admin exists."""
    from sqlalchemy import text

    from backend.auth.bootstrap_admin import create_first_admin
    from backend.database.migrate import apply_migrations, status
    from backend.database.mongodb import db as mongo
    from backend.database.postgresql import SessionLocal, engine

    with engine.connect() as connection:
        name = connection.execute(text("SELECT current_database()")).scalar_one()
        assert "test" in name, "refusing to run against a non-test database"
        if connection.execute(text("SELECT to_regclass('public.vehicle')")).scalar_one() is None:
            pytest.exit("The disposable database has no base schema; see scripts/run_platform_tests.sh")
    apply_migrations(engine)
    assert all(m["state"] == "applied" for m in status(engine))

    session = SessionLocal()
    try:
        exists = session.execute(text("SELECT 1 FROM users WHERE lower(email) = :e"),
                                 {"e": ADMIN_EMAIL}).first()
        if not exists:
            create_first_admin(session, ADMIN_EMAIL, ADMIN_PASSWORD, "Platform Test Admin")
            session.commit()
    finally:
        session.close()
    assert mongo.name.endswith("_test")
    mongo["telemetry_records"].create_index("record_id", unique=True)
    mongo["telemetry_records"].create_index([("vehicle_id", 1), ("timestamp", 1)])
    return engine


@pytest.fixture
def client(platform_db, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.auth.routes import reset_rate_limits
    from backend.main import app

    monkeypatch.setenv("VPM_UPLOAD_DIR", str(tmp_path / "uploads"))
    reset_rate_limits()
    with TestClient(app) as test_client:
        yield test_client
    reset_rate_limits()


@pytest.fixture
def sql(platform_db):
    """Run a read query on the disposable database: sql("SELECT ...", k=v)."""
    from sqlalchemy import text

    def run(query: str, **params):
        with platform_db.connect() as connection:
            return [dict(r) for r in connection.execute(text(query), params).mappings()]
    return run


def login(client, email: str, password: str) -> dict:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def admin(client):
    return login(client, ADMIN_EMAIL, ADMIN_PASSWORD)


@pytest.fixture
def make_user(client, admin):
    """Create an active user through the Admin API and return (headers, user)."""
    def create(role: str = "VEHICLE_OWNER", name: str = "Test User"):
        email = f"{unique(role.lower())}@vpm-test.local"
        response = client.post("/admin/users", headers=admin, json={
            "email": email, "full_name": name, "role": role, "initial_password": PASSWORD})
        assert response.status_code == 201, response.text
        return login(client, email, PASSWORD), response.json()
    return create


@pytest.fixture
def owner(make_user):
    return make_user("VEHICLE_OWNER", "Olivia Owner")


@pytest.fixture
def register_vehicle(client):
    def register(headers, category: str = "truck", **overrides):
        body = {"category": category, "registration_no": unique("REG").upper(),
                "manufacturer": "TestMake", "model_name": "T1", "manufacturing_year": 2022, **overrides}
        response = client.post("/owner/vehicles", headers=headers, json=body)
        assert response.status_code == 201, response.text
        return response.json()
    return register


def sample(client, headers, category: str, scenario: str = "normal") -> bytes:
    response = client.get(f"/telemetry/samples/{category}", params={"scenario": scenario}, headers=headers)
    assert response.status_code == 200
    return response.content


def upload(client, headers, vehicle_id: str, content: bytes, filename: str = "telemetry.csv"):
    return client.post(f"/vehicles/{vehicle_id}/uploads", headers=headers,
                       files={"file": (filename, content, "text/csv")})


def upload_and_process(client, headers, vehicle_id: str, content: bytes, model_type: str = "xgboost"):
    created = upload(client, headers, vehicle_id, content)
    assert created.status_code == 201, created.text
    assert created.json()["status"] == "VALIDATED", created.json()["errors"]
    processed = client.post(f"/vehicles/{vehicle_id}/uploads/{created.json()['upload_id']}/process",
                            headers=headers, json={"model_type": model_type})
    assert processed.status_code == 200, processed.text
    return created.json(), processed.json()


@pytest.fixture
def legacy_prediction(platform_db):
    """Insert a pre-platform prediction (risk_score only: NULL risk_level, health_score and assessment),
    the shape every prediction made before migration 002 has. Disposable database only."""
    from sqlalchemy import text

    def insert(vehicle_id: str, risk_score: float = 0.0049, model_name: str = "truck_random_forest") -> int:
        with platform_db.begin() as connection:
            return connection.execute(text("""
                INSERT INTO prediction (vehicle_id, model_id, risk_score, predicted_failure, confidence, predicted_at)
                SELECT v.vehicle_id, m.model_id, :score, 'No Failure', 1 - :score, CURRENT_TIMESTAMP
                FROM vehicle v, ml_model m
                WHERE v.source_vehicle_id = :vid AND m.model_name = :model
                RETURNING prediction_id
            """), {"vid": vehicle_id, "score": risk_score, "model": model_name}).scalar_one()
    return insert
