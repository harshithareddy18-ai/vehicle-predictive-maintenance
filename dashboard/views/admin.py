"""Admin pages."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from dashboard import theme, ui
from dashboard.theme import RISK_NAME_COLORS, T
from dashboard.ui import api, call
from dashboard.views.fleet import (RISK_NAMES, attention_cards, hbar, health_counts, risk_and_health,
                                   vehicle_table)

ROLE_CHOICES = {"FLEET_OPERATOR": "Fleet Manager", "VEHICLE_OWNER": "Vehicle Owner"}


def overview() -> None:
    ui.page_title("Command Center", "System-wide status across every fleet, vehicle and user.")
    data = call(api().get, "/admin/overview")
    if data is None:
        return
    vehicles = (call(api().get, "/admin/vehicles", quiet=True) or {}).get("vehicles", [])
    roles = data["users_by_role"]
    risk = data["vehicles_by_risk_level"]
    categories = pd.Series([v["vehicle_type"] for v in vehicles]).value_counts().to_dict() if vehicles else {}
    health = health_counts(v.get("health_category") for v in vehicles)
    scored = [float(v["latest_health_score"]) for v in vehicles if v.get("latest_health_score") is not None]
    legacy = sum(1 for v in vehicles if v.get("latest_risk_level_source") == "derived from risk_score")
    ui.stats([("Total vehicles", data["total_vehicles"], f"{data['vehicles_without_owner']} without owner"),
              ("Vehicle owners", roles.get("Vehicle Owner", {}).get("total", 0),
               f"{data['pending_owner_approvals']} pending approval"),
              ("Fleet managers", roles.get("Fleet Manager", {}).get("total", 0), f"{data['fleets']} fleet(s)"),
              ("Total predictions", data["predictions"]),
              ("Without fleet", data["vehicles_without_fleet"], "not assigned to a fleet")])
    if data["pending_owner_approvals"] and st.button(f"Review {data['pending_owner_approvals']} pending owner(s)",
                                                     type="primary"):
        ui.go("admin_users")
    risk_and_health(risk, health,
                    "latest prediction per vehicle" + (f" · {legacy} derived from legacy scores" if legacy else ""),
                    "average " + (f"{sum(scored) / len(scored):.1f} across {len(scored)} assessed vehicle(s)"
                                  if scored else "not available (no vehicle assessed yet)"))

    head, link = st.columns([4, 1], vertical_alignment="bottom")
    with head:
        ui.section("Needs attention", "High or Critical failure risk, or open maintenance")
    if link.button("View all vehicles", key="adm_all_vehicles", type="tertiary", width="stretch"):
        ui.go("admin_vehicles")
    attention_cards(vehicles, "adm_attention", show_owner=True, show_fleet=True)

    preds = (call(api().get, "/admin/predictions", limit=1000, quiet=True) or {}).get("predictions", [])
    maint = (call(api().get, "/admin/maintenance", limit=2000, quiet=True) or {}).get("records", [])
    left, right = st.columns([1.6, 1], gap="medium")
    with left:
        if preds:
            frame = pd.DataFrame(preds)
            frame["Day"] = pd.to_datetime(frame["predicted_at"], format="ISO8601").dt.date
            frame["Failure risk"] = frame["risk_level"].map(RISK_NAMES).fillna(RISK_NAMES["AWAITING"])
            trend = frame.groupby(["Day", "Failure risk"]).size().reset_index(name="Predictions")
            figure = px.line(trend, x="Day", y="Predictions", color="Failure risk", markers=True,
                             title="Predictions per day, by failure risk", color_discrete_map=RISK_NAME_COLORS,
                             category_orders={"Failure risk": [RISK_NAMES[k] for k in RISK_NAMES]})
            figure.update_traces(line_width=1.75, marker_size=6)
            figure.update_layout(xaxis_title=None)   # the legend sits below the axis
            theme.daily_axis(figure, trend["Day"])
            theme.chart(figure, height=300, key="adm_ptrend")
        else:
            ui.empty_state("No predictions yet")
    with right:
        figure = hbar({ui.category_label(k): v for k, v in categories.items()}, "Vehicles by category")
        if figure is not None:
            theme.chart(figure, height=300, key="adm_cat")
        else:
            ui.empty_state("No vehicles yet")
    if maint:
        frame = pd.DataFrame(maint)
        frame["Month"] = pd.to_datetime(frame["maintenance_date"], format="ISO8601").dt.to_period("M").dt.to_timestamp()
        trend = frame.groupby("Month").size().reset_index(name="Records")
        figure = px.line(trend, x="Month", y="Records", title="Maintenance records per month", markers=True)
        figure.update_traces(line_color=T["accent"], line_width=1.75, marker_size=5)
        figure.update_layout(xaxis_title=None)
        figure.update_yaxes(rangemode="tozero")
        theme.chart(figure, height=260, key="adm_mtrend")
    else:
        ui.empty_state("No maintenance records yet")

    left, right = st.columns(2, gap="medium")
    with left:
        ui.section("Recent predictions")
        ui.table([{**p, "risk": ui.risk_cell(p["risk_level"], p.get("risk_level_source") == "derived from risk_score"),
                   "risk_score": ui.fmt_risk_score(p["risk_score"]), "health_score": ui.health_cell(p["health_score"]),
                   "model_name": ui.model_display_name(p["model_name"]), "predicted_at": ui.fmt_time(p["predicted_at"])}
                  for p in preds[:10]],
                 {"predicted_at": "When", "vehicle_id": "Vehicle", "risk": "Failure risk", "risk_score": "Risk score",
                  "health_score": "Vehicle health", "model_name": "Model"}, empty="No predictions yet.")
    with right:
        ui.section("Recent notifications")
        notes = (call(api().get, "/admin/notifications", limit=10, quiet=True) or {}).get("notifications", [])
        ui.table([{**n, "severity": n["severity_label"], "created_at": ui.fmt_time(n["created_at"])} for n in notes],
                 {"created_at": "When", "severity": "Severity", "title": "Title", "recipient_email": "Recipient",
                  "status": "Status"}, empty="No notifications yet.")
    ui.section("User activity", "audit log")
    log = (call(api().get, "/admin/audit", limit=12, quiet=True) or {}).get("entries", [])
    ui.table([{**e, "created_at": ui.fmt_time(e.get("created_at"))} for e in log],
             {"created_at": "When", "action": "Action", "actor_email": "By", "target_email": "Target"},
             empty="No activity recorded yet.")


# ------------------------------------------------------------------ users

def users() -> None:
    ui.page_title("User Management", "Create accounts, assign roles, activate or deactivate users.")
    data = call(api().get, "/admin/users")
    if data is None:
        return
    rows = data["users"]
    ui.cards([("Accounts", len(rows), None),
              ("Active", sum(1 for u in rows if u["is_active"]), None),
              ("Pending owners", sum(1 for u in rows if u.get("account_status") == "PENDING_APPROVAL"), None),
              ("Inactive", sum(1 for u in rows if not u["is_active"]), None)])
    ui.section("All users")
    ui.table(rows, {"user_id": "ID", "email": "Email", "full_name": "Name", "role_label": "Role",
                    "is_active": "Active", "account_status": "Owner status", "owned_vehicles": "Vehicles",
                    "managed_fleets": "Fleets", "last_login_at": "Last sign-in"}, search_key="users_q")
    create, edit = st.tabs(["Create user", "Edit user"])
    with create, st.form("create_user", clear_on_submit=True):
        c1, c2 = st.columns(2)
        email = c1.text_input("Email")
        name = c2.text_input("Full name")
        c3, c4 = st.columns(2)
        role = c3.selectbox("Role", list(ROLE_CHOICES), format_func=ROLE_CHOICES.get)
        password = c4.text_input("Initial password (12+ characters)", type="password")
        phone = st.text_input("Phone (optional)")
        if st.form_submit_button("Create account", type="primary"):
            if not email.strip() or not name.strip():
                st.error("Enter the email and full name.")
            elif len(password) < 12:
                st.error("The initial password must be at least 12 characters.")
            elif call(api().post, "/admin/users", {"email": email, "full_name": name, "role": role,
                                                    "initial_password": password, "phone_number": phone or None}):
                ui.toast(f"Created {email}. Share the initial password privately.")
                st.rerun()
    with edit:
        editable = [u for u in rows if u["role"] != "ADMIN"]
        if not editable:
            ui.empty_state("No Fleet Manager or Vehicle Owner accounts yet")
            return
        labels = {u["user_id"]: f"#{u['user_id']} · {u['email']} · {u['role_label']}" for u in editable}
        user_id = st.selectbox("User", list(labels), format_func=labels.get)
        user = next(u for u in editable if u["user_id"] == user_id)
        with st.form(f"edit_user_{user_id}"):
            c1, c2, c3 = st.columns(3)
            name = c1.text_input("Full name", value=user.get("full_name") or "")
            role = c2.selectbox("Role", list(ROLE_CHOICES), index=list(ROLE_CHOICES).index(user["role"]),
                                format_func=ROLE_CHOICES.get)
            active = c3.toggle("Account active", value=user["is_active"])
            if st.form_submit_button("Save changes", type="primary"):
                body = {}
                if name.strip() and name.strip() != (user.get("full_name") or ""):
                    body["full_name"] = name
                if role != user["role"]:
                    body["role"] = role
                if active != user["is_active"]:
                    body["is_active"] = active
                if not body:
                    st.info("Nothing changed.")
                elif call(api().patch, f"/admin/users/{user_id}", body):
                    ui.toast("User saved")
                    st.rerun()
        if user["role"] == "VEHICLE_OWNER":
            st.markdown(f"**Owner account status:** {user.get('account_status') or '—'}")
            cols = st.columns(3)
            for column, status, label in zip(cols, ("ACTIVE", "SUSPENDED", "REJECTED"),
                                             ("Approve / activate", "Suspend", "Reject")):
                if column.button(label, key=(f"owner_status_{status}_{user_id}" if status == "ACTIVE"
                                             else f"danger_owner_status_{status}_{user_id}"),
                                 disabled=user.get("account_status") == status):
                    if call(api().post, f"/admin/users/{user_id}/owner-status", {"account_status": status}):
                        ui.toast(f"Owner status set to {status.title()}")
                        st.rerun()
        with st.form(f"reset_{user_id}", clear_on_submit=True):
            new = st.text_input("New password (12+ characters)", type="password")
            if st.form_submit_button("Reset password"):
                if len(new) < 12:
                    st.error("The password must be at least 12 characters.")
                else:
                    try:
                        api().post(f"/admin/users/{user_id}/reset-password", {"new_password": new})
                        st.success("Password reset. The user was signed out everywhere.")
                    except Exception as error:  # ApiError
                        st.error(str(error))
    with st.expander("Audit log"):
        log = call(api().get, "/admin/audit", limit=200)
        if log:
            ui.table(log["entries"], {"created_at": "When", "action": "Action", "actor_email": "By",
                                      "target_email": "Target", "entity_type": "Entity", "entity_id": "ID"},
                     search_key="audit_q")


# ------------------------------------------------------------------ fleets

def fleets() -> None:
    ui.page_title("Fleet Management", "Create fleets and assign Fleet Managers to them.")
    data = call(api().get, "/admin/fleets")
    if data is None:
        return
    rows = [{**f, "managers": ", ".join(m["email"] for m in f["managers"]) or "—"} for f in data["fleets"]]
    ui.table(rows, {"fleet_id": "ID", "name": "Fleet", "description": "Description", "is_active": "Active",
                    "vehicle_count": "Vehicles", "managers": "Managers"}, empty="No fleets yet.")
    with st.expander("Create fleet"), st.form("create_fleet", clear_on_submit=True):
        name = st.text_input("Name")
        description = st.text_area("Description (optional)")
        if st.form_submit_button("Create fleet", type="primary"):
            if len(name.strip()) < 2:
                st.error("Enter a fleet name.")
            elif call(api().post, "/admin/fleets", {"name": name, "description": description or None}):
                ui.toast(f"Fleet “{name}” created")
                st.rerun()
    if not data["fleets"]:
        return
    labels = {f["fleet_id"]: f"{f['name']} (#{f['fleet_id']})" for f in data["fleets"]}
    fleet_id = st.selectbox("Manage fleet", list(labels), format_func=labels.get)
    fleet = next(f for f in data["fleets"] if f["fleet_id"] == fleet_id)
    with st.form(f"edit_fleet_{fleet_id}"):
        c1, c2 = st.columns([3, 1])
        name = c1.text_input("Name", value=fleet["name"])
        active = c2.toggle("Active", value=fleet["is_active"])
        description = st.text_area("Description", value=fleet.get("description") or "")
        if st.form_submit_button("Save fleet"):
            if call(api().patch, f"/admin/fleets/{fleet_id}",
                    {"name": name, "description": description, "is_active": active}):
                st.rerun()
    managers = (call(api().get, "/admin/users", role="FLEET_OPERATOR") or {}).get("users", [])
    assigned = {m["user_id"] for m in fleet["managers"]}
    c1, c2 = st.columns(2)
    candidates = {u["user_id"]: u["email"] for u in managers if u["is_active"] and u["user_id"] not in assigned}
    with c1:
        if candidates:
            pick = st.selectbox("Assign Fleet Manager", list(candidates), format_func=candidates.get)
            if st.button("Assign"):
                if call(api().put, f"/admin/fleets/{fleet_id}/managers/{pick}"):
                    st.rerun()
        else:
            st.caption("No other active Fleet Managers to assign.")
    with c2:
        if fleet["managers"]:
            current = {m["user_id"]: m["email"] for m in fleet["managers"]}
            pick = st.selectbox("Remove Fleet Manager", list(current), format_func=current.get)
            if st.button("Remove", key="danger_remove_manager"):
                if call(api().delete, f"/admin/fleets/{fleet_id}/managers/{pick}"):
                    st.rerun()


# ------------------------------------------------------------------ vehicles

def vehicles() -> None:
    ui.page_title("Vehicle Management", "Every vehicle with its owner and fleet.")
    with st.expander("Assign a fleet or owner"):
        _assign_vehicle()
    vehicle_table(endpoint="/admin/vehicles")


def _assign_vehicle() -> None:
    everything = call(api().get, "/admin/vehicles")
    fleets_data = call(api().get, "/admin/fleets", quiet=True) or {"fleets": []}
    owners = (call(api().get, "/admin/users", role="VEHICLE_OWNER", quiet=True) or {}).get("users", [])
    if not everything or not everything["vehicles"]:
        return
    ids = [v["vehicle_id"] for v in everything["vehicles"]]
    vehicle_id = st.selectbox("Vehicle", ids, key="admin_assign_vehicle")
    vehicle = next(v for v in everything["vehicles"] if v["vehicle_id"] == vehicle_id)
    st.caption(f"Owner: {vehicle.get('owner_email') or 'Unassigned'} · Fleet: {vehicle.get('fleet_name') or 'Unassigned'}")
    c1, c2 = st.columns(2)
    with c1:
        fleet_opts = {None: "— No fleet —", **{f["fleet_id"]: f["name"] for f in fleets_data["fleets"]}}
        current = vehicle.get("fleet_id")
        fleet_id = st.selectbox("Fleet", list(fleet_opts), format_func=fleet_opts.get,
                                index=list(fleet_opts).index(current) if current in fleet_opts else 0)
        if st.button("Save fleet", disabled=fleet_id == current):
            if call(api().put, f"/admin/vehicles/{vehicle_id}/fleet", {"fleet_id": fleet_id}):
                ui.toast(f"Fleet updated for {vehicle_id}")
                st.rerun()
    with c2:
        owner_opts = {None: "— No owner —", **{u["user_id"]: u["email"] for u in owners
                                               if u["is_active"] and u.get("account_status") == "ACTIVE"}}
        current = vehicle.get("owner_user_id")
        owner_id = st.selectbox("Owner", list(owner_opts), format_func=owner_opts.get,
                                index=list(owner_opts).index(current) if current in owner_opts else 0)
        if st.button("Save owner", disabled=owner_id == current):
            if call(api().put, f"/admin/vehicles/{vehicle_id}/owner", {"user_id": owner_id}):
                ui.toast(f"Owner updated for {vehicle_id}")
                st.rerun()


# ------------------------------------------------------------------ monitoring

def predictions() -> None:
    ui.page_title("Prediction Monitoring", "Recent predictions across every vehicle.")
    level = st.selectbox("Failure risk", ["", "HEALTHY", "MODERATE", "HIGH", "CRITICAL"],
                         format_func=lambda k: f"{RISK_NAMES[k]} failure risk" if k else "All")
    data = call(api().get, "/admin/predictions", risk_level=level, limit=500)
    if data is None:
        return
    t = data["thresholds"]
    st.caption(f"Bands: Moderate ≥ {t['moderate']}, High ≥ {t['high']}, Critical ≥ {t['critical']}. "
               "Older predictions without a stored level are classified from their score.")
    items = data["predictions"]
    if items:
        frame = pd.DataFrame(items)
        frame["predicted_at"] = pd.to_datetime(frame["predicted_at"], format="ISO8601")
        frame["Failure risk"] = frame["risk_level"].map(RISK_NAMES)
        figure = px.histogram(frame, x="risk_score", nbins=20, color="Failure risk",
                              title="Failure-risk score distribution",
                              color_discrete_map=RISK_NAME_COLORS, labels={"risk_score": "Failure-risk score"})
        theme.chart(figure, height=300, key="adm_pred_hist")
    ui.table([{**i, "risk": ui.risk_cell(i["risk_level"], i.get("risk_level_source") == "derived from risk_score"),
               "risk_score": ui.fmt_risk_score(i["risk_score"]), "health_score": ui.health_cell(i["health_score"]),
               "model_name": ui.model_display_name(i["model_name"])} for i in items],
             {"prediction_id": "ID", "predicted_at": "When", "vehicle_id": "Vehicle", "model_name": "Model",
              "risk": "Failure risk", "risk_score": "Risk score", "health_score": "Vehicle health",
              "requested_by_email": "Requested by", "owner_email": "Owner", "upload_id": "Upload"},
             empty="No predictions.", search_key="adm_pred_q")


def notifications() -> None:
    ui.page_title("Notifications", "Alerts sent to every user. Your own alerts are under the bell in the header.")
    data = call(api().get, "/admin/notifications", limit=300)
    if data is None:
        return
    c = data["delivery_channels"]
    st.caption(f"Delivery: in-app active · email: {c['email']} · SMS: {c['sms']}")
    ui.table([{**n, "severity": n["severity_label"], "created_at": ui.fmt_time(n["created_at"])}
              for n in data["notifications"]],
             {"created_at": "When", "severity": "Severity", "notification_type": "Type", "title": "Title",
              "recipient_email": "Recipient", "vehicle_id": "Vehicle", "status": "Status"},
             empty="No notifications.", search_key="adm_notes_q")
    if st.button("Open my notifications"):
        ui.go("notifications")


def maintenance() -> None:
    ui.page_title("Maintenance Records", "Every maintenance record (dataset imports and user entries).")
    data = call(api().get, "/admin/maintenance", limit=1000)
    if data:
        records = data["records"]
        ui.cards([("Records", len(records), None),
                  ("Scheduled / in progress", sum(1 for r in records if (r["status"] or "").lower()
                                                  in ("scheduled", "in_progress")), None),
                  ("With recorded cost", sum(1 for r in records if r.get("cost") is not None), "user-entered only")])
        ui.table(data["records"], {"maintenance_date": "Date", "vehicle_id": "Vehicle", "component_id": "Component",
                                   "maintenance_type": "Type", "status": "Status", "cost": "Cost",
                                   "currency": "Currency", "next_due_date": "Next due",
                                   "created_by_email": "Recorded by"}, search_key="adm_maint_q")


def uploads() -> None:
    ui.page_title("Dataset & Upload Monitoring", "Telemetry CSV uploads and stored telemetry.")
    data = call(api().get, "/admin/uploads", limit=500)
    health = call(api().get, "/admin/system-health", quiet=True) or {}
    mongo = health.get("mongodb", {})
    uploads_rows = (data or {}).get("uploads", [])
    ui.cards([("Stored telemetry readings", mongo.get("telemetry_records"), "MongoDB telemetry_records"),
              ("Prediction events", mongo.get("prediction_events"), "MongoDB prediction_events"),
              ("Uploads processed", sum(1 for u in uploads_rows if u["status"] == "PROCESSED"), None),
              ("Uploads rejected", sum(1 for u in uploads_rows if u["status"] == "REJECTED"), None),
              ("Upload limit", f"{(data or {}).get('max_upload_bytes', 0) // (1024 * 1024)} MiB", None)])
    if uploads_rows:
        frame = pd.DataFrame(uploads_rows)
        frame["Day"] = pd.to_datetime(frame["created_at"], format="ISO8601").dt.date
        trend = frame.groupby(["Day", "status"]).size().reset_index(name="Uploads")
        figure = px.line(trend, x="Day", y="Uploads", color="status", title="Uploads per day by status",
                         markers=True, labels={"status": "Status"},
                         color_discrete_map={"PROCESSED": T["success"], "VALIDATED": T["accent"],
                                             "REJECTED": T["critical"], "FAILED": T["warning"]})
        figure.update_traces(line_width=1.75, marker_size=6)
        figure.update_layout(xaxis_title=None)
        theme.daily_axis(figure, trend["Day"])
        theme.chart(figure, height=300, key="adm_uploads")
    if data:
        ui.table(data["uploads"], {"created_at": "Uploaded", "vehicle_id": "Vehicle", "original_filename": "File",
                                   "status": "Status", "total_rows": "Rows", "valid_rows": "Valid",
                                   "error_count": "Errors", "model_type": "Model", "risk_level": "Risk",
                                   "uploaded_by_email": "By"}, empty="No uploads yet.", search_key="adm_up_q")
    st.caption("Training datasets are read-only CSV files under datasets/; uploads never modify them.")


def models() -> None:
    ui.page_title("ML Model Status", "The six trained models, checked read-only.")
    data = call(api().get, "/admin/models")
    if data is None:
        return
    models_ = data["models"]
    ui.cards([("Models loadable", f"{sum(m['ok'] for m in models_)} / {len(models_)}", None),
              ("Registered", sum(1 for m in models_ if m["registered"]), "in ml_model"),
              ("Predictions made", sum(m.get("predictions_made") or 0 for m in models_), None)])
    if data["all_loadable"]:
        st.success("All six models load and match their expected features.")
    else:
        st.error("One or more models could not be loaded — predictions for that category will fail.")
    ui.table([{**m, "ok": "Loaded" if m["ok"] else f"{m['error']}"} for m in data["models"]],
             {"model": "Model", "ok": "Status", "type": "Estimator", "size_bytes": "File size (bytes)",
              "registered": "Registered", "version": "Version", "dataset": "Dataset",
              "predictions_made": "Predictions"})
    st.caption(f"{data['training']} {data['data_note']}")


def system_health() -> None:
    ui.page_title("System Health", "Databases, models, storage and configuration.")
    data = call(api().get, "/admin/system-health")
    if data is None:
        return
    pg, mongo = data["postgresql"], data["mongodb"]
    ui.cards([("PostgreSQL", "Available" if pg["ok"] else "Unavailable", pg["status"]),
              ("MongoDB", "Available" if mongo["ok"] else "Unavailable", mongo["status"]),
              ("Models", f"{data['models']['loadable']} / {data['models']['expected']}", "loadable"),
              ("Upload storage", "writable" if data["upload_storage"]["writable"] else "not writable",
               data["upload_storage"]["location"])])
    ui.section("Database migrations")
    ui.table(data.get("migrations") or [], {"version": "Migration", "state": "State"},
             empty="Migration status unavailable.")
    c = data["notification_channels"]
    st.markdown(f"**Notification delivery:** in-app active · email: {c['email']} · SMS: {c['sms']}")
    t = data["risk_thresholds"]
    st.markdown(f"**Risk thresholds:** Moderate ≥ {t['moderate']} · High ≥ {t['high']} · Critical ≥ {t['critical']} · "
                f"health model weight {data['health_model_weight']}")
