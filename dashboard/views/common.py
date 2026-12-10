"""Views shared by every role (data scope is enforced by the backend)."""

from __future__ import annotations

import json

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from dashboard import theme, ui
from dashboard.api_client import ApiError
from dashboard.theme import RISK_COLORS, T
from dashboard.ui import api, call

MODEL_LABELS = {"xgboost": "XGBoost", "random_forest": "Random Forest"}
STATUS_LABELS = {"NORMAL": "✔ Normal", "ABOVE_NORMAL": "▲ Above normal", "BELOW_NORMAL": "▼ Below normal"}


# ------------------------------------------------------------------ gauges

def risk_gauge(score: float, level: str | None, thresholds: dict | None) -> go.Figure:
    t = thresholds or {"moderate": 0.4, "high": 0.7, "critical": 0.9}
    figure = go.Figure(go.Indicator(
        mode="gauge+number", value=float(score), number={"valueformat": ".2f", "font": {"size": 40}},
        title={"text": "Failure risk score (0–1)", "font": {"size": 14, "color": T["text2"]}},
        gauge={"axis": {"range": [0, 1], "tickcolor": T["muted"], "tickfont": {"color": T["text2"]}},
               "bar": {"color": RISK_COLORS.get(level, T["accent"]), "thickness": 0.28},
               "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
               "steps": [{"range": [0, t["moderate"]], "color": "rgba(34,197,94,.16)"},
                         {"range": [t["moderate"], t["high"]], "color": "rgba(245,158,11,.16)"},
                         {"range": [t["high"], t["critical"]], "color": "rgba(251,146,60,.18)"},
                         {"range": [t["critical"], 1], "color": "rgba(239,68,68,.2)"}]}))
    figure.update_layout(margin={"t": 60, "b": 10, "l": 25, "r": 25})
    return figure


def health_gauge(score: float, category: str | None) -> go.Figure:
    tone = theme.HEALTH_COLORS.get(category or "UNKNOWN", T["accent"])
    figure = go.Figure(go.Indicator(
        mode="gauge+number", value=float(score), number={"suffix": " / 100", "font": {"size": 34}},
        title={"text": f"Health score · {(category or 'n/a').title()}", "font": {"size": 14, "color": T["text2"]}},
        gauge={"axis": {"range": [0, 100], "tickcolor": T["muted"], "tickfont": {"color": T["text2"]}},
               "bar": {"color": tone, "thickness": 0.28}, "bgcolor": "rgba(0,0,0,0)", "borderwidth": 0,
               "steps": [{"range": [0, 40], "color": "rgba(239,68,68,.16)"},
                         {"range": [40, 60], "color": "rgba(251,146,60,.16)"},
                         {"range": [60, 80], "color": "rgba(245,158,11,.14)"},
                         {"range": [80, 100], "color": "rgba(34,197,94,.16)"}]}))
    figure.update_layout(margin={"t": 60, "b": 10, "l": 25, "r": 25})
    return figure


def sensor_chart(indicators: list[dict]) -> go.Figure | None:
    """Each sensor's latest value as a position inside its normal band (0% = low edge, 100% = high edge)."""
    rows = []
    for item in indicators:
        low, high, value = item.get("normal_low"), item.get("normal_high"), item.get("value")
        if None in (low, high, value) or high == low:
            continue
        rows.append({"Sensor": item["label"], "Position in normal band (%)": 100 * (value - low) / (high - low),
                     "Status": STATUS_LABELS.get(item["status"], item["status"]),
                     "Value": value, "Band": f"{low} – {high}"})
    if not rows:
        return None
    frame = pd.DataFrame(rows)
    figure = px.bar(frame, y="Sensor", x="Position in normal band (%)", color="Status", orientation="h",
                    hover_data={"Value": True, "Band": True},
                    color_discrete_map={"✔ Normal": T["success"], "▲ Above normal": T["critical"],
                                        "▼ Below normal": T["warning"]},
                    title="Latest reading vs. normal band")
    figure.add_vrect(x0=0, x1=100, fillcolor="rgba(56,189,248,.06)", line_width=0)
    figure.add_vline(x=0, line_dash="dot", line_color=T["muted"])
    figure.add_vline(x=100, line_dash="dot", line_color=T["muted"])
    return figure


# ------------------------------------------------------------------ prediction report

