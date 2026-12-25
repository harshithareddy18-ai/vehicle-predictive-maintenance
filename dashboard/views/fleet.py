"""Fleet Manager pages (data limited by the backend to the manager's fleets)."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard import theme, ui
from dashboard.theme import RISK_NAME_COLORS, T
from dashboard.ui import api, call

# Failure risk (model output band) and vehicle health (0–100 score) are separate measures.
# The backend's HEALTHY risk band is shown as "Low" failure risk, never as vehicle health.
RISK_ORDER = ["HEALTHY", "MODERATE", "HIGH", "CRITICAL", "AWAITING"]
RISK_NAMES = {"HEALTHY": "Low", "MODERATE": "Moderate", "HIGH": "High", "CRITICAL": "Critical",
              "AWAITING": "No prediction"}
HEALTH_ORDER = ["GOOD", "FAIR", "POOR", "CRITICAL", "UNKNOWN"]
HEALTH_NAMES = {"GOOD": "Good", "FAIR": "Fair", "POOR": "Poor", "CRITICAL": "Critical", "UNKNOWN": "Not assessed"}
HEALTH_NAME_COLORS = {"Good": T["success"], "Fair": T["warning"], "Poor": T["high"], "Critical": T["critical"],
                      "Not assessed": T["awaiting"]}


def health_counts(categories) -> dict:
    """Count vehicles by measured health category; a missing health score counts as UNKNOWN (not assessed)."""
    counts = dict.fromkeys(HEALTH_ORDER, 0)
    for category in categories:
        counts[category if category in counts else "UNKNOWN"] += 1
    return counts


def risk_cards(counts: dict, note: str = "latest prediction per vehicle") -> list[tuple]:
    """(label, count, note, colour) per failure-risk band."""
    return [("Low failure risk", counts.get("HEALTHY", 0), note, T["success"]),
            ("Moderate failure risk", counts.get("MODERATE", 0), note, T["warning"]),
            ("High failure risk", counts.get("HIGH", 0), note, T["high"]),
            ("Critical failure risk", counts.get("CRITICAL", 0), note, T["critical"]),
            ("No prediction yet", counts.get("AWAITING", 0), "awaiting telemetry", T["awaiting"])]


def health_cards(counts: dict) -> list[tuple]:
    """(label, count, note, colour) per measured health category."""
    return [("Good health", counts.get("GOOD", 0), "health score 80–100", T["success"]),
            ("Fair health", counts.get("FAIR", 0), "health score 60–79", T["warning"]),
            ("Poor health", counts.get("POOR", 0), "health score 40–59", T["high"]),
            ("Critical health", counts.get("CRITICAL", 0), "health score below 40", T["critical"]),
            ("Health not assessed", counts.get("UNKNOWN", 0), "no health score stored", T["awaiting"])]


def _dist_items(cards: list[tuple]) -> list[tuple]:
    return [(label, n, color) for label, n, _note, color in cards]


def risk_and_health(risk: dict, health: dict, risk_hint: str, health_hint: str) -> None:
    """Failure risk and vehicle health side by side: two separate measures, never merged."""
    left, right = st.columns(2, gap="medium")
    with left:
        ui.distribution("Failure risk", _dist_items(risk_cards(risk)), risk_hint)
    with right:
        ui.distribution("Vehicle health", _dist_items(health_cards(health)), health_hint)


def hbar(values: dict, title: str, colors: dict | None = None, order: list | None = None):
    """Horizontal bar of counts (replaces pie/donut charts). None when there is nothing to show."""
    items = [(k, values.get(k, 0)) for k in order] if order else sorted(values.items(), key=lambda kv: kv[1])
    frame = pd.DataFrame([{"Name": k, "Vehicles": v} for k, v in items])
    if frame.empty or not frame["Vehicles"].sum():
        return None
    figure = px.bar(frame, x="Vehicles", y="Name", orientation="h", text="Vehicles", title=title,
                    color="Name" if colors else None, color_discrete_map=colors or {})
    figure.update_traces(marker_line_width=0, textposition="outside", cliponaxis=False,
                         hovertemplate="%{y}: %{x} vehicle(s)<extra></extra>",
                         **({} if colors else {"marker_color": T["accent"]}))
    figure.update_layout(showlegend=False, yaxis_title=None, xaxis_title=None, bargap=.45,
                         margin={"l": 8, "r": 28, "t": 44, "b": 24})
    figure.update_xaxes(showgrid=False, showticklabels=False, range=[0, max(1, frame["Vehicles"].max()) * 1.15])
    figure.update_yaxes(showgrid=False, autorange="reversed" if order else True)
    return figure


def health_donut(counts: dict, title: str = "Vehicle health (measured score)"):
    """Kept for compatibility: now a horizontal bar."""
    return hbar({HEALTH_NAMES[k]: counts.get(k, 0) for k in HEALTH_ORDER}, title, HEALTH_NAME_COLORS,
                [HEALTH_NAMES[k] for k in HEALTH_ORDER])


def donut(values: dict, title: str, colors: dict | None = None):
    """Kept for compatibility: now a horizontal bar."""
    return hbar(values, title, colors)


def risk_bar(counts: dict, title: str = "Vehicles by failure risk"):
    return hbar({RISK_NAMES[k]: counts.get(k, 0) for k in RISK_ORDER}, title, RISK_NAME_COLORS,
                [RISK_NAMES[k] for k in RISK_ORDER])


def risk_by_category_chart(risk_by_category: dict, title: str = "Failure risk by category"):
    rows = [{"Category": ui.category_label(cat), "Failure risk": RISK_NAMES[level], "Vehicles": n}
            for cat, levels in risk_by_category.items() for level, n in levels.items() if n]
    if not rows:
        return None
    figure = px.bar(pd.DataFrame(rows), x="Vehicles", y="Category", color="Failure risk", orientation="h",
                    barmode="stack", title=title, color_discrete_map=RISK_NAME_COLORS,
                    category_orders={"Failure risk": [RISK_NAMES[k] for k in RISK_ORDER]})
    figure.update_traces(marker_line_width=0)
    figure.update_layout(yaxis_title=None, xaxis_title=None, bargap=.5, legend={"y": -0.12, "title": {"text": ""}})
    figure.update_xaxes(dtick=1 if sum(r["Vehicles"] for r in rows) <= 12 else None)
    return figure


def _fleet_filter(container=None) -> int | None:
    fleets = (call(api().get, "/fleet/fleets", quiet=True) or {}).get("fleets", [])
    if not fleets:
        st.warning("No active fleet is assigned to you yet. Ask an administrator to assign one.")
        return None
    options = {"All my fleets": None, **{f"{f['name']} ({f['vehicle_count']})": f["fleet_id"] for f in fleets}}
    return options[(container or st).selectbox("Fleet", list(options), key="fm_fleet")]


def attention_cards(vehicles: list[dict], key: str, limit: int = 3, show_owner: bool = False,
                    show_fleet: bool = False) -> None:
    """Vehicles with High/Critical failure risk or open maintenance, most urgent first."""
    urgent = [v for v in ui.sort_by_attention(vehicles)
              if v.get("latest_risk_level") in ("HIGH", "CRITICAL") or v.get("open_maintenance")]
    if not urgent:
        ui.empty_state("No vehicle needs attention",
                       "No vehicle has High or Critical failure risk or open maintenance.")
        return
    ui.vehicle_results(urgent[:limit], key, show_owner=show_owner, show_fleet=show_fleet, columns=limit)
    if len(urgent) > limit:
        st.caption(f"{len(urgent) - limit} more vehicle(s) need attention.")


def overview() -> None:
    head, pick = st.columns([3, 1], vertical_alignment="bottom")
    with head:
        ui.page_title("Fleet Overview", "Live status of the fleets assigned to you.")
    fleet_id = _fleet_filter(pick)
    data = call(api().get, "/fleet/overview", fleet_id=fleet_id)
    if data is None:
        return
    c = data["cards"]
    charts = data["charts"]
    health = health_counts(k for k, n in charts["vehicles_by_health_category"].items() for _ in range(n))
    assessed = c["total_vehicles"] - health["UNKNOWN"]
    ui.stats([("Vehicles", c["total_vehicles"]),
              ("High or critical risk", c["high"] + c["critical"], "latest prediction"),
              ("Upcoming maintenance", c["upcoming_maintenance"], f"next {data['upcoming_window_days']} days"),
              ("Average health score", "Not assessed" if c["average_health_score"] is None
               else ui.fmt_score(c["average_health_score"], 1), f"across {assessed} assessed vehicle(s)"),
              ("Unread notifications", c["unread_notifications"])])
    if not c["total_vehicles"]:
        ui.empty_state("No vehicles in your fleets yet", "An administrator adds vehicles to fleets.", "truck")
        return
    risk_and_health({"HEALTHY": c["healthy"], "MODERATE": c["moderate"], "HIGH": c["high"],
                     "CRITICAL": c["critical"], "AWAITING": c["awaiting_telemetry"]}, health,
                    "model risk band from each vehicle's latest prediction",
                    "measured 0–100 score · legacy predictions have none")

    vehicles = (call(api().get, "/fleet/vehicles", fleet_id=fleet_id, quiet=True) or {}).get("vehicles", [])
    head, link = st.columns([4, 1], vertical_alignment="bottom")
    with head:
        ui.section("Needs attention", "High or Critical failure risk, or open maintenance")
    if link.button("View all vehicles", key="fm_all_vehicles", type="tertiary", width="stretch"):
        ui.go("fleet_vehicles")
    attention_cards(vehicles, "fm_attention")

    left, right = st.columns([1.15, 1], gap="medium")
    with left:
        figure = risk_by_category_chart(charts["risk_by_category"])
        if figure is not None:
            theme.chart(figure, height=300, key="fm_riskcat")
    with right:
        ui.section("Maintenance due", f"next {data['upcoming_window_days']} days")
        ui.table([{**m, "next_maintenance_date": ui.fmt_date(m.get("next_maintenance_date"))}
                  for m in data["upcoming_maintenance"]],
                 {"vehicle_id": "Vehicle", "registration_no": "Registration",
                  "next_maintenance_date": "Due", "maintenance_status": "Status"},
                 empty="No maintenance due in the next 30 days.")

    ui.section("Warning notifications", "High and Critical")
    alerts = (call(api().get, "/notifications", limit=50, quiet=True) or {}).get("notifications", [])
    alerts = [n for n in alerts if n["severity"] in ("WARNING", "CRITICAL")][:5]
    if not alerts:
        ui.empty_state("No warnings", "No High or Critical alerts for your fleets.")
    for n in alerts:
        st.markdown(ui.notification_html(n, compact=True), unsafe_allow_html=True)
    if alerts and st.button("Open notifications", key="fm_open_notes"):
        ui.go("notifications")


def vehicles() -> None:
    head, pick = st.columns([3, 1], vertical_alignment="bottom")
    with head:
        ui.page_title("Fleet Vehicles", "Search, filter and open any vehicle in your fleets.")
    fleet_id = _fleet_filter(pick)
    vehicle_table(fleet_id=fleet_id, endpoint="/fleet/vehicles")


def predictions() -> None:
    head, pick = st.columns([3, 1], vertical_alignment="bottom")
    with head:
        ui.page_title("Prediction History", "Every assessment for vehicles in your fleets, newest first.")
    fleet_id = _fleet_filter(pick)
    data = call(api().get, "/fleet/predictions", fleet_id=fleet_id, limit=500)
    if data is None:
        return
    items = data["predictions"]
    if not items:
        ui.empty_state("No predictions yet", "Predictions appear when telemetry is processed.")
        return
    theme.chart(risk_score_chart(items), height=300, key="fm_pred_scatter")
    ui.table([{**i, "predicted_at": ui.fmt_time(i["predicted_at"]),
               "risk": ui.risk_cell(i["risk_level"], i.get("risk_level_source") == "derived from risk_score"),
               "risk_score": ui.fmt_risk_score(i["risk_score"]),
               "health_score": ui.health_cell(i["health_score"]), "model_name": ui.model_display_name(i["model_name"])}
              for i in items],
             {"predicted_at": "When", "vehicle_id": "Vehicle", "registration_no": "Registration",
              "vehicle_type": "Category", "fleet_name": "Fleet", "risk": "Failure risk", "risk_score": "Risk score",
              "health_score": "Vehicle health", "model_name": "Model"}, search_key="fm_pred_q")


def risk_score_chart(items: list[dict], title: str = "Failure-risk score per prediction"):
    """Risk score over time; one restrained marker per prediction, coloured by its band."""
    frame = pd.DataFrame(items)
    frame["predicted_at"] = pd.to_datetime(frame["predicted_at"], format="ISO8601")
    frame["Failure risk"] = frame["risk_level"].map(RISK_NAMES).fillna(RISK_NAMES["AWAITING"])
    figure = px.scatter(frame, x="predicted_at", y="risk_score", color="Failure risk",
                        hover_data=["vehicle_id", "model_name"], color_discrete_map=RISK_NAME_COLORS, title=title,
                        labels={"predicted_at": "", "risk_score": "Risk score"},
                        category_orders={"Failure risk": [RISK_NAMES[k] for k in RISK_ORDER]})
    figure.update_traces(marker={"size": 7, "opacity": .9, "line": {"width": 0}})
    figure.update_yaxes(range=[-0.02, 1.02])
    return figure


VIEW_KEY = "vehicle_view"


def vehicle_table(fleet_id=None, endpoint: str = "/fleet/vehicles", show_owner: bool = True) -> None:
    """Vehicle browser: search, category, status and risk filters, card/table view."""
    key = endpoint.strip("/").replace("/", "_")
    search_col, category_col, view_col = st.columns([2, 2.2, 1.4], vertical_alignment="bottom")
    search = search_col.text_input("Search", placeholder="Vehicle ID, registration or make", key=f"{endpoint}_q")
    category = category_col.segmented_control(
        "Category", ["", *ui.CATEGORY_OPTIONS], default="", key=f"{endpoint}_cat",
        format_func=lambda k: ui.CATEGORY_OPTIONS.get(k, "All") if k != "ev" else "EV")
    view = view_col.segmented_control("View", ["Cards", "Table"], default="Cards", key=f"{key}_{VIEW_KEY}")
    c1, c2, c3, c4 = st.columns(4)
    risk = c1.selectbox("Failure risk", ["", *RISK_ORDER],
                        format_func=lambda k: f"{RISK_NAMES[k]} failure risk" if k in RISK_SHORT_KEYS
                        else RISK_NAMES.get(k, "All risk levels"), key=f"{endpoint}_risk")
    health = c2.selectbox("Health", ["", "GOOD", "FAIR", "POOR", "CRITICAL", "UNKNOWN"],
                          format_func=lambda k: HEALTH_NAMES.get(k, "All health"), key=f"{endpoint}_health")
    maintenance = c3.selectbox("Maintenance", ["", "required", "upcoming", "up_to_date"],
                               format_func=lambda k: {"": "All", "required": "Required", "upcoming": "Has due date",
                                                      "up_to_date": "Up to date"}[k], key=f"{endpoint}_maint")
    data = call(api().get, endpoint, category=category or "", risk_level=risk, health=health,
                maintenance=maintenance, search=search, fleet_id=fleet_id)
    if data is None:
        return
    statuses = sorted({ui.operating_status_text(v.get("operating_status")) for v in data["vehicles"]})
    status = c4.selectbox("Operating status", ["", *statuses], format_func=lambda k: k or "All statuses",
                          key=f"{endpoint}_status")
    items = [v for v in data["vehicles"] if not status or ui.operating_status_text(v.get("operating_status")) == status]
    st.caption(f"{len(items)} vehicle(s)" + (f" of {data['total']}" if len(items) != data["total"] else ""))
    if not items:
        ui.empty_state("No vehicles match these filters", "Clear a filter or the search to see more vehicles.", "search")
        return
    ui.vehicle_results(ui.sort_by_attention(items), key, view=view or "Cards", show_owner=show_owner,
                       show_fleet=True)


RISK_SHORT_KEYS = ("HEALTHY", "MODERATE", "HIGH", "CRITICAL")
