"""API tests with fake database sessions: no real database is touched."""

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError
from sqlalchemy.exc import OperationalError

from backend import main
from backend.auth.security import AuthenticatedUser, require_any_role
from backend.database.postgresql import get_db
from backend.predictive_service import DOMAIN_FEATURES, ModelNotFoundError


class FakeResult:
    def __init__(self, row=None, rows=None):
        self._row, self._rows = row, rows or []

    def fetchone(self):
        return self._row

    def mappings(self):
        return self

    def all(self):
        return self._rows


class FakeSession:
    def __init__(self, result=None, error=None):
        self.result, self.error = result or FakeResult(), error
        self.executed, self.commits, self.rollbacks, self.closed = [], 0, 0, False

    def execute(self, statement, params=None):
        self.executed.append((str(statement), params))
        if self.error:
            raise self.error
        return self.result

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


class FakeCollection:
    def __init__(self, error=None):
        self.error, self.inserted = error, []

    def insert_one(self, document):
        if self.error:
            raise self.error
        self.inserted.append(document)


class FakeMongoDB:
    def __init__(self, error=None):
        self.collection = FakeCollection(error)

    def __getitem__(self, name):
        assert name == "prediction_events"
        return self.collection


def db_error():
    return OperationalError("SELECT 1", {}, Exception("connection refused"))


ADMIN = AuthenticatedUser(1, "admin@example.test", "ADMIN", "Admin", None)


def stored_row(prediction_id):
    """Row returned by INSERT_PREDICTION: prediction id + vehicle context."""
    return (prediction_id, 10, None, None, "REG-1", 20)


@pytest.fixture
def make_client(monkeypatch):
    calls = {"alerts": [], "recommendations": []}
    monkeypatch.setattr(main.notifications, "create_risk_alerts",
                        lambda db, **kw: calls["alerts"].append(kw) or 0)
    monkeypatch.setattr(main.store_predictions, "insert_recommendations",
                        lambda db, pid, items: calls["recommendations"].append((pid, items)))

    def factory(session=None, mongo_ok=True, mongo_error=None, user=ADMIN):
        session = session or FakeSession()
        session.calls = calls
        main.app.dependency_overrides[get_db] = lambda: session
        if user is not None:
            main.app.dependency_overrides[require_any_role] = lambda: user
        fake_mongo = FakeMongoDB(mongo_error)
        monkeypatch.setattr(main, "db", fake_mongo)
        monkeypatch.setattr(
            main, "check_mongodb",
            lambda: (mongo_ok, "connected" if mongo_ok else "unavailable"),
        )
        return TestClient(main.app), session, fake_mongo
    yield factory
    main.app.dependency_overrides.clear()


def payload(domain="truck", model_type="xgboost", **overrides):
    data = {
        "vehicle_id": "TRUCK-001",
        "component_id": "TRUCK-001-C1",
        "domain": domain,
        "model_type": model_type,
        "sensor_data": {f: 1.0 for f in DOMAIN_FEATURES.get(domain, DOMAIN_FEATURES["truck"])},
    }
    data.update(overrides)
    return data


@pytest.fixture
def fake_prediction(monkeypatch):
    def fake(vehicle_id, component_id, domain, model_type, sensor_data):
        return {
            "vehicle_id": vehicle_id, "component_id": component_id,
            "domain": domain, "model_type": model_type,
            "failure_prediction": 1, "failure_probability": 0.9,
            "prediction_status": "HIGH_RISK", "message": "m",
        }
    monkeypatch.setattr(main, "predict_vehicle_failure", fake)


# ---------------- basic endpoints ----------------

def test_root(make_client):
    client, _, _ = make_client()
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["supported_domains"] == ["aircraft", "truck", "ev"]


def test_swagger_and_openapi(make_client):
    client, _, _ = make_client()
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/", "/health", "/predict", "/predictions/{vehicle_id}"} <= set(paths)


# ---------------- health ----------------

def test_health_ok(make_client):
    client, session, _ = make_client()
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
    assert "SELECT 1" in session.executed[0][0]


