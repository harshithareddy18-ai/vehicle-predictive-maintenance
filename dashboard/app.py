"""Vehicle Service & Predictive Maintenance — role-based Streamlit dashboard.

    streamlit run dashboard/app.py

Everything except "Classic Analytics" goes through the FastAPI backend
(VPM_API_URL, default http://127.0.0.1:8000), so the backend's
authentication, role checks and ownership rules apply to the UI.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st  # noqa: E402

from dashboard import theme, ui  # noqa: E402
from dashboard.api_client import ApiClient, ApiError  # noqa: E402
from dashboard.views import admin, common, fleet, owner  # noqa: E402

ASSETS = ROOT_DIR / "dashboard" / "assets"

st.set_page_config(page_title="Vehicle Predictive Maintenance", page_icon=str(ASSETS / "icon.svg"),
                   layout="wide", initial_sidebar_state="auto")
theme.inject()


# ------------------------------------------------------------------ login

HERO = f"""
<div class="vpm-hero">
  {ui.brand_html()}
  <h1>Fleet intelligence for<br>aircraft, trucks &amp; EVs</h1>
  <div class="tagline">{ui.TAGLINE}</div>
  <p>Upload telemetry, get a 24-hour failure-risk assessment from trained models, and keep every
  vehicle's maintenance history in one place.</p>
  <ul>
    <li>📈 <span><b>Risk &amp; health scoring</b> — Healthy, Moderate, High and Critical bands with a 0–100 health score.</span></li>
    <li>🔔 <span><b>Actionable alerts</b> — owners, fleet managers and admins are notified of risky results.</span></li>
    <li>📘 <span><b>Maintenance passport</b> — a complete, downloadable service record per vehicle.</span></li>
  </ul>
  <span class="chip">✈️ Aircraft</span><span class="chip">🚚 Trucks</span><span class="chip">⚡ Electric vehicles</span>
