"""Shared dashboard components: session, layout, stat strip, badges, vehicle cards, tables, bell."""

from __future__ import annotations

import html
import math
import re
import zlib
from datetime import datetime

import pandas as pd
import streamlit as st

from dashboard import icons, theme
from dashboard.api_client import ApiClient, ApiError
from dashboard.theme import T

APP_NAME = "Vehicle Predictive Maintenance"
TAGLINE = "Predict. Monitor. Maintain."

# Risk is always shown as text plus a coloured dot, never by colour alone. (icon slot kept empty.)
RISK_STYLE = {
    "HEALTHY": ("", "Low", "risk-healthy"),   # backend HEALTHY = low failure risk, not vehicle health
    "MODERATE": ("", "Moderate", "risk-moderate"),
    "HIGH": ("", "High", "risk-high"),
    "CRITICAL": ("", "Critical", "risk-critical"),
    None: ("", "Awaiting Telemetry Data", "risk-awaiting"),
}
SEVERITY_STYLE = {"INFO": "Moderate", "WARNING": "High", "CRITICAL": "Critical"}
SEVERITY_TONE = {"INFO": T["warning"], "WARNING": T["high"], "CRITICAL": T["critical"]}
CATEGORY_OPTIONS = {"truck": "Truck", "ev": "Electric Vehicle", "aircraft": "Aircraft"}
# Category -> Lucide icon name (dashboard/icons.py).
CATEGORY_ICONS = {"Aircraft": "plane", "Truck": "truck", "Electric Vehicle": "zap"}

# Backend risk labels (backend/services/risk.py RISK_LABELS) mapped back to their level codes.
RISK_LEVEL_BY_LABEL = {"Healthy / Low Risk": "HEALTHY", "Moderate Risk": "MODERATE", "High Risk": "HIGH",
                       "Critical Risk": "CRITICAL"}
# Failure risk (model output) is worded separately from vehicle health (0–100 score).
RISK_SHORT = {"HEALTHY": "Low", "MODERATE": "Moderate", "HIGH": "High", "CRITICAL": "Critical"}
RISK_SEVERITY = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "HEALTHY": 3, None: 4}
MODEL_FAMILY = {"aircraft": "Aircraft", "truck": "Truck", "ev": "EV"}
MODEL_ALGORITHM = {"random_forest": "Random Forest", "xgboost": "XGBoost"}
_GENERIC_MAKE = re.compile(r"^(aircraft|ev|truck|electric vehicle)\s+manufacturer$", re.IGNORECASE)
_ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}")
_GENERIC_MODEL = re.compile(r"^(aircraft|ev|truck|electric vehicle)\s+model\s+(\S+)$", re.IGNORECASE)

# Licensed, representative category photographs (dashboard/static/vehicles/ATTRIBUTION.md).
PHOTOS_PER_CATEGORY = 4
STATIC_VEHICLES = "app/static/vehicles"

PAGES: dict = {}  # key -> st.Page, rebuilt on every run by app.py
CSS = theme.CSS   # kept for backwards compatibility


# ------------------------------------------------------------------ session

def api() -> ApiClient:
    return ApiClient(st.session_state.get("vpm_token"))


def current_user() -> dict | None:
    return st.session_state.get("vpm_user")


def sign_out(message: str | None = None) -> None:
    token = st.session_state.get("vpm_token")
    if token:
        try:
            ApiClient(token).post("/auth/logout")
        except ApiError:
            pass
    for key in list(st.session_state.keys()):
        del st.session_state[key]
    if message:
        st.session_state["vpm_flash"] = message


def call(fn, *args, quiet: bool = False, **kwargs):
    """Run an API call; show a clear error instead of crashing. Returns None on error."""
    try:
        return fn(*args, **kwargs)
    except ApiError as error:
        if error.status == 401:
            sign_out("Your session expired. Please sign in again.")
            st.rerun()
        if not quiet:
            st.error(error.message)
        return None


def toast(message: str, icon: str | None = None) -> None:
    """Show a toast now and survive the st.rerun() that usually follows (no decorative icons)."""
    st.session_state.setdefault("vpm_toasts", []).append((message, icon))


def show_toasts() -> None:
    for message, _icon in st.session_state.pop("vpm_toasts", []):
        st.toast(message)


# ------------------------------------------------------------------ formatting

def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def lucide(name: str | None, size: int = 16) -> str:
    """Lucide icon markup for a known name; anything else (e.g. a legacy emoji argument) renders nothing."""
    return icons.svg(name, size) if name in icons.PATHS else ""


