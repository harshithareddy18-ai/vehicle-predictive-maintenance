"""Role-based platform API tests. Disposable databases only (VPM_PLATFORM_TEST=1)."""

from __future__ import annotations

import pytest

from tests.platform_support import *  # noqa: F401,F403  (fixtures and helpers)
from tests.platform_support import (
    ADMIN_EMAIL, PASSWORD, login, pytestmark, sample, unique, upload, upload_and_process,
)

pytestmark = pytestmark  # skip unless VPM_PLATFORM_TEST=1


# ====================================================================== auth

def test_login_success_and_profile(client, owner):
    headers, user = owner
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role_label"] == "Vehicle Owner" and me.json()["email"] == user["email"]


def test_invalid_credentials_use_one_generic_message(client, owner):
    _, user = owner
    wrong = client.post("/auth/login", json={"email": user["email"], "password": "Wrong-Password-123"})
    unknown = client.post("/auth/login", json={"email": "nobody@vpm-test.local", "password": "Wrong-Password-123"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid email or password."}


def test_login_rate_limited(client):
    for _ in range(8):
        client.post("/auth/login", json={"email": "victim@vpm-test.local", "password": "x"})
    assert client.post("/auth/login", json={"email": "victim@vpm-test.local", "password": "x"}).status_code == 429


def test_passwords_are_stored_hashed(owner, sql):
    _, user = owner
    stored = sql("SELECT password_hash FROM users WHERE user_id = :id", id=user["user_id"])[0]["password_hash"]
    assert stored.startswith("scrypt$") and PASSWORD not in stored


def test_logout_revokes_token(client, owner):
    headers, _ = owner
    assert client.post("/auth/logout", headers=headers).status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_forgot_password_does_not_reveal_accounts(client, owner, admin):
    _, user = owner
    known = client.post("/auth/forgot-password", json={"email": user["email"]})
    unknown = client.post("/auth/forgot-password", json={"email": "missing@vpm-test.local"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    titles = [n for n in client.get("/notifications", headers=admin).json()["notifications"]
              if n["notification_type"] == "PASSWORD_RESET_REQUEST" and user["email"] in n["message"]]
    assert len(titles) == 1


def test_self_registered_owner_needs_approval(client, admin):
    email = f"{unique('self')}@vpm-test.local"
    response = client.post("/auth/register", json={"full_name": "Sam Self", "email": email, "password": PASSWORD})
    assert response.status_code == 202 and response.json()["status"] == "PENDING_APPROVAL"
    headers = login(client, email, PASSWORD)
    assert client.get("/owner/vehicles", headers=headers).status_code == 403
    user_id = client.get("/auth/me", headers=headers).json()["user_id"]
    approved = client.post(f"/admin/users/{user_id}/owner-status", headers=admin, json={"account_status": "ACTIVE"})
    assert approved.status_code == 200
    headers = login(client, email, PASSWORD)  # status change revoked nothing for ACTIVE; fresh token anyway
    assert client.get("/owner/vehicles", headers=headers).status_code == 200


def test_change_password_signs_out_everywhere(client, owner):
    headers, user = owner
    new = "Brand-New-Password-9"
    response = client.post("/auth/change-password", headers=headers,
                           json={"current_password": PASSWORD, "new_password": new})
    assert response.status_code == 204
    assert client.get("/auth/me", headers=headers).status_code == 401
    login(client, user["email"], new)


# ====================================================================== RBAC

@pytest.mark.parametrize("path", ["/admin/overview", "/admin/users", "/fleet/overview", "/owner/vehicles",
                                  "/vehicles", "/notifications"])
def test_unauthenticated_requests_rejected(client, path):
    assert client.get(path).status_code == 401


def test_roles_cannot_use_other_dashboards(client, owner, make_user):
    owner_headers, _ = owner
    manager_headers, _ = make_user("FLEET_OPERATOR", "Mia Manager")
    assert client.get("/admin/users", headers=owner_headers).status_code == 403
    assert client.get("/fleet/overview", headers=owner_headers).status_code == 403
    assert client.get("/admin/users", headers=manager_headers).status_code == 403
    assert client.get("/owner/vehicles", headers=manager_headers).status_code == 403
    assert client.post("/admin/users", headers=owner_headers, json={}).status_code in (403, 422)


def test_owner_cannot_create_admins(client, admin):
    response = client.post("/admin/users", headers=admin, json={
        "email": f"{unique('x')}@vpm-test.local", "full_name": "Eve", "role": "ADMIN",
        "initial_password": PASSWORD})
    assert response.status_code == 422  # only FLEET_OPERATOR / VEHICLE_OWNER can be created


# ====================================================================== vehicles

def test_owner_registers_vehicle_awaiting_telemetry(client, owner, register_vehicle, admin):
    headers, user = owner
    vehicle = register_vehicle(headers, "ev")
    assert vehicle["vehicle_id"].startswith("EV-U")
    assert vehicle["prediction_status"] == "Awaiting Telemetry Data"
    assert vehicle["owner_user_id"] == user["user_id"]
    assert vehicle["latest_risk_level"] is None
    admin_view = client.get(f"/vehicles/{vehicle['vehicle_id']}", headers=admin).json()
    assert admin_view["owner_email"] == user["email"]
    assert admin_view["components"][0]["component_id"] == f"{vehicle['vehicle_id']}-C1"


def test_duplicate_registration_rejected(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    again = client.post("/owner/vehicles", headers=headers, json={
        "category": "truck", "registration_no": vehicle["registration_no"].lower(),
        "manufacturer": "X", "model_name": "Y", "manufacturing_year": 2020})
    assert again.status_code == 409


def test_owner_cannot_see_another_owners_vehicle(client, owner, make_user, register_vehicle):
    headers, _ = owner
    other_headers, _ = make_user("VEHICLE_OWNER", "Other Owner")
    vehicle = register_vehicle(headers)
    vid = vehicle["vehicle_id"]
    for path in (f"/vehicles/{vid}", f"/vehicles/{vid}/predictions", f"/vehicles/{vid}/uploads",
                 f"/vehicles/{vid}/maintenance", f"/vehicles/{vid}/passport"):
        assert client.get(path, headers=other_headers).status_code == 404, path
    assert upload(client, other_headers, vid, b"timestamp\n").status_code == 404
    assert vid not in [v["vehicle_id"] for v in client.get("/vehicles", headers=other_headers).json()["vehicles"]]
    # existing dataset vehicles are not visible to owners either
    assert client.get("/vehicles/TRUCK-001", headers=headers).status_code == 404


# ====================================================================== CSV validation

@pytest.mark.parametrize("filename,content,expected", [
    ("data.txt", b"timestamp\n", "Only .csv"),
    ("data.csv", b"", "empty"),
    ("data.csv", b"\xff\xfe\x00bad", ""),
    ("data.csv", b"timestamp,speed_kmh\n2025-01-01T00:00:00,10\n", "Missing required"),
])
def test_malformed_files_rejected_without_crashing(client, owner, register_vehicle, filename, content, expected):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    response = upload(client, headers, vehicle["vehicle_id"], content, filename)
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "REJECTED" and body["can_process"] is False
    assert expected in " ".join(e["error"] for e in body["errors"])


def test_label_columns_rejected_to_prevent_leakage(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    lines = sample(client, headers, "truck").decode().splitlines()
    lines[0] += ",failure_within_next_24h"
    lines[1:] = [line + ",0" for line in lines[1:]]
    body = upload(client, headers, vehicle["vehicle_id"], "\n".join(lines).encode()).json()
    assert body["status"] == "REJECTED"
    assert "failure_within_next_24h" in " ".join(e["error"] for e in body["errors"])


def test_wrong_category_csv_gets_a_hint(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers, "truck")
    body = upload(client, headers, vehicle["vehicle_id"], sample(client, headers, "ev")).json()
    assert body["status"] == "REJECTED"
    assert "Electric Vehicle" in " ".join(e["error"] for e in body["errors"])


def test_bad_values_timestamps_and_duplicates_reported_per_row(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    lines = sample(client, headers, "truck").decode().splitlines()
    header = lines[0].split(",")
    bad_value = lines[2].split(",")
    bad_value[header.index("engine_rpm")] = "fast"
    bad_time = lines[3].split(",")
    bad_time[0] = "not-a-date"
    content = "\n".join([lines[0], lines[1], ",".join(bad_value), ",".join(bad_time), lines[1]]).encode()
    body = upload(client, headers, vehicle["vehicle_id"], content).json()
    errors = {e["row"]: e["error"] for e in body["errors"]}
    assert "engine_rpm must be numeric" in errors[3]
    assert "timestamp" in errors[4].lower()
    assert "Duplicate" in errors[5]
    assert body["duplicate_rows"] == 1 and body["status"] == "REJECTED"


def test_oversized_upload_rejected(client, owner, register_vehicle, monkeypatch):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    monkeypatch.setenv("UPLOAD_MAX_BYTES", "2048")
    response = upload(client, headers, vehicle["vehicle_id"], b"a" * 5000)
    assert response.status_code == 413


def test_valid_upload_previews_then_processes(client, owner, register_vehicle, sql, tmp_path):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    created = upload(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck"),
                     filename="../../etc/passwd.csv")
    body = created.json()
    assert body["status"] == "VALIDATED" and body["can_process"] and body["valid_rows"] == 6
    assert len(body["preview"]) == 6 and "engine_rpm" in body["preview"][0]
    assert body["original_filename"] == "passwd.csv"  # path components stripped
    row = sql("SELECT stored_filename FROM telemetry_upload WHERE upload_id = :id", id=body["upload_id"])[0]
    stored = tmp_path / "uploads" / row["stored_filename"]
    assert stored.is_file() and stored.name == f"{body['upload_id']}.csv"
    assert "stored_filename" not in client.get(
        f"/vehicles/{vehicle['vehicle_id']}/uploads/{body['upload_id']}", headers=headers).json()
    # nothing is scored before step 2
    assert client.get(f"/vehicles/{vehicle['vehicle_id']}", headers=headers).json()["latest_prediction"] is None


# ====================================================================== predictions

def test_processing_stores_prediction_health_and_recommendations(client, owner, register_vehicle, sql):
    headers, user = owner
    vehicle = register_vehicle(headers, "aircraft")
    created, processed = upload_and_process(client, headers, vehicle["vehicle_id"],
                                            sample(client, headers, "aircraft", "normal"), "random_forest")
    prediction = processed["prediction"]
    assert prediction["risk_level"] == "HEALTHY" and 0 <= prediction["health_score"] <= 100
    assert prediction["model_name"] == "aircraft_random_forest"
    assert prediction["upload_id"] == created["upload_id"]
    assert prediction["recommendations"], "a recommendation is always stored"
    assert "Not available" in prediction["assessment"]["component_level_prediction"]
    stored = sql("SELECT requested_by, owner_user_id, confidence FROM prediction WHERE prediction_id = :p",
                 p=prediction["prediction_id"])[0]
    assert stored["requested_by"] == user["user_id"] and stored["owner_user_id"] == user["user_id"]
    assert stored["confidence"] is None  # no confidence value is invented
    detail = client.get(f"/vehicles/{vehicle['vehicle_id']}", headers=headers).json()
    assert detail["prediction_status"].startswith("Healthy")


def test_processing_is_idempotent_and_rejects_reupload(client, owner, register_vehicle, sql):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    content = sample(client, headers, "truck")
    created, first = upload_and_process(client, headers, vehicle["vehicle_id"], content)
    again = client.post(f"/vehicles/{vehicle['vehicle_id']}/uploads/{created['upload_id']}/process",
                        headers=headers, json={"model_type": "xgboost"})
    assert again.status_code == 200 and again.json()["idempotent_replay"] is True
    assert again.json()["prediction"]["prediction_id"] == first["prediction"]["prediction_id"]
    count = sql("SELECT COUNT(*) AS n FROM prediction WHERE upload_id = :u", u=created["upload_id"])[0]["n"]
    assert count == 1
    duplicate = upload(client, headers, vehicle["vehicle_id"], content).json()
    assert duplicate["status"] == "REJECTED"
    assert "already processed" in " ".join(e["error"] for e in duplicate["errors"])


def test_overlapping_telemetry_rejected(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    content = sample(client, headers, "truck")
    upload_and_process(client, headers, vehicle["vehicle_id"], content)
    lines = content.decode().splitlines()
    overlap = "\n".join(lines[:3]).encode() + b"\n"  # 2 already-stored rows, different file hash
    body = upload(client, headers, vehicle["vehicle_id"], overlap).json()
    assert body["status"] == "REJECTED" and body["duplicate_rows"] == 2


def test_history_compares_with_previous_prediction(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers, "ev")
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "ev", "normal"))
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "ev", "failure"))
    history = client.get(f"/vehicles/{vehicle['vehicle_id']}/predictions", headers=headers).json()
    assert history["total"] == 2
    latest, previous = history["predictions"]
    assert latest["risk_level"] == "CRITICAL" and previous["risk_level"] == "HEALTHY"
    change = latest["change_from_previous"]
    assert change["risk_level_changed"] and change["risk_score_delta"] > 0.5
    assert change["health_score_delta"] < 0 and previous["change_from_previous"] is None


def test_telemetry_series_published_after_processing(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck"))
    series = client.get(f"/vehicles/{vehicle['vehicle_id']}/telemetry", headers=headers).json()
    assert series["total"] == 6 and series["readings"][0]["source_type"] == "REAL_CSV_UPLOAD"


def test_legacy_predict_scoped_for_owner(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    from backend.predictive_service import DOMAIN_FEATURES
    import csv
    import io
    row = next(csv.DictReader(io.StringIO(sample(client, headers, "truck").decode())))
    body = {"vehicle_id": vehicle["vehicle_id"], "component_id": f"{vehicle['vehicle_id']}-C1",
            "domain": "truck", "model_type": "xgboost",
            "sensor_data": {f: float(row[f]) for f in DOMAIN_FEATURES["truck"]}}
    response = client.post("/predict", headers=headers, json=body)
    assert response.status_code == 200 and response.json()["risk_level"] == "HEALTHY"
    body["vehicle_id"], body["component_id"] = "TRUCK-001", "TRUCK-001-C1"  # not this owner's
    assert client.post("/predict", headers=headers, json=body).status_code == 404
    history = client.get(f"/predictions/{vehicle['vehicle_id']}", headers=headers).json()
    assert history["total_predictions"] == 1


# ====================================================================== notifications

@pytest.fixture
def fleet_setup(client, admin, owner, make_user, register_vehicle):
    """Owner vehicle inside a fleet managed by a Fleet Manager."""
    owner_headers, owner_user = owner
    manager_headers, manager_user = make_user("FLEET_OPERATOR", "Mia Manager")
    fleet = client.post("/admin/fleets", headers=admin, json={"name": unique("Fleet")}).json()
    assert client.put(f"/admin/fleets/{fleet['fleet_id']}/managers/{manager_user['user_id']}",
                      headers=admin).status_code == 200
    vehicle = register_vehicle(owner_headers, "truck")
    assert client.put(f"/admin/vehicles/{vehicle['vehicle_id']}/fleet", headers=admin,
                      json={"fleet_id": fleet["fleet_id"]}).status_code == 200
    return {"owner": owner_headers, "owner_user": owner_user, "manager": manager_headers,
            "manager_user": manager_user, "fleet": fleet, "vehicle": vehicle}


def _alerts(client, headers, prediction_id):
    return [n for n in client.get("/notifications", headers=headers).json()["notifications"]
            if n["prediction_id"] == prediction_id]


def test_critical_prediction_alerts_owner_manager_and_admin_once(client, admin, fleet_setup):
    s = fleet_setup
    created, processed = upload_and_process(client, s["owner"], s["vehicle"]["vehicle_id"],
                                            sample(client, s["owner"], "truck", "failure"))
    pid = processed["prediction"]["prediction_id"]
    assert processed["prediction"]["risk_level"] == "CRITICAL"
    for headers in (s["owner"], s["manager"], admin):
        alerts = _alerts(client, headers, pid)
        assert len(alerts) == 1
        assert alerts[0]["severity"] == "CRITICAL" and alerts[0]["severity_label"] == "Critical"
        assert alerts[0]["vehicle_id"] == s["vehicle"]["vehicle_id"] and alerts[0]["recommended_action"]
    # replaying the processing must not duplicate alerts
    client.post(f"/vehicles/{s['vehicle']['vehicle_id']}/uploads/{created['upload_id']}/process",
                headers=s["owner"], json={"model_type": "xgboost"})
    assert len(_alerts(client, s["owner"], pid)) == 1


def test_healthy_prediction_creates_no_alert(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    _, processed = upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck"))
    assert processed["alerts_created"] == 0


def test_mark_read_and_read_all(client, fleet_setup, make_user):
    s = fleet_setup
    _, processed = upload_and_process(client, s["owner"], s["vehicle"]["vehicle_id"],
                                      sample(client, s["owner"], "truck", "failure"))
    alert = _alerts(client, s["owner"], processed["prediction"]["prediction_id"])[0]
    before = client.get("/notifications/unread-count", headers=s["owner"]).json()["unread_count"]
    stranger, _ = make_user("VEHICLE_OWNER", "Stranger")
    assert client.post(f"/notifications/{alert['notification_id']}/read", headers=stranger).status_code == 404
    read = client.post(f"/notifications/{alert['notification_id']}/read", headers=s["owner"])
    assert read.status_code == 200 and read.json()["unread_count"] == before - 1
    client.post("/notifications/read-all", headers=s["manager"])
    assert client.get("/notifications/unread-count", headers=s["manager"]).json()["unread_count"] == 0
    channels = client.get("/notifications", headers=s["owner"]).json()["delivery_channels"]
    assert channels["email"] == "not configured" and channels["sms"] == "not configured"


def test_risk_thresholds_classify_all_four_levels(monkeypatch):
    from backend.services import risk
    assert [risk.classify_risk(x) for x in (0.1, 0.5, 0.8, 0.95)] == ["HEALTHY", "MODERATE", "HIGH", "CRITICAL"]
    monkeypatch.setenv("RISK_MODERATE_THRESHOLD", "0.2")
    assert risk.classify_risk(0.25) == "MODERATE"
    monkeypatch.setenv("RISK_HIGH_THRESHOLD", "0.1")  # not increasing: rejected
    with pytest.raises(ValueError):
        risk.thresholds()


# ====================================================================== fleets

def test_fleet_manager_sees_only_assigned_fleets(client, admin, fleet_setup, owner, register_vehicle):
    s = fleet_setup
    outside = register_vehicle(s["owner"], "ev")  # not in any fleet
    vehicles = client.get("/fleet/vehicles", headers=s["manager"]).json()["vehicles"]
    ids = [v["vehicle_id"] for v in vehicles]
    assert ids == [s["vehicle"]["vehicle_id"]]
    assert client.get(f"/vehicles/{outside['vehicle_id']}", headers=s["manager"]).status_code == 404
    assert client.get("/vehicles/TRUCK-001", headers=s["manager"]).status_code == 404
    overview = client.get("/fleet/overview", headers=s["manager"]).json()
    assert overview["cards"]["total_vehicles"] == 1 and overview["cards"]["awaiting_telemetry"] == 1
    assert overview["fleets"][0]["fleet_id"] == s["fleet"]["fleet_id"]
    # deactivating the fleet removes access
    client.patch(f"/admin/fleets/{s['fleet']['fleet_id']}", headers=admin, json={"is_active": False})
    assert client.get("/fleet/vehicles", headers=s["manager"]).json()["vehicles"] == []


def test_fleet_filters(client, fleet_setup):
    s = fleet_setup
    upload_and_process(client, s["owner"], s["vehicle"]["vehicle_id"], sample(client, s["owner"], "truck", "failure"))
    get = lambda **p: client.get("/fleet/vehicles", headers=s["manager"], params=p).json()["total"]  # noqa: E731
    assert get(risk_level="CRITICAL") == 1 and get(risk_level="HEALTHY") == 0
    assert get(category="truck") == 1 and get(category="ev") == 0
    assert get(maintenance="required") == 1 and get(health="POOR") + get(health="CRITICAL") == 1


def test_only_fleet_managers_can_manage_fleets(client, admin, owner):
    _, owner_user = owner
    fleet = client.post("/admin/fleets", headers=admin, json={"name": unique("Fleet")}).json()
    response = client.put(f"/admin/fleets/{fleet['fleet_id']}/managers/{owner_user['user_id']}", headers=admin)
    assert response.status_code == 409
    duplicate = client.post("/admin/fleets", headers=admin, json={"name": fleet["name"].upper()})
    assert duplicate.status_code == 409


# ====================================================================== admin

def test_admin_user_management_and_audit(client, admin, owner):
    headers, user = owner
    renamed = client.patch(f"/admin/users/{user['user_id']}", headers=admin, json={"full_name": "Olivia Renamed"})
    assert renamed.status_code == 200 and renamed.json()["full_name"] == "Olivia Renamed"
    deactivated = client.patch(f"/admin/users/{user['user_id']}", headers=admin, json={"is_active": False})
    assert deactivated.json()["is_active"] is False
    assert client.get("/auth/me", headers=headers).status_code == 401  # sessions revoked
    assert client.post("/auth/login", json={"email": user["email"], "password": PASSWORD}).status_code == 401
    client.patch(f"/admin/users/{user['user_id']}", headers=admin, json={"is_active": True})
    reset = client.post(f"/admin/users/{user['user_id']}/reset-password", headers=admin,
                        json={"new_password": "Reset-By-Admin-42"})
    assert reset.status_code == 204
    login(client, user["email"], "Reset-By-Admin-42")
    actions = [e["action"] for e in client.get("/admin/audit", headers=admin).json()["entries"]
               if e["target_email"] == user["email"]]
    assert {"user_created", "user_updated", "password_reset_by_admin"} <= set(actions)


def test_admin_cannot_deactivate_self(client, admin, sql):
    admin_id = sql("SELECT user_id FROM users WHERE lower(email) = :e", e=ADMIN_EMAIL)[0]["user_id"]
    assert client.patch(f"/admin/users/{admin_id}", headers=admin, json={"is_active": False}).status_code == 409


def test_role_change_requires_reassignment(client, admin, owner, register_vehicle):
    headers, user = owner
    register_vehicle(headers)
    response = client.patch(f"/admin/users/{user['user_id']}", headers=admin, json={"role": "FLEET_OPERATOR"})
    assert response.status_code == 409


def test_admin_reassigns_vehicle_owner(client, admin, owner, make_user, register_vehicle):
    headers, _ = owner
    new_headers, new_user = make_user("VEHICLE_OWNER", "New Owner")
    vehicle = register_vehicle(headers)
    moved = client.put(f"/admin/vehicles/{vehicle['vehicle_id']}/owner", headers=admin,
                       json={"user_id": new_user["user_id"]})
    assert moved.status_code == 200 and moved.json()["owner_user_id"] == new_user["user_id"]
    assert client.get(f"/vehicles/{vehicle['vehicle_id']}", headers=headers).status_code == 404
    assert client.get(f"/vehicles/{vehicle['vehicle_id']}", headers=new_headers).status_code == 200


def test_admin_monitoring_endpoints(client, admin):
    overview = client.get("/admin/overview", headers=admin).json()
    assert overview["total_vehicles"] >= 36  # dataset vehicles remain visible to Admin
    models = client.get("/admin/models", headers=admin).json()
    assert models["all_loadable"] and len(models["models"]) == 6 and all(m["registered"] for m in models["models"])
    health = client.get("/admin/system-health", headers=admin).json()
    assert health["postgresql"]["ok"] and health["mongodb"]["ok"]
    assert all(m["state"] == "applied" for m in health["migrations"])
    for path in ("/admin/predictions", "/admin/notifications", "/admin/uploads", "/admin/maintenance",
                 "/admin/vehicles", "/admin/fleets"):
        assert client.get(path, headers=admin).status_code == 200, path


# ====================================================================== maintenance

def test_maintenance_history_and_passport(client, owner, register_vehicle):
    headers, _ = owner
    vehicle = register_vehicle(headers)
    vid = vehicle["vehicle_id"]
    bad = client.post(f"/vehicles/{vid}/maintenance", headers=headers, json={
        "maintenance_date": "2026-11-01", "maintenance_type": "Brake service", "cost": 100})
    assert bad.status_code == 422  # cost without currency
    record = client.post(f"/vehicles/{vid}/maintenance", headers=headers, json={
        "maintenance_date": "2026-11-01", "maintenance_type": "Brake service", "status": "completed",
        "cost": 250.5, "currency": "INR", "next_due_date": "2099-01-01", "description": "Pads replaced"})
    assert record.status_code == 201 and record.json()["source"] == "user entry"
    client.post(f"/vehicles/{vid}/maintenance", headers=headers, json={
        "maintenance_date": "2026-11-15", "maintenance_type": "Inspection"})
    history = client.get(f"/vehicles/{vid}/maintenance", headers=headers).json()
    assert history["total"] == 2
    passport = client.get(f"/vehicles/{vid}/passport", headers=headers).json()
    assert passport["maintenance_cost"]["totals_by_currency"] == {"INR": 250.5}
    assert passport["maintenance_cost"]["records_without_cost"] == 1
    assert str(passport["current_condition"]["next_maintenance_date"]) == "2099-01-01"
    assert passport["vehicle"]["owner_email"]


def test_vehicle_summary_reports_last_completed_maintenance(client, owner, register_vehicle):
    """last_maintenance_date is read-only: the latest past service that is not still planned or cancelled."""
    from datetime import date, timedelta
    headers, _ = owner
    vid = register_vehicle(headers)["vehicle_id"]
    listing = {v["vehicle_id"]: v for v in client.get("/owner/vehicles", headers=headers).json()["vehicles"]}
    assert listing[vid]["last_maintenance_date"] is None
    done, planned = date.today() - timedelta(days=40), date.today() - timedelta(days=5)
    for day, status in ((done, "completed"), (planned, "scheduled")):
        response = client.post(f"/vehicles/{vid}/maintenance", headers=headers, json={
            "maintenance_date": day.isoformat(), "maintenance_type": "Inspection", "status": status})
        assert response.status_code == 201
    listing = {v["vehicle_id"]: v for v in client.get("/owner/vehicles", headers=headers).json()["vehicles"]}
    assert str(listing[vid]["last_maintenance_date"]) == done.isoformat()


# ====================================================================== legacy predictions (NULL health)

def test_legacy_prediction_counts_as_low_risk_but_health_not_assessed(client, admin, fleet_setup, legacy_prediction):
    s = fleet_setup
    vehicle_id = s["vehicle"]["vehicle_id"]
    legacy_prediction(vehicle_id, 0.0049)

    detail = client.get(f"/vehicles/{vehicle_id}", headers=s["owner"]).json()
    latest = detail["latest_prediction"]
    assert latest["risk_score"] == 0.0049                      # stored score unchanged
    assert latest["risk_level"] == "HEALTHY"                   # classified from the score...
    assert latest["risk_level_source"] == "derived from risk_score"   # ...and flagged as derived
    assert latest["health_score"] is None and latest["health_category"] is None

    fleet = client.get("/fleet/overview", headers=s["manager"], params={"fleet_id": s["fleet"]["fleet_id"]}).json()
    assert fleet["cards"]["healthy"] == 1                      # low failure risk band
    assert fleet["cards"]["average_health_score"] is None      # no measured health
    assert fleet["charts"]["vehicles_by_health_category"] == {"UNKNOWN": 1}

    rows = client.get("/admin/vehicles", headers=admin).json()["vehicles"]
    row = next(v for v in rows if v["vehicle_id"] == vehicle_id)
    assert row["latest_risk_level"] == "HEALTHY" and row["latest_risk_level_source"] == "derived from risk_score"
    assert row["latest_health_score"] is None and row["health_category"] is None


def test_csv_prediction_reports_stored_level_and_measured_health(client, fleet_setup):
    s = fleet_setup
    vehicle_id = s["vehicle"]["vehicle_id"]
    upload_and_process(client, s["owner"], vehicle_id, sample(client, s["owner"], "truck"))
    row = next(v for v in client.get("/fleet/vehicles", headers=s["manager"]).json()["vehicles"]
               if v["vehicle_id"] == vehicle_id)
    assert row["latest_risk_level_source"] == "stored"
    assert row["latest_health_score"] is not None and row["health_category"] is not None