</div>
"""


def _sign_in_form() -> None:
    with st.form("login", border=False):
        email = st.text_input("Email", placeholder="you@company.com", autocomplete="email")
        password = st.text_input("Password", type="password", placeholder="Your password",
                                 autocomplete="current-password",
                                 help="Use the eye icon to show or hide the password.")
        submitted = st.form_submit_button("Sign in", type="primary", width="stretch")
    if submitted:
        if not email.strip() or "@" not in email:
            st.error("Enter a valid email address.", icon="✉️")
        elif not password:
            st.error("Enter your password.", icon="🔑")
        else:
            with st.spinner("Signing in…"):
                try:
                    result = ApiClient().post("/auth/login", {"email": email.strip(), "password": password})
                except ApiError as error:
                    result = None
                    if error.status == 401:
                        st.error("Invalid email or password.", icon="⛔")
                    elif error.status == 429:
                        st.error("Too many sign-in attempts. Wait a few minutes and try again.", icon="⏳")
                    else:
                        st.error(error.message, icon="⚠️")
            if result:
                st.session_state["vpm_token"] = result["access_token"]
                st.session_state["vpm_user"] = result["user"]
                ui.toast(f"Welcome back, {result['user'].get('full_name') or result['user']['email']}", "👋")
                st.rerun()
    with st.expander("Forgot password?"):
        with st.form("forgot", border=False):
            st.caption("Email delivery is not configured: an administrator will reset your password for you.")
            forgot_email = st.text_input("Account email", placeholder="you@company.com")
            if st.form_submit_button("Request a reset", width="stretch"):
                if "@" not in forgot_email:
                    st.error("Enter a valid email address.", icon="✉️")
                else:
                    try:
                        st.success(ApiClient().post("/auth/forgot-password",
                                                    {"email": forgot_email.strip()})["message"], icon="📨")
                    except ApiError as error:
                        st.error(error.message, icon="⚠️")


def _register_form() -> None:
    st.caption("Vehicle owners can create an account. An administrator approves it before vehicle "
               "features unlock.")
    with st.form("register", border=False):
        name = st.text_input("Full name", placeholder="Your name")
        reg_email = st.text_input("Email address", placeholder="you@company.com")
        c1, c2 = st.columns(2)
        reg_password = c1.text_input("Password", type="password", placeholder="12+ characters")
        confirm = c2.text_input("Confirm password", type="password", placeholder="Repeat password")
        if st.form_submit_button("Create owner account", width="stretch"):
            if len(name.strip()) < 2 or "@" not in reg_email:
                st.error("Enter your name and a valid email address.", icon="✉️")
            elif len(reg_password) < 12:
                st.error("The password must be at least 12 characters.", icon="🔑")
            elif reg_password != confirm:
                st.error("The passwords do not match.", icon="🔑")
            else:
                try:
                    st.success(ApiClient().post("/auth/register", {
                        "full_name": name, "email": reg_email.strip(),
                        "password": reg_password})["message"], icon="✅")
                except ApiError as error:
                    st.error(error.message, icon="⚠️")


def login_page() -> None:
    st.write("")
    hero, auth = st.columns([1.15, 1], gap="large")
    with hero:
        st.markdown(HERO, unsafe_allow_html=True)
    with auth:
        st.markdown('<div class="vpm-authhead"><h2>Welcome back</h2>'
                    '<p>Sign in to your Admin, Fleet Manager or Vehicle Owner workspace.</p></div>',
                    unsafe_allow_html=True)
        flash = st.session_state.pop("vpm_flash", None)
        if flash:
            st.info(flash, icon="ℹ️")
        sign_in_tab, register_tab = st.tabs(["🔐 Sign in", "🚗 New owner account"])
        with sign_in_tab:
            _sign_in_form()
        with register_tab:
            _register_form()
        st.caption("🔒 Passwords are never shown or stored in plain text. Sessions end when you sign out, "
                   "close the tab or after the session lifetime.")


def pending_owner_page() -> None:
    ui.page_title("Account awaiting approval", "Almost there.")
    ui.empty_state("Your Vehicle Owner account is waiting for approval",
                   "An administrator must approve it. Vehicle features unlock as soon as it is "
                   "approved — sign out and back in then.", icon="⏳")


# ------------------------------------------------------------------ navigation

def vehicle_detail_page() -> None:
    ui.page_title("Vehicle Detail", "Latest assessment, history, health, maintenance and passport.")
    user = ui.current_user()
    endpoint = "/owner/vehicles" if user["role"] == "VEHICLE_OWNER" else \
        "/fleet/vehicles" if user["role"] == "FLEET_OPERATOR" else "/admin/vehicles"
    data = ui.call(ui.api().get, endpoint)
    if data is None:
        return
    if not data["vehicles"]:
        ui.empty_state("No vehicles yet", "No vehicles are available to your account yet.", "🚗")
        return
    vehicle = ui.vehicle_picker(data["vehicles"])
    common.vehicle_detail(vehicle["vehicle_id"])


def build_pages(user: dict) -> dict:
    page = st.Page
    shared = {
        "vehicle_detail": page(vehicle_detail_page, title="Vehicle Detail", icon="🔎", url_path="vehicle"),
        "notifications": page(common.notifications_page, title="Notifications", icon="🔔", url_path="notifications"),
        "account": page(common.account_page, title="Account", icon="👤", url_path="account"),
    }
    role = user["role"]
    if role == "ADMIN":
        sections = {"Administration": {
            "admin_overview": page(admin.overview, title="Overview", icon="🏠", url_path="admin", default=True),
            "admin_users": page(admin.users, title="User Management", icon="👥", url_path="users"),
            "admin_fleets": page(admin.fleets, title="Fleet Management", icon="🚚", url_path="fleets"),
            "admin_vehicles": page(admin.vehicles, title="Vehicle Management", icon="🚗", url_path="vehicles"),
            "admin_predictions": page(admin.predictions, title="Prediction Monitoring", icon="📈",
                                      url_path="predictions"),
            "admin_notifications": page(admin.notifications, title="All Notifications", icon="📣",
                                        url_path="all-notifications"),
            "admin_maintenance": page(admin.maintenance, title="Maintenance Records", icon="🔧",
                                      url_path="maintenance"),
            "admin_uploads": page(admin.uploads, title="Dataset & Uploads", icon="📂", url_path="uploads"),
            "admin_models": page(admin.models, title="ML Model Status", icon="🧠", url_path="models"),
            "admin_health": page(admin.system_health, title="System Health", icon="🩺", url_path="health"),
        }, "Analytics": {
            "classic": page(str(ROOT_DIR / "dashboard" / "classic_analytics.py"), title="Classic Analytics",
                            icon="📊", url_path="classic"),
        }}
    elif role == "FLEET_OPERATOR":
        sections = {"Fleet": {
            "fleet_overview": page(fleet.overview, title="Fleet Overview", icon="🏠", url_path="fleet", default=True),
            "fleet_vehicles": page(fleet.vehicles, title="Fleet Vehicles", icon="🚚", url_path="fleet-vehicles"),
            "fleet_predictions": page(fleet.predictions, title="Prediction History", icon="📈",
                                      url_path="fleet-predictions"),
        }}
    elif user.get("account_status") == "ACTIVE":
        sections = {"My garage": {
            "owner_vehicles": page(owner.my_vehicles, title="My Vehicles", icon="🏠", url_path="my-vehicles",
                                   default=True),
            "owner_add": page(owner.add_vehicle, title="Add New Vehicle", icon="➕", url_path="add-vehicle"),
            "owner_upload": page(owner.upload_telemetry, title="Upload Telemetry", icon="⬆️", url_path="upload"),
            "owner_results": page(owner.prediction_results, title="Prediction Results", icon="🎯",
                                  url_path="results"),
            "owner_history": page(owner.prediction_history, title="Prediction History", icon="📈",
                                  url_path="history"),
            "owner_health": page(owner.vehicle_health, title="Vehicle Health", icon="❤️", url_path="health"),
            "owner_maintenance": page(owner.maintenance_history, title="Maintenance History", icon="🔧",
                                      url_path="maintenance"),
            "owner_recommendations": page(owner.recommendations, title="Recommendations", icon="💡",
                                          url_path="recommendations"),
            "owner_passport": page(owner.passport, title="Maintenance Passport", icon="📘", url_path="passport"),
        }}
    else:
        return {"Account": {"pending": page(pending_owner_page, title="Awaiting approval", icon="⏳",
                                            default=True), "account": shared["account"]}}
    sections["General"] = shared
    return sections


def main() -> None:
    ui.show_toasts()
    user = ui.current_user()
    if not user:
        st.navigation([st.Page(login_page, title="Sign in", icon="🔐")], position="hidden").run()
        return
    st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
    sections = build_pages(user)
    ui.PAGES.clear()
    for pages in sections.values():
        ui.PAGES.update(pages)
    navigation = st.navigation({name: list(pages.values()) for name, pages in sections.items()}, expanded=True)
    section_name = next((name for name, pages in sections.items() if navigation in pages.values()), None)
    with st.sidebar:
        ui.sidebar_profile(user)
        if st.button("⎋ Sign out", key="danger_sidebar_sign_out", width="stretch"):
            ui.sign_out("You have been signed out.")
            st.rerun()
    if user["role"] != "VEHICLE_OWNER" or user.get("account_status") == "ACTIVE":
        ui.header(section_name, navigation.title)
    navigation.run()


main()