def risk_badge(level: str | None, label: str | None = None) -> str:
    _, text, cls = RISK_STYLE.get(level, RISK_STYLE[None])
    return f'<span class="badge {cls}">{esc(label or text)}</span>'


def show_risk(level: str | None, label: str | None = None) -> None:
    st.markdown(risk_badge(level, label), unsafe_allow_html=True)


def failure_risk_text(level: str | None, derived: bool = False) -> str:
    """'Low failure risk' etc. — never implies anything about overall vehicle health."""
    if level not in RISK_SHORT:
        return "No failure-risk assessment"
    return f"{RISK_SHORT[level]} failure risk" + (" · derived" if derived else "")


def failure_risk_badge(level: str | None, derived: bool = False) -> str:
    return risk_badge(level, failure_risk_text(level, derived))


def risk_cell(level: str | None, derived: bool = False) -> str:
    """Table text for a failure-risk band: 'Low failure risk' (never 'Healthy')."""
    if level not in RISK_SHORT:
        return "No prediction yet"
    return failure_risk_text(level, derived)


def health_cell(score) -> str:
    return "Not assessed" if score is None else f"{float(score):.1f}"


def model_display_name(name) -> str:
    """aircraft_random_forest -> 'Aircraft Random Forest'; the raw identifier is shown separately."""
    if not name:
        return "Unknown model"
    raw = str(name).strip()
    key = raw.lower()
    for prefix, family in MODEL_FAMILY.items():
        if key.startswith(prefix + "_"):
            algorithm = key[len(prefix) + 1:]
            return f"{family} {MODEL_ALGORITHM.get(algorithm, algorithm.replace('_', ' ').title())}"
    return raw.replace("_", " ").title()


def fmt_risk_score(value) -> str:
    """Two decimals, but small non-zero scores keep their precision (0.0049 is not shown as 0.00)."""
    if value is None:
        return "—"
    value = float(value)
    return f"{value:.4f}" if 0 < abs(value) < 0.01 else f"{value:.2f}"


def vehicle_spec(vehicle: dict) -> dict:
    """Presentation of make/model/year using only stored values.

    Synthetic master data uses placeholders such as 'Aircraft Manufacturer' / 'Aircraft Model 1';
    the generic make is treated as not specified and the model is shortened to 'Model 1'.
    """
    make = (vehicle.get("make") or "").strip()
    model = (vehicle.get("model_name") or "").strip()
    generic_make = bool(_GENERIC_MAKE.match(make))
    generic_model = _GENERIC_MODEL.match(model)
    return {"make": None if (not make or generic_make) else make,
            "model": (f"Model {generic_model.group(2)}" if generic_model else model) or None,
            "year": vehicle.get("manufacturing_year"),
            "generic": generic_make or bool(generic_model)}


def vehicle_name(vehicle: dict) -> str:
    spec = vehicle_spec(vehicle)
    return " ".join(x for x in (spec["make"], spec["model"]) if x) or "Make and model not recorded"


def vehicle_line(vehicle: dict, with_year: bool = True) -> str:
    """e.g. 'Tata Prima 5530 · 2022' or 'Model 1 · 2018 · generic catalogue entry'."""
    spec = vehicle_spec(vehicle)
    parts = [vehicle_name(vehicle)]
    if with_year and spec["year"]:
        parts.append(str(spec["year"]))
    if spec["generic"]:
        parts.append("generic catalogue entry")
    return " · ".join(parts)


def fmt_time(value) -> str:
    if not value:
        return "—"
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return str(value)


def fmt_date(value, empty: str = "—") -> str:
    if not value:
        return empty
    try:
        return pd.Timestamp(value).strftime("%d %b %Y")
    except (ValueError, TypeError):
        return str(value)


def fmt_score(value, digits: int = 2) -> str:
    return "—" if value is None else f"{float(value):.{digits}f}"


def operating_status_text(value) -> str:
    return str(value or "Active").replace("_", " ").capitalize()


# ------------------------------------------------------------------ stat strip and distributions

def card_html(label: str, value, note: str | None = None, icon: str | None = None,
              tone: str | None = None) -> str:
    """One cell of a stat strip. icon/tone are accepted for older call sites and intentionally not drawn."""
    value = "—" if value is None else value
    note_html = f'<div class="note">{esc(note)}</div>' if note else ""
    size = " small" if isinstance(value, str) and len(value) > 12 else ""
    return (f'<div class="vpm-stat"><div class="lbl">{esc(label)}</div>'
            f'<div class="v{size}">{esc(value)}</div>{note_html}</div>')