def test_health_postgres_down(make_client):
    client, _, _ = make_client(session=FakeSession(error=db_error()))
    response = client.get("/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["postgresql"].startswith("unavailable")
    assert body["mongodb"] == "connected"


def test_health_mongo_down(make_client):
    client, _, _ = make_client(mongo_ok=False)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["mongodb"] == "unavailable"
    assert response.json()["postgresql"] == "connected"


# ---------------- request validation ----------------

@pytest.mark.parametrize("override", [
    {"domain": "boat"},
    {"model_type": "svm"},
    {"vehicle_id": ""},
    {"sensor_data": {"speed_kmh": "fast"}},
    {"unexpected_field": 1},
])
def test_invalid_requests_rejected(make_client, override):
    client, session, _ = make_client()
    response = client.post("/predict", json=payload(**override))
    assert response.status_code == 422
    assert session.executed == []


def test_missing_sensor_features_returns_clear_400(make_client):
    client, session, _ = make_client()
    body = payload()
    del body["sensor_data"]["engine_rpm"]
    response = client.post("/predict", json=body)
    assert response.status_code == 400
    assert "engine_rpm" in response.json()["detail"]
    assert session.executed == []


# ---------------- prediction storage ----------------

def test_predict_success_stores_in_postgres_and_mongo(make_client, fake_prediction):
    session = FakeSession(result=FakeResult(row=stored_row(123)))
    client, _, mongo = make_client(session=session)
    response = client.post("/predict", json=payload())
    assert response.status_code == 200
    assert response.json()["failure_probability"] == 0.9
    sql, params = session.executed[0]
    assert ":source_vehicle_id" in sql and params["source_vehicle_id"] == "TRUCK-001"
    assert params["model_name"] == "truck_xgboost"
    assert params["predicted_failure"] == "1"
    assert session.commits == 1 and session.rollbacks == 0
    assert mongo.collection.inserted[0]["postgres_prediction_id"] == 123
    # platform fields: risk band, requester and alert creation
    assert params["requested_by"] == ADMIN.user_id
    assert params["risk_level"] == "CRITICAL"  # 0.9 >= critical threshold
    assert response.json()["risk_level"] == "CRITICAL"
    assert session.calls["alerts"][0]["prediction_id"] == 123


def test_predict_requires_authentication(make_client):
    client, session, _ = make_client(user=None)
    response = client.post("/predict", json=payload())
    assert response.status_code == 401
    assert client.get("/predictions/EV-001").status_code == 401


def test_predict_is_scoped_to_the_caller(make_client, fake_prediction):
    owner = AuthenticatedUser(5, "o@example.test", "VEHICLE_OWNER", "O", "ACTIVE")
    session = FakeSession(result=FakeResult(row=None))
    client, _, _ = make_client(session=session, user=owner)
    response = client.post("/predict", json=payload())
    assert response.status_code == 404
    sql, params = session.executed[0]
    assert "vehicle_user_assignments" in sql and params["scope_user_id"] == 5


def test_real_model_prediction_through_api(make_client):
    session = FakeSession(result=FakeResult(row=stored_row(1)))
    client, _, _ = make_client(session=session)
    response = client.post("/predict", json=payload(domain="aircraft", model_type="random_forest"))
    assert response.status_code == 200
    body = response.json()
    assert body["domain"] == "aircraft" and 0 <= body["failure_probability"] <= 1


def test_mongo_failure_does_not_invalidate_stored_prediction(make_client, fake_prediction):
    session = FakeSession(result=FakeResult(row=stored_row(7)))
    client, _, _ = make_client(
        session=session, mongo_error=ServerSelectionTimeoutError("down")
    )
    response = client.post("/predict", json=payload())
    assert response.status_code == 200
    assert session.commits == 1 and session.rollbacks == 0


def test_unknown_vehicle_returns_404_and_rolls_back(make_client, fake_prediction):
    session = FakeSession(result=FakeResult(row=None))
    client, _, mongo = make_client(session=session)
    response = client.post("/predict", json=payload())
    assert response.status_code == 404
    assert session.commits == 0 and session.rollbacks == 1
    assert mongo.collection.inserted == []


def test_postgres_error_returns_503_and_rolls_back(make_client, fake_prediction):
    session = FakeSession(error=db_error())
    client, _, _ = make_client(session=session)
    response = client.post("/predict", json=payload())
    assert response.status_code == 503
    assert session.rollbacks == 1
    assert "test_pass" not in response.text


def test_model_unavailable_returns_503(make_client, monkeypatch):
    def missing(**kwargs):
        raise ModelNotFoundError("Model file not found: truck_xgboost.joblib")
    monkeypatch.setattr(main, "predict_vehicle_failure", missing)
    client, session, _ = make_client()
    response = client.post("/predict", json=payload())
    assert response.status_code == 503
    assert "truck_xgboost.joblib" in response.json()["detail"]
    assert session.executed == []


# ---------------- history ----------------

def test_prediction_history(make_client):
    rows = [{"prediction_id": 1, "vehicle_id": "EV-001", "model_name": "ev_xgboost",
             "predicted_failure": "0", "risk_score": 0.1, "confidence": 0.9,
             "predicted_at": "2026-01-01T00:00:00"}]
    session = FakeSession(result=FakeResult(rows=rows))
    client, _, _ = make_client(session=session)
    response = client.get("/predictions/EV-001")
    assert response.status_code == 200
    assert response.json()["total_predictions"] == 1
    assert session.executed[0][1] == {"vehicle_id": "EV-001"}  # admin: no scope params


def test_prediction_history_db_error(make_client):
    client, _, _ = make_client(session=FakeSession(error=db_error()))
    response = client.get("/predictions/EV-001")
    assert response.status_code == 503


def test_get_db_closes_session(monkeypatch):
    from backend.database import postgresql

    session = FakeSession()
    monkeypatch.setattr(postgresql, "SessionLocal", lambda: session)
    generator = postgresql.get_db()
    assert next(generator) is session
    with pytest.raises(StopIteration):
        next(generator)
    assert session.closed
