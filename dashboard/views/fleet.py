"""Fleet Manager pages (data limited by the backend to the manager's fleets)."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard import theme, ui
from dashboard.theme import RISK_NAME_COLORS, T
from dashboard.ui import api, call

RISK_ORDER = ["HEALTHY", "MODERATE", "HIGH", "CRITICAL", "AWAITING"]
RISK_NAMES = {"HEALTHY": "Healthy", "MODERATE": "Moderate", "HIGH": "High", "CRITICAL": "Critical",
              "AWAITING": "Awaiting data"}
HEALTH_NAMES = {"GOOD": "Good", "FAIR": "Fair", "POOR": "Poor", "CRITICAL": "Critical", "UNKNOWN": "Not assessed"}


def risk_bar(counts: dict, title: str = "Vehicles by risk level"):
    frame = pd.DataFrame([{"Risk": RISK_NAMES[k], "Vehicles": counts.get(k, 0)} for k in RISK_ORDER])
    figure = px.bar(frame, x="Risk", y="Vehicles", text="Vehicles", color="Risk", title=title,
                    color_discrete_map=RISK_NAME_COLORS)
    figure.update_traces(textposition="outside", marker_line_width=0, cliponaxis=False)
    figure.update_layout(showlegend=False, bargap=.35, margin={"t": 64})
    figure.update_yaxes(range=[0, max(1, frame["Vehicles"].max()) * 1.18])
    return figure


def donut(values: dict, title: str, colors: dict | None = None):
    frame = pd.DataFrame([{"Name": k, "Vehicles": v} for k, v in values.items() if v])
    if frame.empty:
        return None
    figure = px.pie(frame, names="Name", values="Vehicles", title=title, hole=.58,
                    color="Name", color_discrete_map=colors or {})
    # Values sit inside the ring; names live in the legend so small slices never collide with the title.
    figure.update_traces(textinfo="value", textposition="inside", insidetextorientation="horizontal",
                         marker={"line": {"color": T["bg"], "width": 2}},
                         hovertemplate="%{label}: %{value} vehicle(s) (%{percent})<extra></extra>")
    figure.update_layout(showlegend=True, uniformtext={"minsize": 10, "mode": "hide"},
                         legend={"orientation": "h", "y": -0.08, "x": 0.5, "xanchor": "center"})
    return figure


def _fleet_filter() -> int | None:
    fleets = (call(api().get, "/fleet/fleets", quiet=True) or {}).get("fleets", [])
    if not fleets:
        st.warning("No active fleet is assigned to you yet. Ask an administrator to assign one.", icon="🚚")
        return None
    options = {"All my fleets": None, **{f"{f['name']} ({f['vehicle_count']})": f["fleet_id"] for f in fleets}}
    return options[st.selectbox("Fleet", list(options), key="fm_fleet")]


def overview() -> None:
    ui.page_title("Fleet Overview", "Live status of the fleets assigned to you.")
    fleet_id = _fleet_filter()
    data = call(api().get, "/fleet/overview", fleet_id=fleet_id)
    if data is None:
        return
    c = data["cards"]
    ui.cards([("Vehicles", c["total_vehicles"], f"{c['awaiting_telemetry']} awaiting telemetry", "🚚", T["accent"]),
              ("Healthy", c["healthy"], None, "✔", T["success"]),
              ("Moderate", c["moderate"], None, "◆", T["warning"]),
              ("High", c["high"], None, "▲", T["high"]),
              ("Critical", c["critical"], None, "⛔", T["critical"]),
              ("Upcoming maintenance", c["upcoming_maintenance"], f"next {data['upcoming_window_days']} days",
               "📅", T["accent2"])])
    st.caption(f"Average health score: {ui.fmt_score(c['average_health_score'], 1)} · "
               f"Unread notifications: {c['unread_notifications']}")
    charts = data["charts"]
    if not c["total_vehicles"]:
        ui.empty_state("No vehicles in your fleets yet", "An administrator adds vehicles to fleets.", "🚚")
        return
    left, mid, right = st.columns(3)
    with left:
        theme.chart(risk_bar(charts["vehicles_by_risk_level"]), height=320, key="fm_risk")
    with mid:
        figure = donut({HEALTH_NAMES.get(k, k): v for k, v in charts["vehicles_by_health_category"].items()},
                       "Vehicle health", {"Good": T["success"], "Fair": T["warning"], "Poor": T["high"],
                                          "Critical": T["critical"], "Not assessed": T["awaiting"]})
        if figure is not None:
            theme.chart(figure, height=320, key="fm_health")
    with right:
        figure = donut(charts["vehicles_by_category"], "Vehicles by category")
        if figure is not None:
            theme.chart(figure, height=320, key="fm_cat")
    rows = [{"Category": cat, "Risk": RISK_NAMES[level], "Vehicles": n}
            for cat, levels in charts["risk_by_category"].items() for level, n in levels.items()]
    if rows:
        figure = px.bar(pd.DataFrame(rows), x="Category", y="Vehicles", color="Risk", barmode="stack",
                        title="Risk by category", color_discrete_map=RISK_NAME_COLORS,
                        category_orders={"Risk": [RISK_NAMES[k] for k in RISK_ORDER]})
        theme.chart(figure, height=300, key="fm_riskcat")

    left, right = st.columns([1.3, 1])
    with left:
        ui.section("Maintenance requirements", f"due in the next {data['upcoming_window_days']} days", "📅")
        ui.table(data["upcoming_maintenance"], {"vehicle_id": "Vehicle", "registration_no": "Registration",
                                                "next_maintenance_date": "Due", "maintenance_status": "Status"},
                 empty="No maintenance due in the next 30 days.")
    with right:
        ui.section("Warning notifications", "High and Critical", "⚠️")
        alerts = (call(api().get, "/notifications", limit=50, quiet=True) or {}).get("notifications", [])
        alerts = [n for n in alerts if n["severity"] in ("WARNING", "CRITICAL")][:5]
        if not alerts:
            ui.empty_state("No warnings", "No High or Critical alerts for your fleets.", "✅")
        for n in alerts:
            st.markdown(ui.notification_html(n, compact=True), unsafe_allow_html=True)
        if alerts and st.button("Open notifications →", key="fm_open_notes"):
            ui.go("notifications")


def vehicles() -> None:
    ui.page_title("Fleet Vehicles", "Filter, search and open any vehicle in your fleets.")
    fleet_id = _fleet_filter()
    vehicle_table(fleet_id=fleet_id, endpoint="/fleet/vehicles")


def predictions() -> None:
    ui.page_title("Prediction History", "Every assessment for vehicles in your fleets, newest first.")
    fleet_id = _fleet_filter()
    data = call(api().get, "/fleet/predictions", fleet_id=fleet_id, limit=500)
    if data is None:
        return
    items = data["predictions"]
    if not items:
        ui.empty_state("No predictions yet", "Predictions appear when telemetry is processed.", "📈")
        return
    frame = pd.DataFrame(items)
    frame["predicted_at"] = pd.to_datetime(frame["predicted_at"])
    frame["Risk"] = frame["risk_level"].map(RISK_NAMES).fillna("Awaiting data")
    figure = px.scatter(frame, x="predicted_at", y="risk_score", color="Risk", hover_data=["vehicle_id", "model_name"],
                        color_discrete_map=RISK_NAME_COLORS, title="Risk score per prediction",
                        labels={"predicted_at": "When", "risk_score": "Risk score"})
    figure.update_traces(marker={"size": 10, "line": {"color": T["bg"], "width": 1}})
    theme.chart(figure, height=320, key="fm_pred_scatter")
    ui.table([{**i, "risk": ui.RISK_STYLE.get(i["risk_level"], ui.RISK_STYLE[None])[0] + " " + i["risk_label"]}
              for i in items],
             {"predicted_at": "When", "vehicle_id": "Vehicle", "registration_no": "Registration",
              "vehicle_type": "Category", "fleet_name": "Fleet", "risk": "Risk", "risk_score": "Score",
              "health_score": "Health", "model_name": "Model"}, search_key="fm_pred_q")


def vehicle_table(fleet_id=None, endpoint: str = "/fleet/vehicles", show_owner: bool = True) -> None:
    with st.container(border=True):
        c1, c2, c3, c4, c5 = st.columns([1, 1, 1, 1, 1.4])
        category = c1.selectbox("Category", ["", *ui.CATEGORY_OPTIONS],
                                format_func=lambda k: ui.CATEGORY_OPTIONS.get(k, "All categories"),
                                key=f"{endpoint}_cat")
        risk = c2.selectbox("Risk", ["", *RISK_ORDER], format_func=lambda k: RISK_NAMES.get(k, "All risk levels"),
                            key=f"{endpoint}_risk")
        health = c3.selectbox("Health", ["", "GOOD", "FAIR", "POOR", "CRITICAL", "UNKNOWN"],
                              format_func=lambda k: HEALTH_NAMES.get(k, "All health"), key=f"{endpoint}_health")
        maintenance = c4.selectbox("Maintenance", ["", "required", "upcoming", "up_to_date"],
                                   format_func=lambda k: {"": "All", "required": "Required", "upcoming": "Has due date",
                                                          "up_to_date": "Up to date"}[k], key=f"{endpoint}_maint")
        search = c5.text_input("Search", placeholder="🔎 ID, registration, make", key=f"{endpoint}_q")
    data = call(api().get, endpoint, category=category, risk_level=risk, health=health,
                maintenance=maintenance, search=search, fleet_id=fleet_id)
    if data is None:
        return
    rows = [{
        "Vehicle": v["vehicle_id"], "Registration": v["registration_no"], "Category": v["vehicle_type"],
        "Fleet": v.get("fleet_name") or "—",
        **({"Owner": v.get("owner_name") or v.get("owner_email") or "—"} if show_owner else {}),
        "Risk": ui.RISK_STYLE.get(v["latest_risk_level"], ui.RISK_STYLE[None])[0] + " " + v["prediction_status"],
        "Score": ui.fmt_score(v["latest_risk_score"]), "Health": v["latest_health_score"],
        "Maintenance": v["maintenance_status"], "Next due": v["next_maintenance_date"] or "—",
        "Last assessed": ui.fmt_time(v["latest_prediction_at"]),
    } for v in data["vehicles"]]
    st.caption(f"{data['total']} vehicle(s)")
    if not rows:
        ui.empty_state("No vehicles match these filters", "Try clearing a filter or the search.", "🔎")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "Health": st.column_config.ProgressColumn("Health", min_value=0, max_value=100, format="%.1f")})
    ids = [v["vehicle_id"] for v in data["vehicles"]]
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    chosen = c1.selectbox("Open vehicle detail", ids, key=f"{endpoint}_open")
    if c2.button("Open →", key=f"{endpoint}_open_btn", width="stretch"):
        ui.go("vehicle_detail", selected_vehicle=chosen)