def stats(items: list[tuple]) -> None:
    """A single bordered strip of key figures. items: (label, value[, note[, ...]])."""
    st.markdown('<div class="vpm-stats">' + "".join(card_html(*item[:3]) for item in items) + "</div>",
                unsafe_allow_html=True)


def card(label: str, value, note: str | None = None, icon: str | None = None, tone: str | None = None) -> None:
    stats([(label, value, note)])


def cards(items: list[tuple], per_row: int | None = None) -> None:
    stats(items)


card_grid = cards


def distribution_html(title: str, items: list[tuple], hint: str | None = None) -> str:
    """Segmented bar + legend with counts. items: (label, count, colour[, note])."""
    total = sum(int(item[1] or 0) for item in items)
    segments = "".join(f'<i style="width:{100 * int(n) / total:.3f}%;background:{color}" title="{esc(label)}: {n}"></i>'
                       for label, n, color, *_ in items if n) if total else ""
    legend = "".join(f'<div class="vpm-stat"><div class="lbl"><span class="sw" style="background:{color}"></span>'
                     f'{esc(label)}</div><div class="v">{esc(n)}</div></div>' for label, n, color, *_ in items)
    summary = ", ".join(f"{label} {n}" for label, n, *_ in items)
    return (f'<div class="vpm-dist"><div class="hd"><b>{esc(title)}</b>'
            f'{f"<span>{esc(hint)}</span>" if hint else ""}</div>'
            f'<div class="vpm-seg" role="img" aria-label="{esc(title)}: {esc(summary)}">{segments}</div>'
            f'<div class="vpm-legend">{legend}</div></div>')


def distribution(title: str, items: list[tuple], hint: str | None = None) -> None:
    st.markdown(distribution_html(title, items, hint), unsafe_allow_html=True)


def health_bar(score, label: str = "Health") -> str:
    if score is None:
        return f'<div class="vpm-muted">{esc(label)}: not assessed</div>'
    score = float(score)
    tone = T["success"] if score >= 80 else T["warning"] if score >= 60 else T["high"] if score >= 40 else T["critical"]
    return (f'<div class="vpm-muted">{esc(label)} <b style="color:{T["text"]};font-weight:600">{score:.1f}</b> / 100</div>'
            f'<div class="vpm-bar" style="--tone:{tone}" role="img" aria-label="{esc(label)} {score:.0f} of 100">'
            f'<i style="width:{max(2, min(score, 100)):.0f}%"></i></div>')


# ------------------------------------------------------------------ page structure

def page_title(title: str, subtitle: str | None = None, eyebrow: str | None = None) -> None:
    eyebrow = eyebrow or (current_user() or {}).get("role_label", "")
    st.markdown(f'<div class="vpm-pagehead"><div class="eyebrow">{esc(eyebrow)}</div>'
                f'<h1>{esc(title)}</h1>{f"<p>{esc(subtitle)}</p>" if subtitle else ""}</div>',
                unsafe_allow_html=True)


def section(title: str, hint: str | None = None, icon: str = "") -> None:
    st.markdown(f'<div class="vpm-section">{esc(title)}'
                f'{f"<span class=hint>{esc(hint)}</span>" if hint else ""}</div>', unsafe_allow_html=True)


def empty_state(title: str, text: str = "", icon: str | None = None) -> None:
    mark = lucide(icon, 20)
    st.markdown(f'<div class="vpm-empty">{f"<div class=i>{mark}</div>" if mark else ""}<h4>{esc(title)}</h4>'
                f'{f"<p>{esc(text)}</p>" if text else ""}</div>', unsafe_allow_html=True)


def table(rows: list[dict], columns: dict[str, str], empty: str = "Nothing to show yet.",
          search_key: str | None = None) -> None:
    """Compact dataframe; with search_key, adds a search box that filters all visible columns."""
    if not rows:
        empty_state(empty)
        return
    frame = pd.DataFrame(rows)
    present = [c for c in columns if c in frame.columns]
    frame = frame[present].rename(columns=columns)
    for column in frame.columns:   # raw ISO timestamps from the API read as "2026-12-10 17:57"
        values = frame[column].dropna()
        if len(values) and values.map(lambda x: isinstance(x, str) and bool(_ISO_TS.match(x))).all():
            frame[column] = frame[column].map(lambda x: fmt_time(x) if isinstance(x, str) else x)
    frame = frame.astype(object).where(frame.notna(), "—")   # missing values read as a dash, not "None"
    if search_key:
        query = st.text_input("Search", key=search_key, placeholder="Filter rows",
                              label_visibility="collapsed")
        if query:
            mask = frame.astype(str).apply(lambda col: col.str.contains(query, case=False, regex=False)).any(axis=1)
            frame = frame[mask]
            st.caption(f"{len(frame)} of {len(rows)} rows match “{query}”.")
    st.dataframe(frame, hide_index=True, width="stretch")