def prediction_result(prediction: dict | None, vehicle: dict | None = None) -> None:
    if not prediction:
        ui.empty_state("No prediction yet",
                       "Upload a telemetry CSV to get this vehicle's first assessment.", "📭")
        return
    a = prediction.get("assessment") or {}
    level = prediction["risk_level"]
    head_left, head_right = st.columns([3, 2], vertical_alignment="center")
    with head_left:
        st.markdown(f'{ui.risk_badge(level, prediction.get("risk_label"))} '
                    f'<span class="vpm-muted">Prediction #{prediction["prediction_id"]} · '
                    f'{ui.fmt_time(prediction["predicted_at"])}</span>', unsafe_allow_html=True)
    with head_right:
        if vehicle:
            st.markdown(f'<div class="vpm-muted" style="text-align:right">{ui.esc(vehicle["vehicle_id"])} · '
                        f'{ui.esc(vehicle.get("registration_no"))} · {ui.esc(vehicle.get("category"))}</div>',
                        unsafe_allow_html=True)
    tone = RISK_COLORS.get(level, T["accent"])
    ui.cards([
        ("Risk category", ui.RISK_STYLE.get(level, ui.RISK_STYLE[None])[1], "configurable bands", "🎯", tone),
        ("Risk score", ui.fmt_score(prediction["risk_score"]), "model output · uncalibrated", "📈", tone),
        ("Health score", ui.fmt_score(prediction.get("health_score"), 1),
         f"0–100 · {(prediction.get('health_category') or 'n/a').title()}", "❤️",
         theme.HEALTH_COLORS.get(prediction.get("health_category") or "UNKNOWN")),
        ("Model", str(prediction["model_name"]).replace("_", "_\u200b"), "existing trained model", "🧠", T["accent2"]),
    ])
    if prediction.get("risk_level_source") == "derived from risk_score":
        st.caption("This older prediction pre-dates stored risk levels; its level is derived from the score.")
    g1, g2 = st.columns(2)
    with g1:
        theme.chart(risk_gauge(prediction["risk_score"], level, a.get("thresholds")), height=260,
                    key=f"rg_{prediction['prediction_id']}")
    with g2:
        if prediction.get("health_score") is not None:
            theme.chart(health_gauge(prediction["health_score"], prediction.get("health_category")), height=260,
                        key=f"hg_{prediction['prediction_id']}")
        else:
            ui.empty_state("No health score", "This prediction pre-dates health scoring.", "❔")
    if a:
        ui.section("Assessment details", icon="🧾")
        st.markdown(
            f'<div class="vpm-panel"><dl class="vpm-kv">'
            f'<dt>Assessment window</dt><dd>{ui.fmt_time(a.get("window_start"))} → {ui.fmt_time(a.get("window_end"))}</dd>'
            f'<dt>Readings in window</dt><dd>{a.get("window_rows")} of {a.get("rows_scored")} scored</dd>'
            f'<dt>Classified pre-failure</dt><dd>{a.get("failure_predicted_rows_in_window")} reading(s) in window</dd>'
            f'<dt>Peak / mean score</dt><dd>{ui.fmt_score(a.get("peak_risk_score"))} / {ui.fmt_score(a.get("mean_risk_score"))}</dd>'
            f'<dt>Component-level</dt><dd>{ui.esc(a.get("component_level_prediction", "Not available."))}</dd>'
            f'</dl></div>', unsafe_allow_html=True)
        thresholds = a.get("thresholds") or {}
        if thresholds:
            st.caption(f"Risk bands: Moderate ≥ {thresholds.get('moderate')}, High ≥ {thresholds.get('high')}, "
                       f"Critical ≥ {thresholds.get('critical')} (configurable). {a.get('calibration', '')}")
        indicators = a.get("sensor_indicators") or []
        warnings = [i for i in indicators if i.get("status") != "NORMAL" and i.get("counts_toward_health", True)]
        if warnings:
            ui.section("Warning details", f"{len(warnings)} sensor(s) outside their normal band", "⚠️")
            for item in warnings:
                st.markdown(f'<div class="vpm-note" style="--tone:{T["warning"]}"><div class="t">'
                            f'{STATUS_LABELS.get(item["status"], item["status"])} · {ui.esc(item["label"])}</div>'
                            f'<div class="m">Latest value {item["value"]} · normal band '
                            f'{item["normal_low"]} – {item["normal_high"]}</div></div>', unsafe_allow_html=True)
        if indicators:
            ui.section("Sensor summary", "latest reading", "📟")
            figure = sensor_chart(indicators)
            if figure is not None:
                theme.chart(figure, height=max(260, 34 * len(indicators) + 90), key=f"sc_{prediction['prediction_id']}")
            with st.expander("Sensor table"):
                frame = pd.DataFrame(indicators)
                frame["status"] = frame["status"].map(STATUS_LABELS).fillna(frame["status"])
                st.dataframe(frame[[c for c in ("label", "value", "normal_low", "normal_high", "status")
                                    if c in frame.columns]].rename(columns={
                                        "label": "Sensor", "value": "Value", "normal_low": "Normal low",
                                        "normal_high": "Normal high", "status": "Status"}),
                             hide_index=True, width="stretch")
                st.caption(a.get("method", ""))
    recommendations(prediction.get("recommendations") or [])


