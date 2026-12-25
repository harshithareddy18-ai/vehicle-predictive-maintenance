"""Vehicle Service & Predictive Maintenance — role-based Streamlit dashboard.

    streamlit run dashboard/app.py

Everything except "Classic Analytics" goes through the FastAPI backend
(VPM_API_URL, default http://127.0.0.1:8000), so the backend's
authentication, role checks and ownership rules apply to the UI.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import quote as _quote

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st  # noqa: E402

from dashboard import theme, ui  # noqa: E402
from dashboard.api_client import ApiClient, ApiError  # noqa: E402
from dashboard.icons import PATHS as _LUCIDE  # noqa: E402
from dashboard.views import admin, common, fleet, owner  # noqa: E402

ASSETS = ROOT_DIR / "dashboard" / "assets"

st.set_page_config(page_title="Vehicle Predictive Maintenance", page_icon=str(ASSETS / "icon.svg"),
                   layout="wide", initial_sidebar_state="auto")
theme.inject()


# ------------------------------------------------------------------ login

LOGIN_IMAGES = "app/static/login"   # see dashboard/static/login/ATTRIBUTION.md

_ACTIVITY = _LUCIDE["activity"]
_MAIL = '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>'
_LOCK = '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>'


def _input_icon(paths: str) -> str:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#9AA4B2" '
           f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">{paths}</svg>')
    return f'url("data:image/svg+xml,{_quote(svg)}")'


# Full-height scene on the left half, as in the login design reference.
HERO = (f'<div class="vpm-login-scene" role="img" aria-label="A truck, an airliner and an electric car at '
        f'dusk"><img src="{LOGIN_IMAGES}/fleet-scene.jpg" alt=""></div>')

LOGIN_BRAND = ('<div class="vpm-lbrand"><span class="mark" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" '
               'stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
               f'{_ACTIVITY}</svg></span><span class="name">Vehicle Predictive<br>Maintenance</span></div>')

# Sign-in page only: injected by login_page(), so no other page is affected. Sizes follow the
# reference (1672 px wide) in vw, clamped, so proportions hold from tablet to large desktop.
LOGIN_CSS = f"""
<style>
.stApp {{ background: linear-gradient(165deg, #0E141D 0%, #0A0E16 55%, #070C14 100%); }}
[data-testid="stHeader"] {{ background: transparent; }}
.block-container, [data-testid="stMainBlockContainer"] {{ max-width: none !important; padding: 0 !important; }}
.vpm-login-scene {{ position: fixed; inset: 0 auto 0 0; width: 50vw; z-index: 0; overflow: hidden; background: #0A0E16; }}
.vpm-login-scene img {{ width: 100%; height: 100%; object-fit: cover; object-position: 60% 50%; display: block; }}
.st-key-login_panel {{ margin-left: 50vw; width: 50vw; min-height: 100vh; justify-content: center; align-items: center;
  padding: 2rem 0 4.5rem; position: relative; z-index: 1; }}
[data-testid="stLayoutWrapper"]:has(> .st-key-login_form) {{ width: clamp(300px, 29.3vw, 520px); align-self: center;
  position: relative; left: .9vw; }}
/* The reference uses the platform UI typeface on this page. */
.st-key-login_panel, .st-key-login_panel input, .st-key-login_panel button {{
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, "Source Sans", sans-serif !important; }}
.st-key-login_form [data-testid="stTextInputRootElement"] button [data-testid="stIconMaterial"] {{ font-size: 22px; color: #9AA4B2; }}
[data-testid="stToolbar"] {{ display: none; }}
.st-key-login_form {{ width: 100%; gap: 0; }}
.vpm-lbrand {{ display: flex; align-items: center; justify-content: center; gap: clamp(14px, 1.44vw, 26px); }}
.vpm-lbrand .mark {{ width: clamp(48px, 3.95vw, 70px); height: clamp(48px, 3.95vw, 70px); border-radius: 18%;
  background: #1A3F7A; display: inline-flex; align-items: center; justify-content: center; flex: 0 0 auto; }}
.vpm-lbrand .mark svg {{ width: 52%; height: 52%; }}
.vpm-lbrand .name {{ color: #F3F5F8; font-size: clamp(22px, 1.91vw, 34px); line-height: 1.13; font-weight: 500; }}
.vpm-lhead {{ text-align: center; margin: clamp(36px, 4.2vw, 72px) 0 clamp(26px, 3.1vw, 54px); }}
.vpm-lhead h1 {{ font-size: clamp(28px, 2.39vw, 42px); font-weight: 550 !important;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, "Source Sans", sans-serif !important; color: #FFFFFF; margin: 0; padding: 0;
  letter-spacing: -.01em; line-height: 1.15; }}
.vpm-lhead p {{ color: #A3ABB7; font-size: clamp(15px, 1.2vw, 21px); margin: .55em 0 0; }}
.st-key-login_form [data-testid="stForm"] {{ border: 0; padding: 0; background: transparent; }}
.st-key-login_form [data-testid="stForm"] [data-testid="stVerticalBlock"] {{ gap: clamp(14px, 1.5vw, 26px); }}
.st-key-login_form [data-testid="stWidgetLabel"] p {{ font-size: clamp(14px, 1.08vw, 19px); color: #F3F5F8; font-weight: 500; }}
.st-key-login_form [data-testid="stWidgetLabel"] {{ margin-bottom: .45em; }}
.st-key-login_form [data-testid="stTooltipIcon"] {{ display: none; }}
.st-key-login_form [data-testid="stTextInputRootElement"] {{ height: clamp(46px, 3.41vw, 60px); border-radius: 8px;
  background: #131B25; border: 1px solid #2F3845; }}
.st-key-login_form [data-testid="stTextInputRootElement"]:focus-within {{ border-color: #3B7CF6; }}
.st-key-login_form [data-testid="stTextInputRootElement"] > div {{ background: transparent; }}
.st-key-login_form input {{ font-size: clamp(14px, 1.14vw, 20px); color: #E8EDF3; background-color: transparent;
  background-repeat: no-repeat; background-position: clamp(14px, 1.08vw, 18px) center;
  background-size: clamp(17px, 1.3vw, 22px); padding-left: clamp(42px, 3.4vw, 58px) !important; }}
.st-key-login_form input::placeholder {{ color: #8C95A2; }}
.st-key-login_form [data-testid="stForm"] [data-testid="stElementContainer"]:nth-child(1) input {{ background-image: {_input_icon(_MAIL)}; }}
.st-key-login_form [data-testid="stForm"] [data-testid="stElementContainer"]:nth-child(2) input {{ background-image: {_input_icon(_LOCK)}; }}
.st-key-login_form .stFormSubmitButton {{ margin-top: clamp(4px, .6vw, 10px); }}
.st-key-login_form .stFormSubmitButton button {{ height: clamp(46px, 3.41vw, 60px); border-radius: 8px; background: #367AF6;
  border: 0; color: #fff; }}
.st-key-login_form .stFormSubmitButton button p {{ font-size: clamp(15px, 1.14vw, 20px); font-weight: 500; }}
.st-key-login_form .stFormSubmitButton button:hover {{ background: #2C69DB; }}
.st-key-login_form .stFormSubmitButton button:focus-visible {{ outline: 2px solid #8AB4FF; outline-offset: 2px; }}
/* "Forgot password?" reads as a centred link; it still opens the existing reset form. */
.st-key-login_form [data-testid="stExpander"] {{ margin-top: clamp(18px, 2vw, 34px); }}
.st-key-login_form [data-testid="stExpander"] details {{ border: 0; background: transparent; }}
.st-key-login_form [data-testid="stExpander"] summary {{ justify-content: center; padding: .2rem 0; }}
.st-key-login_form [data-testid="stExpander"] summary [data-testid="stIconMaterial"] {{ display: none; }}
.st-key-login_form [data-testid="stExpander"] summary > span {{ justify-content: center; }}
.st-key-login_form [data-testid="stExpander"] summary > span > span:first-child {{ display: none; }}
.st-key-login_form [data-testid="stExpander"] summary > span > div {{ justify-content: center !important; }}
.st-key-login_form [data-testid="stExpander"] summary [data-testid="stMarkdownContainer"] {{ width: auto !important; }}
.st-key-login_form [data-testid="stExpander"] summary p {{ color: #4C8DF7; font-size: clamp(14px, 1.08vw, 19px); }}
.st-key-login_form [data-testid="stExpander"] summary:hover p {{ text-decoration: underline; }}
.st-key-login_form [data-testid="stExpander"] [data-testid="stExpanderDetails"] {{ text-align: left; }}
.vpm-lalt {{ text-align: center; color: #8C95A2; font-size: clamp(13px, .95vw, 16px); margin-top: clamp(6px, .8vw, 14px); }}
.st-key-login_switch {{ align-items: center; }}
.st-key-login_switch button p {{ color: #4C8DF7; font-size: clamp(13px, .95vw, 16px); }}
@media (max-width: 1100px) {{
  .vpm-login-scene {{ width: 44vw; }}
  .st-key-login_panel {{ margin-left: 44vw; width: 56vw; }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-login_form) {{ width: min(440px, 46vw); }}
}}
/* Phones and small tablets: the scene becomes a banner above the form. */
@media (max-width: 767px) {{
  .vpm-login-scene {{ position: relative; width: 100%; height: min(34vh, 280px); }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-login_form) {{ left: 0; }}
  .vpm-login-scene img {{ object-position: 50% 62%; }}
  .st-key-login_panel {{ margin-left: 0; width: 100%; min-height: 0; padding: 1.6rem 1.25rem 2.5rem; }}
  [data-testid="stLayoutWrapper"]:has(> .st-key-login_form) {{ width: min(100%, 460px); }}
  .vpm-lhead {{ margin: 24px 0 22px; }}
}}
</style>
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
            st.error("Enter a valid email address.")
        elif not password:
            st.error("Enter your password.")
        else:
            with st.spinner("Signing in…"):
                try:
                    result = ApiClient().post("/auth/login", {"email": email.strip(), "password": password})
                except ApiError as error:
                    result = None
                    if error.status == 401:
                        st.error("Invalid email or password.")
                    elif error.status == 429:
                        st.error("Too many sign-in attempts. Wait a few minutes and try again.")
                    else:
                        st.error(error.message)
            if result:
                st.session_state["vpm_token"] = result["access_token"]
                st.session_state["vpm_user"] = result["user"]
                ui.toast(f"Welcome back, {result['user'].get('full_name') or result['user']['email']}")
                st.rerun()
    with st.expander("Forgot password?"):
        with st.form("forgot", border=False):
            st.caption("Email delivery is not configured: an administrator will reset your password for you.")
            forgot_email = st.text_input("Account email", placeholder="you@company.com")
            if st.form_submit_button("Request a reset", width="stretch"):
                if "@" not in forgot_email:
                    st.error("Enter a valid email address.")
                else:
                    try:
                        st.success(ApiClient().post("/auth/forgot-password",
                                                    {"email": forgot_email.strip()})["message"])
                    except ApiError as error:
                        st.error(error.message)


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
                st.error("Enter your name and a valid email address.")
            elif len(reg_password) < 12:
                st.error("The password must be at least 12 characters.")
            elif reg_password != confirm:
                st.error("The passwords do not match.")
            else:
                try:
                    st.success(ApiClient().post("/auth/register", {
                        "full_name": name, "email": reg_email.strip(),
                        "password": reg_password})["message"])
                except ApiError as error:
                    st.error(error.message)


def login_page() -> None:
    st.markdown(LOGIN_CSS + HERO, unsafe_allow_html=True)
    registering = st.session_state.get("vpm_login_mode") == "register"
    with st.container(key="login_panel"), st.container(key="login_form"):
        st.markdown(LOGIN_BRAND, unsafe_allow_html=True)
        title, subtitle = (("Create an owner account", "Register as a vehicle owner. An administrator approves it.")
                           if registering else ("Welcome back", "Sign in to access your fleet workspace."))
        st.markdown(f'<div class="vpm-lhead"><h1>{title}</h1><p>{subtitle}</p></div>', unsafe_allow_html=True)
        flash = st.session_state.pop("vpm_flash", None)
        if flash:
            st.info(flash)
        if registering:
            _register_form()
        else:
            _sign_in_form()
        prompt, action = (("Already have an account?", "Back to sign in") if registering
                          else ("New vehicle owner?", "Create an account"))
        st.markdown(f'<div class="vpm-lalt">{prompt}</div>', unsafe_allow_html=True)
        with st.container(key="login_switch"):
            if st.button(action, type="tertiary", key="login_mode_switch"):
                st.session_state["vpm_login_mode"] = None if registering else "register"
                st.rerun()


def pending_owner_page() -> None:
    ui.page_title("Account awaiting approval", "Almost there.")
    ui.empty_state("Your Vehicle Owner account is waiting for approval",
                   "An administrator must approve it. Vehicle features unlock as soon as it is "
                   "approved — sign out and back in then.")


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
        ui.empty_state("No vehicles yet", "No vehicles are available to your account yet.")
        return
    vehicle = ui.vehicle_picker(data["vehicles"])
    common.vehicle_detail(vehicle["vehicle_id"])


# Lucide icon of each role's default page (linked at "/", so theme.NAV_ICONS cannot match it by path).
DEFAULT_PAGE_ICONS = {"admin_overview": "layout-dashboard", "fleet_overview": "layout-dashboard",
                      "owner_vehicles": "car", "pending": "clock"}


def build_pages(user: dict) -> dict:
    page = st.Page
    shared = {
        "vehicle_detail": page(vehicle_detail_page, title="Vehicle Detail", url_path="vehicle"),
        "notifications": page(common.notifications_page, title="Notifications", url_path="notifications"),
        "account": page(common.account_page, title="Account", url_path="account"),
    }
    role = user["role"]
    if role == "ADMIN":
        sections = {"Administration": {
            "admin_overview": page(admin.overview, title="Overview", url_path="admin", default=True),
            "admin_users": page(admin.users, title="User Management", url_path="users"),
            "admin_fleets": page(admin.fleets, title="Fleet Management", url_path="fleets"),
            "admin_vehicles": page(admin.vehicles, title="Vehicle Management", url_path="vehicles"),
            "admin_predictions": page(admin.predictions, title="Prediction Monitoring",
                                      url_path="predictions"),
            "admin_notifications": page(admin.notifications, title="All Notifications",
                                        url_path="all-notifications"),
            "admin_maintenance": page(admin.maintenance, title="Maintenance Records",
                                      url_path="maintenance"),
            "admin_uploads": page(admin.uploads, title="Dataset & Uploads", url_path="uploads"),
            "admin_models": page(admin.models, title="ML Model Status", url_path="models"),
            "admin_health": page(admin.system_health, title="System Health", url_path="health"),
        }, "Analytics": {
            "classic": page(str(ROOT_DIR / "dashboard" / "classic_analytics.py"), title="Classic Analytics", url_path="classic"),
        }}
    elif role == "FLEET_OPERATOR":
        sections = {"Fleet": {
            "fleet_overview": page(fleet.overview, title="Fleet Overview", url_path="fleet", default=True),
            "fleet_vehicles": page(fleet.vehicles, title="Fleet Vehicles", url_path="fleet-vehicles"),
            "fleet_predictions": page(fleet.predictions, title="Prediction History",
                                      url_path="fleet-predictions"),
        }}
    elif user.get("account_status") == "ACTIVE":
        sections = {"My garage": {
            "owner_vehicles": page(owner.my_vehicles, title="My Vehicles", url_path="my-vehicles",
                                   default=True),
            "owner_add": page(owner.add_vehicle, title="Add New Vehicle", url_path="add-vehicle"),
            "owner_upload": page(owner.upload_telemetry, title="Upload Telemetry", url_path="upload"),
            "owner_results": page(owner.prediction_results, title="Prediction Results",
                                  url_path="results"),
            "owner_history": page(owner.prediction_history, title="Prediction History",
                                  url_path="history"),
            "owner_health": page(owner.vehicle_health, title="Vehicle Health", url_path="vehicle-health"),
            "owner_maintenance": page(owner.maintenance_history, title="Maintenance History",
                                      url_path="maintenance"),
            "owner_recommendations": page(owner.recommendations, title="Recommendations",
                                          url_path="recommendations"),
            "owner_passport": page(owner.passport, title="Maintenance Passport", url_path="passport"),
        }}
    else:
        return {"Account": {"pending": page(pending_owner_page, title="Awaiting approval",
                                            url_path="pending", default=True), "account": shared["account"]}}
    sections["General"] = shared
    return sections


def main() -> None:
    ui.show_toasts()
    user = ui.current_user()
    if not user:
        st.navigation([st.Page(login_page, title="Sign in")], position="hidden").run()
        return
    st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
    sections = build_pages(user)
    ui.PAGES.clear()
    for pages in sections.values():
        ui.PAGES.update(pages)
    navigation = st.navigation({name: list(pages.values()) for name, pages in sections.items()}, expanded=True)
    default_key = next((key for pages in sections.values() for key, p in pages.items() if p._default), None)
    theme.nav_default_icon(DEFAULT_PAGE_ICONS.get(default_key, ""))
    section_name = next((name for name, pages in sections.items() if navigation in pages.values()), None)
    with st.sidebar:
        ui.sidebar_profile(user)
        if st.button("Sign out", key="danger_sidebar_sign_out", width="stretch"):
            ui.sign_out("You have been signed out.")
            st.rerun()
    if user["role"] != "VEHICLE_OWNER" or user.get("account_status") == "ACTIVE":
        ui.header(section_name, navigation.title)
    navigation.run()


main()