# ------------------------------------------------------------------ navigation

def go(page_key: str, **state) -> None:
    st.session_state.update(state)
    page = PAGES.get(page_key)
    if page is not None:
        st.switch_page(page)


def vehicle_picker(vehicles: list[dict], key: str = "selected_vehicle", label: str = "Vehicle") -> dict | None:
    if not vehicles:
        return None
    ids = [v["vehicle_id"] for v in vehicles]
    current = st.session_state.get(key)
    index = ids.index(current) if current in ids else 0
    names = {v["vehicle_id"]: f"{v['vehicle_id']} · {v.get('registration_no') or ''} · {vehicle_name(v)}"
             for v in vehicles}
    choice = st.selectbox(label, ids, index=index, format_func=lambda i: names[i], key=f"{key}_box")
    st.session_state[key] = choice
    return next(v for v in vehicles if v["vehicle_id"] == choice)


# ------------------------------------------------------------------ vehicles: photos, cards, browser

def category_key(category) -> str | None:
    text = str(category or "").lower()
    if "air" in text:
        return "aircraft"
    if "electric" in text or text == "ev":
        return "ev"
    if "truck" in text:
        return "truck"
    return None


def category_label(category) -> str:
    return CATEGORY_OPTIONS.get(category_key(category) or "", str(category or "Vehicle"))


def vehicle_photo_url(vehicle: dict) -> str | None:
    """A representative photo for the vehicle's category, chosen deterministically from its ID."""
    key = category_key(vehicle.get("vehicle_type") or vehicle.get("category"))
    if key is None:
        return None
    number = zlib.crc32(str(vehicle.get("vehicle_id", "")).encode()) % PHOTOS_PER_CATEGORY + 1
    return f"{STATIC_VEHICLES}/{key}-{number}.jpg"


def vehicle_photo_html(vehicle: dict, with_category: bool = True) -> str:
    url = vehicle_photo_url(vehicle)
    category = vehicle.get("vehicle_type") or vehicle.get("category")
    label = category_label(category)
    tag = (f'<span class="cat">{lucide(CATEGORY_ICONS.get(label), 13)}{esc(label)}</span>'
           if with_category else "")
    img = (f'<img src="{esc(url)}" alt="Representative {esc(label.lower())} photo" loading="lazy">'
           if url else "")
    return f'<div class="vpm-vphoto">{img}{tag}</div>'


def _derived(v: dict) -> bool:
    return v.get("latest_risk_level_source") == "derived from risk_score"


def vehicle_card(v: dict, key: str, show_owner: bool = False, show_fleet: bool = False) -> None:
    vid = v["vehicle_id"]
    with st.container(key=f"vcard_{key}_{vid}"):
        st.markdown(vehicle_photo_html(v), unsafe_allow_html=True)
        level = v.get("latest_risk_level")
        # The row is labelled "Failure risk", so the badge carries only the band (keeps narrow cards tidy).
        risk = (risk_badge(level, RISK_SHORT[level] + (" · derived" if _derived(v) else ""))
                if level in RISK_SHORT else risk_badge(None, "No prediction"))
        health = v.get("latest_health_score")
        rows = [("Status", esc(operating_status_text(v.get("operating_status")))),
                ("Failure risk", risk),
                ("Health", "Not assessed" if health is None else f"{float(health):.1f} / 100"),
                ("Last maintenance", esc(fmt_date(v.get("last_maintenance_date"), "Not recorded")))]
        if v.get("next_maintenance_date"):
            rows.append(("Next due", esc(fmt_date(v["next_maintenance_date"]))))
        if show_fleet:
            rows.append(("Fleet", esc(v.get("fleet_name") or "Unassigned")))
        if show_owner:
            rows.append(("Owner", esc(v.get("owner_name") or v.get("owner_email") or "No owner")))
        st.markdown(f'<div class="vpm-vc"><div class="id">{esc(vid)}<span>{esc(v.get("registration_no") or "")}</span></div>'
                    f'<div class="nm">{esc(vehicle_line(v))}</div><dl>'
                    + "".join(f"<dt>{label}</dt><dd>{value}</dd>" for label, value in rows)
                    + "</dl></div>", unsafe_allow_html=True)
        if st.button("View details", key=f"vbtn_{key}_{vid}", width="stretch"):
            go("vehicle_detail", selected_vehicle=vid)