def recommendations(items: list[dict]) -> None:
    ui.section("Recommended actions", icon="💡")
    if not items:
        st.caption("No recommendations stored for this prediction.")
        return
    icons = {"CRITICAL": "⛔", "HIGH": "▲", "MEDIUM": "◆", "LOW": "✔"}
    tones = {"CRITICAL": T["critical"], "HIGH": T["high"], "MEDIUM": T["warning"], "LOW": T["success"]}
    for item in items:
        st.markdown(f'<div class="vpm-note" style="--tone:{tones.get(item["priority"], T["accent"])}">'
                    f'<div class="t">{icons.get(item["priority"], "•")} {ui.esc(item["action"])}</div>'
                    f'<div class="m">{ui.esc(item.get("explanation"))}</div>'
                    f'<div class="meta">Priority {ui.esc(item["priority"])}</div></div>', unsafe_allow_html=True)
    st.caption("Recommendations are rule-based guidance derived from the risk level and sensor bands; "
               "they do not replace inspection by a qualified technician.")


# ------------------------------------------------------------------ history

def prediction_history(vehicle_id: str) -> None:
    data = call(api().get, f"/vehicles/{vehicle_id}/predictions")
    if data is None:
        return
    items = data["predictions"]
    if not items:
        ui.empty_state("No predictions yet", "Upload telemetry to start this vehicle's history.", "📈")
        return
    frame = pd.DataFrame(items)
    frame["predicted_at"] = pd.to_datetime(frame["predicted_at"])
    chart = go.Figure()
    chart.add_trace(go.Scatter(x=frame["predicted_at"], y=frame["risk_score"], name="Risk score (0–1)",
                               mode="lines+markers", line={"color": T["accent"], "width": 2.5},
                               marker={"color": [RISK_COLORS.get(r, T["accent"]) for r in frame["risk_level"]],
                                       "size": 10, "line": {"color": T["bg"], "width": 1.5}}))
    if frame["health_score"].notna().any():
        chart.add_trace(go.Scatter(x=frame["predicted_at"], y=frame["health_score"], name="Health score (0–100)",
                                   mode="lines+markers", yaxis="y2", line={"dash": "dot", "color": T["accent2"]}))
    chart.update_layout(title="Risk and health over time", yaxis={"title": "Risk score", "range": [0, 1.05]},
                        yaxis2={"title": "Health", "overlaying": "y", "side": "right", "range": [0, 105],
                                "showgrid": False, "tickfont": {"color": T["text2"]}})
    theme.chart(chart, height=330, key=f"hist_{vehicle_id}")

    rows = []
    for item in items:
        change = item.get("change_from_previous") or {}
        rows.append({
            "ID": item["prediction_id"], "When": ui.fmt_time(item["predicted_at"]),
            "Risk": ui.RISK_STYLE.get(item["risk_level"], ui.RISK_STYLE[None])[0] + " " + item["risk_label"],
            "Score": ui.fmt_score(item["risk_score"]), "Health": ui.fmt_score(item["health_score"], 1),
            "Δ score vs previous": ui.fmt_score(change.get("risk_score_delta")) if change else "—",
            "Δ health": ui.fmt_score(change.get("health_score_delta"), 1) if change else "—",
            "Model": item["model_name"], "Source": "CSV upload" if item.get("upload_id") else "API / legacy",
            "Top recommendation": item.get("top_recommendation") or "—",
            "Requested by": item.get("requested_by_email") or "—",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

    if len(items) >= 2:
        ui.section("Compare two predictions", icon="⚖️")
        options = {f"#{i['prediction_id']} · {ui.fmt_time(i['predicted_at'])}": i for i in items}
        labels = list(options)
        c1, c2 = st.columns(2)
        newer = options[c1.selectbox("Prediction", labels, index=0, key=f"cmp_a_{vehicle_id}")]
        older = options[c2.selectbox("Compared with", labels, index=1, key=f"cmp_b_{vehicle_id}")]
        delta = float(newer["risk_score"]) - float(older["risk_score"])
        health_delta = (float(newer["health_score"]) - float(older["health_score"])
                        if newer["health_score"] is not None and older["health_score"] is not None else None)
        ui.cards([
            ("Risk level", f"{older['risk_label']} → {newer['risk_label']}", None, "🎯"),
            ("Risk score change", f"{delta:+.2f}", "positive = riskier", "📈",
             T["critical"] if delta > 0 else T["success"]),
            ("Health change", "—" if health_delta is None else f"{health_delta:+.1f}", "negative = worse", "❤️",
             T["success"] if (health_delta or 0) >= 0 else T["critical"]),
        ])


# ------------------------------------------------------------------ health + telemetry

def health_view(vehicle: dict) -> None:
    latest = vehicle.get("latest_prediction")
    score = vehicle.get("latest_health_score")
    left, right = st.columns([1, 2])
    with left:
        if score is None:
            ui.empty_state("Not assessed yet", "Health is computed from the first telemetry upload.", "❤️")
        else:
            theme.chart(health_gauge(score, vehicle.get("health_category")), height=270,
                        key=f"hv_{vehicle['vehicle_id']}")
            a = (latest or {}).get("assessment") or {}
            st.caption(f"Model component {ui.fmt_score(a.get('model_health'), 1)} · sensor component "
                       f"{ui.fmt_score(a.get('sensor_health'), 1)} · weight {a.get('model_weight')}. "
                       "Health is a documented rule on top of the ML output, not an ML prediction itself.")
    with right:
        telemetry = call(api().get, f"/vehicles/{vehicle['vehicle_id']}/telemetry", limit=500, quiet=True)
        if telemetry is None:
            st.warning("Telemetry storage is unavailable right now.", icon="⚠️")
            return
        if not telemetry["readings"]:
            ui.empty_state("No telemetry stored", "Readings appear here after a CSV is processed.", "📟")
            return
        frame = pd.DataFrame(telemetry["readings"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"])
        labels = telemetry["feature_labels"]
        chosen = st.multiselect("Sensors", telemetry["features"], default=telemetry["features"][:3],
                                format_func=lambda f: labels.get(f, f), key=f"sensors_{vehicle['vehicle_id']}")
        if chosen:
            long = frame.melt(id_vars=["timestamp"], value_vars=chosen, var_name="sensor", value_name="value")
            long["sensor"] = long["sensor"].map(lambda f: labels.get(f, f))
            figure = px.line(long.sort_values("timestamp"), x="timestamp", y="value", color="sensor",
                             title="Stored sensor readings")
            theme.chart(figure, height=330, key=f"tel_{vehicle['vehicle_id']}")
        st.caption(f"{telemetry['total']} most recent readings.")


# ------------------------------------------------------------------ maintenance

def maintenance_view(vehicle: dict, allow_add: bool = True) -> None:
    data = call(api().get, f"/vehicles/{vehicle['vehicle_id']}/maintenance")
    if data is None:
        return
    records = data["records"]
    costed = [r for r in records if r.get("cost") is not None]
    upcoming = sorted(str(r["next_due_date"]) for r in records if r.get("next_due_date"))
    ui.cards([("Records", len(records), None, "🔧"),
              ("With recorded cost", len(costed), "user-entered only", "💳", T["accent2"]),
              ("Next due date", upcoming[-1] if upcoming else "—", "latest planned", "📅", T["warning"])])
    ui.section("Service history", icon="🗂️")
    ui.table(records, {
        "maintenance_date": "Date", "maintenance_type": "Type", "status": "Status",
        "component_id": "Component", "cost": "Cost", "currency": "Currency",
        "next_due_date": "Next due", "description": "Notes", "source": "Source",
        "created_by_email": "Recorded by"}, empty="No maintenance recorded yet.",
        search_key=f"maint_q_{vehicle['vehicle_id']}")
    if not allow_add:
        return
    with st.expander("➕ Record maintenance"):
        with st.form(f"maint_{vehicle['vehicle_id']}", clear_on_submit=True, border=False):
            c1, c2, c3 = st.columns(3)
            date = c1.date_input("Date", value=pd.Timestamp.today().date())
            mtype = c2.text_input("Type", placeholder="e.g. Brake inspection")
            status = c3.selectbox("Status", ["completed", "scheduled", "in_progress", "cancelled"])
            c4, c5, c6 = st.columns(3)
            cost = c4.number_input("Cost (optional)", min_value=0.0, value=0.0, step=100.0)
            currency = c5.text_input("Currency (ISO, e.g. INR)", max_chars=3)
            has_due = c6.checkbox("Set next due date")
            next_due = c6.date_input("Next due", value=pd.Timestamp.today().date(), disabled=not has_due)
            notes = st.text_area("Notes", max_chars=4000)
            if st.form_submit_button("Save record", type="primary"):
                if len(mtype.strip()) < 2:
                    st.error("Enter the maintenance type.", icon="✏️")
                elif cost > 0 and len(currency.strip()) != 3:
                    st.error("Enter a 3-letter currency code for the cost, or leave the cost at 0.", icon="💱")
                else:
                    body = {"maintenance_date": str(date), "maintenance_type": mtype, "status": status,
                            "description": notes or None,
                            "next_due_date": str(next_due) if has_due else None}
                    if cost > 0:
                        body.update(cost=cost, currency=currency.strip().upper())
                    if call(api().post, f"/vehicles/{vehicle['vehicle_id']}/maintenance", body):
                        ui.toast("Maintenance record saved", "🔧")
                        st.rerun()


def passport_view(vehicle_id: str) -> None:
    passport = call(api().get, f"/vehicles/{vehicle_id}/passport")
    if passport is None:
        return
    v, condition = passport["vehicle"], passport["current_condition"]
    level = None if condition["prediction_status"] == "Awaiting Telemetry Data" else next(
        (k for k, s in ui.RISK_STYLE.items() if k and condition["prediction_status"].startswith(s[1])), None)
    st.markdown(
        f'<div class="vpm-panel" style="background:linear-gradient(135deg,#132036,#141D2D)">'
        f'<div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:.6rem">'
        f'<div><div class="vpm-muted">MAINTENANCE PASSPORT</div><h3 style="margin:.1rem 0">{ui.esc(v["vehicle_id"])} · '
        f'{ui.esc(v["registration_no"])}</h3><div class="vpm-sub">{ui.esc(passport["category"])} · '
        f'{ui.esc(v["make"] or "—")} {ui.esc(v["model_name"] or "")} · {ui.esc(v["manufacturing_year"] or "—")}</div></div>'
        f'<div style="text-align:right">{ui.risk_badge(level, condition["prediction_status"])}'
        f'<div class="vpm-muted" style="margin-top:.4rem">Generated {ui.fmt_time(passport["generated_at"])}</div></div>'
        f'</div><hr><dl class="vpm-kv">'
        f'<dt>Owner</dt><dd>{ui.esc(v.get("owner_name") or v.get("owner_email") or "Unassigned")}</dd>'
        f'<dt>Fleet</dt><dd>{ui.esc(v.get("fleet_name") or "Unassigned")}</dd>'
        f'<dt>Operating status</dt><dd>{ui.esc(v["operating_status"])}</dd>'
        f'<dt>Registered</dt><dd>{ui.fmt_time(v.get("registered_at"))}</dd>'
        f'<dt>Next maintenance</dt><dd>{ui.esc(condition.get("next_maintenance_date") or "—")}</dd>'
        f'<dt>Health</dt><dd>{ui.esc(ui.fmt_score(condition.get("latest_health_score"), 1))}</dd>'
        f'</dl></div>', unsafe_allow_html=True)
    ui.section("Components", icon="⚙️")
    ui.table(passport["components"], {"component_id": "Component", "component_name": "Name",
                                      "status": "Status", "installation_date": "Installed"})
    ui.section("Service record", icon="🔧")
    ui.table(passport["maintenance_records"], {"maintenance_date": "Date", "maintenance_type": "Type",
                                               "status": "Status", "cost": "Cost", "currency": "Currency",
                                               "next_due_date": "Next due", "description": "Notes"},
             empty="No maintenance recorded yet.")
    costs = passport["maintenance_cost"]
    if costs["totals_by_currency"]:
        st.markdown("**Recorded maintenance cost:** " + ", ".join(
            f"{amount:,.2f} {currency}" for currency, amount in costs["totals_by_currency"].items()))
    st.caption(costs["note"])
    ui.section("Failure history", icon="🧯")
    ui.table(passport["failure_records"], {"failure_timestamp": "When", "failure_type": "Type",
                                           "severity": "Severity", "component_id": "Component",
                                           "source": "Source"}, empty="No failures recorded.")
    ui.section("Recent assessments", icon="📈")
    ui.table([{**p, "risk": p["risk_label"]} for p in passport["recent_predictions"]],
             {"predicted_at": "When", "risk": "Risk", "risk_score": "Score", "health_score": "Health",
              "model_name": "Model"}, empty="No predictions yet.")
    st.download_button("⬇ Download passport (JSON)", json.dumps(passport, indent=2, default=str),
                       file_name=f"maintenance_passport_{v['vehicle_id']}.json", mime="application/json")
    future_ready_costs()


def future_ready_costs() -> None:
    ui.section("Cost estimation & spare parts", icon="🧩")
    st.markdown(
        '<div class="future"><b>🚧 Future-ready · not active.</b> The datasets contain no part prices, '
        'labour rates or inventory, so this system does not estimate repair costs or show spare-part '
        'availability. Recorded maintenance costs above are only what users entered. A parts catalogue '
        'or supplier integration can be connected here later.</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------ upload workflow

def upload_view(vehicle: dict) -> None:
    vid = vehicle["vehicle_id"]
    domain = vehicle.get("domain")
    categories = call(api().get, "/telemetry/categories", quiet=True) or {}
    info = categories.get(domain, {})
    limit_mib = info.get("max_upload_bytes", 0) // (1024 * 1024) or "?"
    result = st.session_state.get(f"upload_result_{vid}")
    processed = st.session_state.get(f"process_result_{vid}")
    steps = st.columns(3)
    for column, (n, title, done) in zip(steps, (
            (1, "Upload CSV", result is not None),
            (2, "Validate & preview", bool(result and result["status"] != "REJECTED")),
            (3, "Process & predict", processed is not None))):
        column.markdown(ui.card_html(f"Step {n}", ("✔ " if done else "") + title, None, "✅" if done else f"{n}\ufe0f\u20e3",
                                     T["success"] if done else T["border"]), unsafe_allow_html=True)
    st.write("")
    left, right = st.columns([1.6, 1])
    with right:
        n_sensors = len(info.get("required_columns", [])) - 1 if info else "?"
        st.markdown(
            f'<div class="vpm-panel"><b>CSV format · {ui.esc(vehicle.get("category"))}</b>'
            f'<div class="vpm-muted" style="margin:.4rem 0">.csv only · up to {limit_mib} MiB · 5,000 rows · UTF-8</div>'
            f'<div class="vpm-sub">Required: <code>timestamp</code> + {n_sensors} sensor columns. Optional: '
            f'record_id, component_id, vehicle_id (must match this vehicle). Label columns such as '
            f'failure_within_next_24h are rejected. Timestamps are ISO 8601 (UTC when no offset is given).'
            f'</div></div>', unsafe_allow_html=True)
        with st.expander("Required columns"):
            st.code(",".join(info.get("required_columns", [])) or "unavailable", language="text")
        for label, path, params, name in (
                ("⬇ Empty template", f"/telemetry/templates/{domain}", {}, f"{domain}_template.csv"),
                ("⬇ Sample · normal", f"/telemetry/samples/{domain}", {"scenario": "normal"},
                 f"{domain}_sample_normal.csv"),
                ("⬇ Sample · pre-failure", f"/telemetry/samples/{domain}", {"scenario": "failure"},
                 f"{domain}_sample_failure.csv")):
            content = call(api().download, path, quiet=True, **params)
            if content is not None:
                st.download_button(label, content, file_name=name, mime="text/csv", key=f"dl_{name}_{vid}",
                                   width="stretch")
        st.caption("Samples are rows from the project's synthetic datasets (feature columns only).")
    with left:
        file = st.file_uploader("Drag and drop a telemetry CSV here, or browse", type=["csv"],
                                key=f"uploader_{vid}", help=f"Up to {limit_mib} MiB")
        if file is not None:
            st.caption(f"Selected **{file.name}** · {file.size / 1024:.1f} KiB")
        if file is not None and st.button("Validate file", type="primary", key=f"validate_{vid}"):
            with st.status("Validating CSV…", expanded=False) as status:
                status.write("Uploading to the server")
                uploaded = call(api().upload, f"/vehicles/{vid}/uploads", file.name, file.getvalue())
                status.write("Checking structure, types, timestamps and duplicates")
                status.update(label="Validation finished" if uploaded else "Upload failed",
                              state="complete" if uploaded else "error")
            st.session_state[f"upload_result_{vid}"] = uploaded
            st.session_state.pop(f"process_result_{vid}", None)
            result, processed = uploaded, None

    if result:
        ui.section("Validation result", icon="🧪")
        if result["status"] == "VALIDATED":
            st.success(f"Valid: {result['valid_rows']} rows ready. Nothing has been scored yet.", icon="✅")
        elif result["status"] == "PROCESSED":
            st.success("This upload has been processed.", icon="✅")
        else:
            st.error(f"Rejected: {result['error_count']} problem(s). Fix the file and upload it again.", icon="⛔")
        ui.cards([("Rows", result["total_rows"], None, "🧾"),
                  ("Columns", len(result.get("columns") or []), None, "🧱", T["accent2"]),
                  ("Valid rows", result["valid_rows"], None, "✔", T["success"]),
                  ("Invalid rows", result["invalid_rows"], None, "✖",
                   T["critical"] if result["invalid_rows"] else T["border"]),
                  ("Duplicates", result["duplicate_rows"], None, "⧉",
                   T["warning"] if result["duplicate_rows"] else T["border"])])
        if result["errors"]:
            ui.section("Validation errors", f"{result['error_count']} total", "⛔")
            st.dataframe(pd.DataFrame(result["errors"]).rename(columns={"row": "CSV line", "error": "Problem"}),
                         hide_index=True, width="stretch")
        for warning in result.get("warnings", []):
            st.warning(warning, icon="⚠️")
        if result["preview"]:
            ui.section("Preview", "first rows", "👁️")
            st.dataframe(pd.DataFrame(result["preview"]), hide_index=True, width="stretch")
        if result["can_process"]:
            model = st.radio("Model", list(MODEL_LABELS), format_func=MODEL_LABELS.get, horizontal=True,
                             key=f"model_{vid}")
            if st.button("Process CSV", type="primary", key=f"process_{vid}"):
                with st.status("Scoring with the existing trained model…", expanded=False) as status:
                    done = call(api().post, f"/vehicles/{vid}/uploads/{result['upload_id']}/process",
                                {"model_type": model})
                    status.update(label="Prediction stored" if done else "Processing failed",
                                  state="complete" if done else "error")
                if done:
                    st.session_state[f"process_result_{vid}"] = done
                    st.session_state[f"upload_result_{vid}"] = {**result, "can_process": False, "status": "PROCESSED"}
                    ui.toast("Prediction stored", "🎯")
                    st.rerun()
    if processed:
        ui.section("Prediction report", icon="🎯")
        if processed.get("alerts_created"):
            st.info(f"{processed['alerts_created']} notification(s) sent to the owner, fleet manager"
                    f"{' and administrators' if processed['prediction']['risk_level'] == 'CRITICAL' else ''}.",
                    icon="🔔")
        if not processed.get("telemetry_published", True):
            st.warning("The prediction is stored, but the telemetry charts may lag (telemetry storage issue).",
                       icon="⚠️")
        prediction_result(processed["prediction"], vehicle)


# ------------------------------------------------------------------ uploads list

def uploads_list(vehicle_id: str) -> None:
    data = call(api().get, f"/vehicles/{vehicle_id}/uploads")
    if data:
        ui.table(data["uploads"], {"created_at": "Uploaded", "original_filename": "File", "status": "Status",
                                   "total_rows": "Rows", "valid_rows": "Valid", "error_count": "Errors",
                                   "model_type": "Model", "risk_level": "Risk", "uploaded_by_email": "By"},
                 empty="No uploads yet.")


# ------------------------------------------------------------------ vehicle detail

def vehicle_detail(vehicle_id: str | None, can_upload: bool = True) -> None:
    if not vehicle_id:
        ui.empty_state("Choose a vehicle first", icon="🚗")
        return
    vehicle = call(api().get, f"/vehicles/{vehicle_id}")
    if vehicle is None:
        return
    icon = ui.CATEGORY_ICONS.get(vehicle["category"], "🚗")
    owner = vehicle.get("owner_name") or vehicle.get("owner_email") or "Unassigned"
    st.markdown(
        f'<div class="vpm-panel" style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:.8rem">'
        f'<div><h3 style="margin:0">{icon} {ui.esc(vehicle["vehicle_id"])} · {ui.esc(vehicle["registration_no"])}</h3>'
        f'<div class="vpm-sub">{ui.esc(vehicle["category"])} · {ui.esc(vehicle.get("make") or "")} '
        f'{ui.esc(vehicle.get("model_name") or "")} · {ui.esc(vehicle.get("manufacturing_year") or "")}</div>'
        f'<div class="vpm-muted" style="margin-top:.3rem">Owner: {ui.esc(owner)} · Fleet: '
        f'{ui.esc(vehicle.get("fleet_name") or "Unassigned")} · Status: {ui.esc(vehicle["operating_status"])}</div></div>'
        f'<div style="min-width:220px">{ui.risk_badge(vehicle["latest_risk_level"], vehicle["prediction_status"])}'
        f'{ui.health_bar(vehicle.get("latest_health_score"))}</div></div>', unsafe_allow_html=True)
    st.write("")
    tabs = st.tabs(["🎯 Latest prediction", "📈 History", "❤️ Health & telemetry", "🔧 Maintenance", "📘 Passport"]
                   + (["⬆️ Upload telemetry"] if can_upload else []) + ["🗂️ Uploads"])
    with tabs[0]:
        prediction_result(vehicle.get("latest_prediction"), vehicle)
    with tabs[1]:
        prediction_history(vehicle_id)
    with tabs[2]:
        health_view(vehicle)
    with tabs[3]:
        maintenance_view(vehicle)
    with tabs[4]:
        passport_view(vehicle_id)
    if can_upload:
        with tabs[5]:
            upload_view(vehicle)
    with tabs[-1]:
        uploads_list(vehicle_id)


# ------------------------------------------------------------------ notifications page + account

def notifications_page() -> None:
    ui.page_title("Notifications", "Alerts are stored in the database and shown here and in the 🔔 bell.")
    only_unread = st.toggle("Unread only", value=False)
    data = call(api().get, "/notifications", unread_only=only_unread, limit=200)
    if data is None:
        return
    items = data["notifications"]
    channels = data["delivery_channels"]
    critical = sum(1 for n in items if n["severity"] == "CRITICAL" and n["status"] == "UNREAD")
    ui.cards([("Unread", data["unread_count"], None, "🔔", T["accent"]),
              ("Unread critical", critical, None, "🚨", T["critical"] if critical else T["border"]),
              ("Shown", len(items), "most recent first", "🗂️", T["accent2"])])
    st.caption(f"Delivery: in-app ✔ · email: {channels['email']} · SMS: {channels['sms']}")
    if data["unread_count"] and st.button(f"Mark all {data['unread_count']} as read"):
        call(api().post, "/notifications/read-all")
        ui.toast("All notifications marked as read")
        st.rerun()
    if not items:
        ui.empty_state("You're all caught up", "No notifications to show.", "🔕")
    for n in items:
        text, actions = st.columns([6, 1.3], vertical_alignment="center")
        text.markdown(ui.notification_html(n), unsafe_allow_html=True)
        with actions:
            if n.get("vehicle_id") and st.button("Open vehicle", key=f"np_open_{n['notification_id']}",
                                                 width="stretch"):
                call(api().post, f"/notifications/{n['notification_id']}/read", quiet=True)
                ui.go("vehicle_detail", selected_vehicle=n["vehicle_id"])
            if n["status"] == "UNREAD" and st.button("Mark read", key=f"np_read_{n['notification_id']}",
                                                     width="stretch"):
                call(api().post, f"/notifications/{n['notification_id']}/read")
                ui.toast("Notification marked as read")
                st.rerun()


def account_page() -> None:
    ui.page_title("Account", "Change your password. You will be signed out on every device.")
    user = ui.current_user()
    left, right = st.columns([1, 1.4])
    with left:
        ui.sidebar_profile(user)
    with right, st.form("change_password"):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password (12+ characters)", type="password")
        confirm = st.text_input("Confirm new password", type="password")
        if st.form_submit_button("Change password", type="primary"):
            if len(new) < 12:
                st.error("The new password must be at least 12 characters.", icon="🔑")
            elif new != confirm:
                st.error("The new passwords do not match.", icon="🔑")
            else:
                try:
                    api().post("/auth/change-password", {"current_password": current, "new_password": new})
                except ApiError as error:
                    st.error(error.message, icon="⚠️")
                else:
                    ui.sign_out("Password changed. Sign in with your new password.")
                    st.rerun()
