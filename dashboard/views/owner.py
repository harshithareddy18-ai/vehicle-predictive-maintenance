"""Vehicle Owner pages."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard import ui
from dashboard.theme import T
from dashboard.ui import api, call
from dashboard.views import common


def _my_vehicles() -> list[dict] | None:
    data = call(api().get, "/owner/vehicles")
    return None if data is None else data["vehicles"]


def _pick(label: str = "Vehicle") -> dict | None:
    vehicles = _my_vehicles()
    if vehicles is None:
        return None
    if not vehicles:
        ui.empty_state("No vehicles yet", "Register a vehicle to start monitoring it.", "🚗")
        if st.button("➕ Add your first vehicle", type="primary"):
            ui.go("owner_add")
        return None
    return ui.vehicle_picker(vehicles, label=label)


def _detail(vehicle: dict) -> dict | None:
    return call(api().get, f"/vehicles/{vehicle['vehicle_id']}")


def my_vehicles() -> None:
    ui.page_title("My Vehicles", "Every vehicle registered to your account, with its latest assessment.")
    data = call(api().get, "/owner/overview")
    if data is None:
        return
    counts = data["counts"]
    ui.cards([("Vehicles", data["total_vehicles"], None, "🚗", T["accent"]),
              ("Healthy", counts["HEALTHY"], None, "✔", T["success"]),
              ("Moderate", counts["MODERATE"], None, "◆", T["warning"]),
              ("High", counts["HIGH"], None, "▲", T["high"]),
              ("Critical", counts["CRITICAL"], None, "⛔", T["critical"]),
              ("Awaiting data", counts["AWAITING"], None, "…", T["awaiting"])])
    c1, c2, _ = st.columns([1, 1, 3])
    if c1.button("➕ Add vehicle", type="primary", width="stretch"):
        ui.go("owner_add")
    if c2.button("⬆️ Upload telemetry", width="stretch", disabled=not data["vehicles"]):
        ui.go("owner_upload")
    if not data["vehicles"]:
        ui.empty_state("No vehicles yet", "Register a vehicle to start monitoring it.", "🚗")
        return
    ui.section("Your garage", f"{data['requires_maintenance']} need attention" if data["requires_maintenance"]
               else "all up to date", "🏁")
    for v in data["vehicles"]:
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3, 2.2, 2.2, 1.2], vertical_alignment="center")
            icon = ui.CATEGORY_ICONS.get(v["vehicle_type"], "🚗")
            c1.markdown(f"**{icon} {v['vehicle_id']}** · {v['registration_no']}  \n"
                        f"<span class='vpm-sub'>{v['vehicle_type']} · {v.get('make') or ''} {v.get('model_name') or ''} "
                        f"({v.get('manufacturing_year') or '—'})</span>", unsafe_allow_html=True)
            with c2:
                ui.show_risk(v["latest_risk_level"], v["prediction_status"])
                st.markdown(ui.health_bar(v["latest_health_score"]), unsafe_allow_html=True)
            c3.markdown(f"<span class='vpm-muted'>Maintenance</span><br><b>{v['maintenance_status']}</b><br>"
                        f"<span class='vpm-muted'>Next due {v['next_maintenance_date'] or '—'} · last assessed "
                        f"{ui.fmt_time(v['latest_prediction_at'])}</span>", unsafe_allow_html=True)
            if c4.button("Open →", key=f"open_{v['vehicle_id']}", width="stretch"):
                ui.go("vehicle_detail", selected_vehicle=v["vehicle_id"])


def add_vehicle() -> None:
    ui.page_title("Add New Vehicle", "Register a vehicle you own. Its status stays “Awaiting Telemetry Data” "
                                     "until you upload its first telemetry CSV.")
    left, right = st.columns([2, 1])
    with right:
        st.markdown('<div class="vpm-panel"><b>What happens next</b><ol class="vpm-sub" style="padding-left:1.1rem">'
                    '<li>Your vehicle is registered and shows <i>Awaiting Telemetry Data</i>.</li>'
                    '<li>Upload a telemetry CSV (templates are on the upload page).</li>'
                    '<li>The trained model scores it and you get a risk level, health score and '
                    'recommendations.</li></ol><span class="vpm-muted">Registration numbers must be unique. '
                    'An administrator assigns fleets.</span></div>', unsafe_allow_html=True)
    with left, st.form("register_vehicle"):
        c1, c2 = st.columns(2)
        category = c1.selectbox("Category", list(ui.CATEGORY_OPTIONS), format_func=ui.CATEGORY_OPTIONS.get)
        registration = c2.text_input("Registration number", max_chars=50, placeholder="e.g. KA01AB1234")
        c3, c4, c5 = st.columns(3)
        manufacturer = c3.text_input("Manufacturer", max_chars=100)
        model_name = c4.text_input("Model", max_chars=100)
        year = c5.number_input("Manufacturing year", min_value=1900, max_value=2100,
                               value=pd.Timestamp.today().year, step=1)
        c6, c7, c8 = st.columns(3)
        component = c6.text_input("Monitored component (optional)", max_chars=100,
                                  placeholder="Defaults to the category's main system")
        installed = c7.date_input("Component installation date (optional)", value=None)
        status = c8.selectbox("Operating status", ["ACTIVE", "IN_MAINTENANCE", "OUT_OF_SERVICE", "RETIRED"])
        submitted = st.form_submit_button("Register vehicle", type="primary")
    if submitted:
        missing = [name for name, value in (("registration number", registration), ("manufacturer", manufacturer),
                                            ("model", model_name)) if not value.strip()]
        if missing:
            st.error("Please enter the " + ", ".join(missing) + ".", icon="✏️")
            return
        with st.spinner("Registering…"):
            created = call(api().post, "/owner/vehicles", {
                "category": category, "registration_no": registration, "manufacturer": manufacturer,
                "model_name": model_name, "manufacturing_year": int(year),
                "component_name": component or None,
                "installation_date": str(installed) if installed else None, "operating_status": status})
        if created:
            st.session_state["selected_vehicle"] = created["vehicle_id"]
            st.session_state["just_registered"] = created
    created = st.session_state.get("just_registered")
    if created:
        st.success(f"Registered {created['vehicle_id']} ({created['registration_no']}). "
                   f"Status: {created['prediction_status']}.", icon="✅")
        if st.button("Upload its first telemetry CSV →", type="primary"):
            st.session_state.pop("just_registered", None)
            ui.go("owner_upload", selected_vehicle=created["vehicle_id"])


def upload_telemetry() -> None:
    ui.page_title("Upload Telemetry", "Step 1: validate and preview · Step 2: run the prediction.")
    vehicle = _pick()
    if vehicle:
        detail = _detail(vehicle)
        if detail:
            common.upload_view(detail)


def prediction_results() -> None:
    ui.page_title("Prediction Results", "The latest assessment for each of your vehicles.")
    vehicle = _pick()
    if vehicle:
        detail = _detail(vehicle)
        if detail:
            common.prediction_result(detail.get("latest_prediction"), detail)


def prediction_history() -> None:
    ui.page_title("Prediction History", "Every assessment, compared with the previous one.")
    vehicle = _pick()
    if vehicle:
        common.prediction_history(vehicle["vehicle_id"])


def vehicle_health() -> None:
    ui.page_title("Vehicle Health", "Health score and stored sensor readings.")
    vehicle = _pick()
    if vehicle:
        detail = _detail(vehicle)
        if detail:
            common.health_view(detail)


def maintenance_history() -> None:
    ui.page_title("Maintenance History", "Service records, costs you entered and next due dates.")
    vehicle = _pick()
    if vehicle:
        common.maintenance_view(vehicle)


def recommendations() -> None:
    ui.page_title("Recommendations", "Actions suggested by the latest assessment of each vehicle.")
    vehicles = _my_vehicles()
    if vehicles is None:
        return
    if not vehicles:
        ui.empty_state("No vehicles yet", "Recommendations appear after your first telemetry upload.", "💡")
        return
    for v in vehicles:
        with st.container(border=True):
            st.markdown(f"**{v['vehicle_id']}** · {v['registration_no']}")
            ui.show_risk(v["latest_risk_level"], v["prediction_status"])
            if not v["latest_prediction_id"]:
                st.caption("Upload telemetry to get recommendations.")
                continue
            prediction = call(api().get, f"/vehicles/{v['vehicle_id']}/predictions/{v['latest_prediction_id']}")
            if prediction:
                common.recommendations(prediction.get("recommendations") or [])


def passport() -> None:
    ui.page_title("Maintenance Passport", "A complete, downloadable service record for a vehicle.")
    vehicle = _pick()
    if vehicle:
        common.passport_view(vehicle["vehicle_id"])