def vehicle_rows(vehicles: list[dict], show_owner: bool = False, show_fleet: bool = True) -> pd.DataFrame:
    from dashboard.views.fleet import HEALTH_NAMES  # avoid a circular import at module load
    return pd.DataFrame([{
        "Vehicle": v["vehicle_id"], "Registration": v.get("registration_no"),
        "Category": category_label(v.get("vehicle_type")),
        **({"Fleet": v.get("fleet_name") or "—"} if show_fleet else {}),
        **({"Owner": v.get("owner_name") or v.get("owner_email") or "—"} if show_owner else {}),
        "Status": operating_status_text(v.get("operating_status")),
        "Failure risk": risk_cell(v.get("latest_risk_level"), _derived(v)),
        "Risk score": fmt_risk_score(v.get("latest_risk_score")),
        "Health": v.get("latest_health_score"),
        "Health status": HEALTH_NAMES.get(v.get("health_category") or "UNKNOWN"),
        "Last maintenance": fmt_date(v.get("last_maintenance_date")),
        "Next due": fmt_date(v.get("next_maintenance_date")),
        "Last assessed": fmt_time(v.get("latest_prediction_at")),
    } for v in vehicles])


def vehicle_results(vehicles: list[dict], key: str, view: str = "Cards", show_owner: bool = False,
                    show_fleet: bool = False, page_size: int = 12, columns: int = 3) -> None:
    """Vehicles as photo cards (paged) or as a compact table whose rows open the vehicle."""
    if view == "Table":
        frame = vehicle_rows(vehicles, show_owner=show_owner, show_fleet=show_fleet)
        event = st.dataframe(frame, hide_index=True, width="stretch", key=f"{key}_table",
                             on_select="rerun", selection_mode="single-row", column_config={
                                 "Health": st.column_config.ProgressColumn("Health", min_value=0, max_value=100,
                                                                           format="%.1f")})
        st.caption("Select a row to open the vehicle.")
        rows = getattr(getattr(event, "selection", None), "rows", None) or []
        if rows:
            go("vehicle_detail", selected_vehicle=frame.iloc[rows[0]]["Vehicle"])
        return
    pages = max(1, math.ceil(len(vehicles) / page_size))
    page = 1
    if pages > 1:
        left, right = st.columns([4, 1], vertical_alignment="center")
        page = right.selectbox("Page", list(range(1, pages + 1)), key=f"{key}_page",
                               format_func=lambda p: f"Page {p} of {pages}", label_visibility="collapsed")
        left.caption(f"Showing {(page - 1) * page_size + 1}–{min(page * page_size, len(vehicles))} "
                     f"of {len(vehicles)}")
    shown = vehicles[(page - 1) * page_size: page * page_size]
    with st.container(key=f"vbrowse_grid_{key}"):
        for start in range(0, len(shown), columns):
            for column, v in zip(st.columns(columns, gap="small"), shown[start:start + columns]):
                with column:
                    vehicle_card(v, key, show_owner=show_owner, show_fleet=show_fleet)


def sort_by_attention(vehicles: list[dict]) -> list[dict]:
    """Critical first, then High, Moderate, Low, no prediction; ties by vehicle ID."""
    return sorted(vehicles, key=lambda v: (RISK_SEVERITY.get(v.get("latest_risk_level"), 4),
                                           -(v.get("open_maintenance") or 0), str(v["vehicle_id"])))


# ------------------------------------------------------------------ brand, sidebar, header

def brand_html(compact: bool = False) -> str:
    tag = "" if compact else f'<div class="tag">{esc(TAGLINE)}</div>'
    return (f'<div class="vpm-brand"><div class="logo" aria-hidden="true">VP</div>'
            f'<div><div class="name">{esc(APP_NAME)}</div>{tag}</div></div>')


