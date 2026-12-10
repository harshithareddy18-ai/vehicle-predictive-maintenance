"""Role-based dashboard tests (Streamlit AppTest + in-process API, disposable DBs only)."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import PROJECT_ROOT
from tests.platform_support import *  # noqa: F401,F403
from tests.platform_support import ADMIN_EMAIL, ADMIN_PASSWORD, PASSWORD, pytestmark, sample, upload_and_process

pytestmark = pytestmark

APP = str(PROJECT_ROOT / "dashboard" / "app.py")


@pytest.fixture(autouse=True)
def inprocess_api(monkeypatch, client):
    monkeypatch.setenv("VPM_DASHBOARD_INPROCESS", "1")


def texts(at) -> str:
    parts = []
    for kind in ("markdown", "error", "info", "success", "warning", "caption", "title", "subheader"):
        parts += [str(getattr(e, "value", "")) for e in getattr(at, kind)]
        parts += [str(getattr(e, "value", "")) for e in getattr(at.sidebar, kind)]
    return "\n".join(parts)


def view(module: str, function: str, session: dict) -> AppTest:
    def script(module, function):
        import importlib
        import sys
        root = __import__("pathlib").Path.cwd()
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        getattr(importlib.import_module(f"dashboard.views.{module}"), function)()

    at = AppTest.from_function(script, args=(module, function), default_timeout=120)
    for key, value in session.items():
        at.session_state[key] = value
    return at.run()


def session_for(client, email, password) -> dict:
    body = client.post("/auth/login", json={"email": email, "password": password}).json()
    return {"vpm_token": body["access_token"], "vpm_user": body["user"]}


def sign_in(email: str, password: str) -> AppTest:
    at = AppTest.from_file(APP, default_timeout=120).run()
    at.text_input[0].set_value(email)
    at.text_input[1].set_value(password)
    return at.button[0].click().run()


# ------------------------------------------------------------------ login

def test_login_page_renders_branding_and_options():
    at = AppTest.from_file(APP, default_timeout=120).run()
    assert not at.exception
    page = texts(at)
    assert "Vehicle Predictive Maintenance" in page and "Predict. Monitor. Maintain." in page
    assert [e.label for e in at.expander] == ["Forgot password?"]
    assert [t.label for t in at.tabs] == ["🔐 Sign in", "🚗 New owner account"]
    assert any(b.label == "Create owner account" for b in at.button)
    assert at.text_input[1].proto.type == at.text_input[1].proto.PASSWORD  # rendered with a show/hide toggle


def test_login_validation_and_invalid_credentials():
    at = sign_in("", "")
    assert "Enter a valid email address." in texts(at)
    at = sign_in(ADMIN_EMAIL, "definitely-wrong-password")
    assert "Invalid email or password." in texts(at)
    assert "vpm_token" not in at.session_state


def test_admin_sign_in_shows_admin_overview():
    at = sign_in(ADMIN_EMAIL, ADMIN_PASSWORD)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["vpm_user"]["role"] == "ADMIN"
    page = texts(at)
    assert "Command Center" in page and "Admin" in page


def test_owner_sign_in_shows_my_vehicles(owner):
    _, user = owner
    at = sign_in(user["email"], PASSWORD)
    assert not at.exception, [e.value for e in at.exception]
    assert "My Vehicles" in texts(at)


def test_forgot_password_shows_generic_message():
    at = AppTest.from_file(APP, default_timeout=120).run()
    at.text_input[2].set_value("someone@vpm-test.local")
    at.button[1].click().run()
    assert "If an account exists" in texts(at)


# ------------------------------------------------------------------ owner workflow in the UI

def test_owner_registers_vehicle_through_form(client, owner, sql):
    _, user = owner
    session = session_for(client, user["email"], PASSWORD)
    at = view("owner", "add_vehicle", session)
    assert not at.exception
    at.text_input[0].set_value("UI-REG-" + user["email"][14:22].upper())
    at.text_input[1].set_value("Tata")
    at.text_input[2].set_value("Prima")
    at = at.button[0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Awaiting Telemetry Data" in texts(at)
    rows = sql("SELECT COUNT(*) AS n FROM vehicle_user_assignments WHERE user_id = :u", u=user["user_id"])
    assert rows[0]["n"] == 1


def test_owner_uploads_csv_through_ui(client, owner, register_vehicle):
    headers, user = owner
    vehicle = register_vehicle(headers, "ev")
    session = {**session_for(client, user["email"], PASSWORD), "selected_vehicle": vehicle["vehicle_id"]}
    at = view("owner", "upload_telemetry", session)
    assert not at.exception, [e.value for e in at.exception]
    at.file_uploader[0].upload("ev.csv", sample(client, headers, "ev", "failure"), "text/csv").run()
    at = next(b for b in at.button if b.label == "Validate file").click().run()
    assert "Valid: 6 rows" in texts(at)
    at = next(b for b in at.button if b.label == "Process CSV").click().run()
    assert not at.exception, [e.value for e in at.exception]
    page = texts(at)
    assert "Critical" in page and "Recommended actions" in page


@pytest.mark.parametrize("function", ["my_vehicles", "prediction_results", "prediction_history", "vehicle_health",
                                      "maintenance_history", "recommendations", "passport"])
def test_owner_pages_render_with_data(client, owner, register_vehicle, function):
    headers, user = owner
    vehicle = register_vehicle(headers, "truck")
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck", "normal"))
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck", "failure"))
    at = view("owner", function, session_for(client, user["email"], PASSWORD))
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def test_owner_with_no_vehicles_sees_empty_state(client, owner):
    _, user = owner
    at = view("owner", "my_vehicles", session_for(client, user["email"], PASSWORD))
    assert "No vehicles yet" in texts(at)


def test_passport_marks_cost_section_future_ready(client, owner, register_vehicle):
    headers, user = owner
    register_vehicle(headers)
    at = view("owner", "passport", session_for(client, user["email"], PASSWORD))
    assert "Future-ready" in texts(at)


# ------------------------------------------------------------------ fleet manager + admin pages

@pytest.mark.parametrize("function", ["overview", "vehicles"])
def test_fleet_manager_pages_render(client, admin, make_user, owner, register_vehicle, function):
    m_headers, manager = make_user("FLEET_OPERATOR", "Mia Manager")
    o_headers, _ = owner
    fleet = client.post("/admin/fleets", headers=admin, json={"name": f"UI fleet {manager['user_id']}"}).json()
    client.put(f"/admin/fleets/{fleet['fleet_id']}/managers/{manager['user_id']}", headers=admin)
    vehicle = register_vehicle(o_headers)
    client.put(f"/admin/vehicles/{vehicle['vehicle_id']}/fleet", headers=admin, json={"fleet_id": fleet["fleet_id"]})
    at = view("fleet", function, session_for(client, manager["email"], PASSWORD))
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def test_fleet_manager_without_fleet_is_told_so(client, make_user):
    _, manager = make_user("FLEET_OPERATOR", "Unassigned Manager")
    at = view("fleet", "overview", session_for(client, manager["email"], PASSWORD))
    assert "No active fleet is assigned" in texts(at)


@pytest.mark.parametrize("function", ["overview", "users", "fleets", "vehicles", "predictions", "notifications",
                                      "maintenance", "uploads", "models", "system_health"])
def test_admin_pages_render(client, function):
    at = view("admin", function, session_for(client, ADMIN_EMAIL, ADMIN_PASSWORD))
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]


def test_notifications_page_and_mark_all_read(client, admin, owner, register_vehicle):
    headers, user = owner
    vehicle = register_vehicle(headers)
    upload_and_process(client, headers, vehicle["vehicle_id"], sample(client, headers, "truck", "failure"))
    session = session_for(client, user["email"], PASSWORD)
    at = view("common", "notifications_page", session)
    assert "Critical" in texts(at) and "email: not configured" in texts(at)
    at = next(b for b in at.button if b.label.startswith("Mark all")).click().run()
    assert client.get("/notifications/unread-count", headers=headers).json()["unread_count"] == 0


def test_expired_session_returns_to_login(client, owner):
    headers, user = owner
    session = session_for(client, user["email"], PASSWORD)
    client.post("/auth/logout", headers={"Authorization": f"Bearer {session['vpm_token']}"})
    at = AppTest.from_file(APP, default_timeout=120)
    for key, value in session.items():
        at.session_state[key] = value
    at.run()
    assert not at.exception
    assert "vpm_token" not in at.session_state


def test_admin_can_open_classic_analytics_inside_the_app():
    at = sign_in(ADMIN_EMAIL, ADMIN_PASSWORD)
    at = at.switch_page("classic_analytics.py").run()
    assert not at.exception, [e.value for e in at.exception]
    assert "Operations Overview" in texts(at)  # the classic pages, now behind Admin sign-in