def initials(user: dict) -> str:
    name = user.get("full_name") or user["email"]
    parts = [p for p in name.replace("@", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "U"


def sidebar_profile(user: dict) -> None:
    st.markdown(
        f'<div class="vpm-profile"><div style="display:flex;align-items:center;min-width:0">'
        f'<span class="vpm-avatar" aria-hidden="true">{esc(initials(user))}</span>'
        f'<div style="min-width:0"><div style="font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">'
        f'{esc(user.get("full_name") or user["email"])}</div>'
        f'<span class="vpm-role">{esc(user["role_label"])}</span></div></div>'
        f'<div class="vpm-muted" style="margin-top:.4rem;overflow:hidden;text-overflow:ellipsis">{esc(user["email"])}</div>'
        f'</div>', unsafe_allow_html=True)


def header(section_name: str | None = None, page_name: str | None = None) -> None:
    user = current_user()
    # Keyed container: theme.CSS makes it sticky just below Streamlit's fixed toolbar.
    with st.container(key="vpm_header"):
        _header_row(user, section_name, page_name)


def _header_row(user: dict, section_name: str | None, page_name: str | None) -> None:
    left, bell_col, account_col = st.columns([6, 1.1, 1.7], vertical_alignment="center")
    with left:
        crumbs = [c for c in (section_name, page_name) if c]
        trail = '<span class="sep">/</span>'.join(
            f"<b>{esc(c)}</b>" if i == len(crumbs) - 1 else esc(c) for i, c in enumerate(crumbs))
        st.markdown(f'<div class="vpm-topbar"><nav class="vpm-crumbs" aria-label="Breadcrumb">{trail}</nav></div>',
                    unsafe_allow_html=True)
    with bell_col, st.container(key="vpm_bell"):
        notification_bell()
    with account_col, st.container(key="vpm_account"):
        with st.popover(f"{initials(user)} · {user['role_label']}", width="stretch"):
            sidebar_profile(user)
            st.write("")
            if st.button("Change password", key="hdr_change_pw", width="stretch"):
                go("account")
            if st.button("Sign out", key="danger_hdr_sign_out", width="stretch"):
                sign_out("You have been signed out.")
                st.rerun()


def notification_html(n: dict, compact: bool = False) -> str:
    tone = SEVERITY_TONE.get(n["severity"], T["accent"])
    unread = n["status"] == "UNREAD"
    status = ('<span class="vpm-dot" aria-hidden="true"></span>Unread' if unread else "Read")
    vehicle = f" · Vehicle {esc(n['vehicle_id'])}" if n.get("vehicle_id") else ""
    message = "" if compact else f'<div class="m">{esc(n.get("message"))}</div>'
    action = (f'<div class="m">Recommended: {esc(n["recommended_action"])}</div>'
              if not compact and n.get("recommended_action") else "")
    return (f'<div class="vpm-note{" unread" if unread else ""}" style="--tone:{tone}">'
            f'<div class="t"><span class="sev">{esc(SEVERITY_STYLE.get(n["severity"], n["severity"]))}</span>'
            f'{esc(n["title"])}</div>'
            f'{message}{action}<div class="meta">{fmt_time(n["created_at"])}{vehicle} · {status}</div></div>')


def notification_bell() -> None:
    data = call(api().get, "/notifications", limit=8, quiet=True) or {"unread_count": 0, "notifications": []}
    unread = data["unread_count"]
    label = f"{unread} new" if unread else "0"
    with st.popover(label, help=f"Notifications: {unread} unread", width="stretch"):
        st.markdown(f"**Notifications** · {unread} unread")
        if not data["notifications"]:
            st.caption("You're all caught up — no notifications yet.")
        for n in data["notifications"]:
            st.markdown(notification_html(n, compact=True), unsafe_allow_html=True)
            buttons = st.columns(2)
            if n.get("vehicle_id") and buttons[0].button("Open vehicle", key=f"bell_open_{n['notification_id']}"):
                call(api().post, f"/notifications/{n['notification_id']}/read", quiet=True)
                go("vehicle_detail", selected_vehicle=n["vehicle_id"])
            if n["status"] == "UNREAD" and buttons[1].button("Mark read", key=f"bell_read_{n['notification_id']}"):
                call(api().post, f"/notifications/{n['notification_id']}/read")
                toast("Notification marked as read")
                st.rerun()
        row = st.columns(2)
        if unread and row[0].button("Mark all read", key="bell_read_all"):
            call(api().post, "/notifications/read-all")
            toast("All notifications marked as read")
            st.rerun()
        if row[1].button("View all", key="bell_view_all"):
            go("notifications")


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")
