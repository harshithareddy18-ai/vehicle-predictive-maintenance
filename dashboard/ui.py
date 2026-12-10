"""Shared dashboard components: session, layout, cards, badges, tables, bell."""

from __future__ import annotations

import html
from datetime import datetime

import pandas as pd
import streamlit as st

from dashboard import theme
from dashboard.api_client import ApiClient, ApiError
from dashboard.theme import T

APP_NAME = "Vehicle Predictive Maintenance"
TAGLINE = "Predict. Monitor. Maintain."

# Risk / severity are always shown as icon + text, never by colour alone.
RISK_STYLE = {
    "HEALTHY": ("✔", "Healthy", "risk-healthy"),
    "MODERATE": ("◆", "Moderate", "risk-moderate"),
    "HIGH": ("▲", "High", "risk-high"),
    "CRITICAL": ("⛔", "Critical", "risk-critical"),
    None: ("…", "Awaiting Telemetry Data", "risk-awaiting"),
}
SEVERITY_STYLE = {"INFO": "◆ Moderate", "WARNING": "▲ High", "CRITICAL": "⛔ Critical"}
SEVERITY_TONE = {"INFO": T["warning"], "WARNING": T["high"], "CRITICAL": T["critical"]}
NOTIFICATION_ICON = {"INFO": "ℹ️", "WARNING": "⚠️", "CRITICAL": "🚨"}
CATEGORY_OPTIONS = {"truck": "Truck", "ev": "Electric Vehicle", "aircraft": "Aircraft"}
CATEGORY_ICONS = {"Aircraft": "✈️", "Truck": "🚚", "Electric Vehicle": "⚡"}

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
            st.error(error.message, icon="⚠️")
        return None


def toast(message: str, icon: str = "✅") -> None:
    """Show a toast now and survive the st.rerun() that usually follows."""
    st.session_state.setdefault("vpm_toasts", []).append((message, icon))


def show_toasts() -> None:
    for message, icon in st.session_state.pop("vpm_toasts", []):
        st.toast(message, icon=icon)


# ------------------------------------------------------------------ formatting

def esc(value) -> str:
    return html.escape("" if value is None else str(value))


def risk_badge(level: str | None, label: str | None = None) -> str:
    icon, text, cls = RISK_STYLE.get(level, RISK_STYLE[None])
    return f'<span class="badge {cls}">{icon} {esc(label or text)}</span>'


def show_risk(level: str | None, label: str | None = None) -> None:
    st.markdown(risk_badge(level, label), unsafe_allow_html=True)


def card_html(label: str, value, note: str | None = None, icon: str | None = None, tone: str | None = None) -> str:
    value = "—" if value is None else value
    ico = f'<span class="ico">{icon}</span>' if icon else ""
    note_html = f'<div class="note">{esc(note)}</div>' if note else ""
    style = f' style="--tone:{tone}"' if tone else ""
    return (f'<div class="vpm-card"{style}><div class="lbl">{ico}{esc(label)}</div>'
            f'<div class="v">{esc(value)}</div>{note_html}</div>')


def card(label: str, value, note: str | None = None, icon: str | None = None, tone: str | None = None) -> None:
    st.markdown(card_html(label, value, note, icon, tone), unsafe_allow_html=True)


def cards(items: list[tuple], per_row: int | None = None) -> None:
    """items: (label, value[, note[, icon[, tone]]]). Wraps into rows on wide sets."""
    per_row = per_row or min(len(items), 6) or 1
    for start in range(0, len(items), per_row):
        row = items[start:start + per_row]
        for column, item in zip(st.columns(per_row), row):
            with column:
                card(*item)


def health_bar(score, label: str = "Health") -> str:
    if score is None:
        return f'<div class="vpm-muted">{esc(label)}: not assessed yet</div>'
    score = float(score)
    tone = T["success"] if score >= 80 else T["warning"] if score >= 60 else T["high"] if score >= 40 else T["critical"]
    return (f'<div class="vpm-muted">{esc(label)} <b style="color:{T["text"]}">{score:.1f}</b> / 100</div>'
            f'<div class="vpm-bar" style="--tone:{tone}" role="img" aria-label="{esc(label)} {score:.0f} of 100">'
            f'<i style="width:{max(2, min(score, 100)):.0f}%"></i></div>')


def fmt_time(value) -> str:
    if not value:
        return "—"
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return str(value)


def fmt_score(value, digits: int = 2) -> str:
    return "—" if value is None else f"{float(value):.{digits}f}"


def page_title(title: str, subtitle: str | None = None, eyebrow: str | None = None) -> None:
    eyebrow = eyebrow or (current_user() or {}).get("role_label", "")
    st.markdown(f'<div class="vpm-pagehead"><div class="eyebrow">{esc(eyebrow)}</div>'
                f'<h1>{esc(title)}</h1>{f"<p>{esc(subtitle)}</p>" if subtitle else ""}</div>',
                unsafe_allow_html=True)


def section(title: str, hint: str | None = None, icon: str = "") -> None:
    st.markdown(f'<div class="vpm-section">{icon} {esc(title)}'
                f'{f"<span class=hint>· {esc(hint)}</span>" if hint else ""}</div>', unsafe_allow_html=True)


def empty_state(title: str, text: str = "", icon: str = "🗂️") -> None:
    st.markdown(f'<div class="vpm-empty"><div class="i">{icon}</div><h4>{esc(title)}</h4>'
                f'<p>{esc(text)}</p></div>', unsafe_allow_html=True)


def table(rows: list[dict], columns: dict[str, str], empty: str = "Nothing to show yet.",
          search_key: str | None = None) -> None:
    """Dark dataframe; with search_key, adds a search box that filters all visible columns."""
    if not rows:
        empty_state(empty, icon="🗂️")
        return
    frame = pd.DataFrame(rows)
    present = [c for c in columns if c in frame.columns]
    frame = frame[present].rename(columns=columns)
    if search_key:
        query = st.text_input("Search", key=search_key, placeholder="Type to filter rows…",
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
    names = {v["vehicle_id"]: f"{v['vehicle_id']} · {v.get('registration_no') or ''} · "
                              f"{v.get('make') or ''} {v.get('model_name') or ''}".strip() for v in vehicles}
    choice = st.selectbox(label, ids, index=index, format_func=lambda i: names[i], key=f"{key}_box")
    st.session_state[key] = choice
    return next(v for v in vehicles if v["vehicle_id"] == choice)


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
        f'<div class="vpm-profile"><div style="display:flex;align-items:center">'
        f'<span class="vpm-avatar" aria-hidden="true">{esc(initials(user))}</span>'
        f'<div style="min-width:0"><div style="font-weight:600;overflow:hidden;text-overflow:ellipsis">'
        f'{esc(user.get("full_name") or user["email"])}</div>'
        f'<span class="vpm-role">{esc(user["role_label"])}</span></div></div>'
        f'<div class="vpm-muted" style="margin-top:.45rem;overflow:hidden;text-overflow:ellipsis">{esc(user["email"])}</div>'
        f'</div>', unsafe_allow_html=True)


def header(section_name: str | None = None, page_name: str | None = None) -> None:
    user = current_user()
    left, bell_col, account_col = st.columns([6, 1.15, 1.6], vertical_alignment="center")
    with left:
        crumbs = [c for c in (section_name, page_name) if c]
        trail = '<span class="sep">›</span>'.join(
            f"<b>{esc(c)}</b>" if i == len(crumbs) - 1 else esc(c) for i, c in enumerate(crumbs))
        st.markdown(f'<div class="vpm-topbar"><nav class="vpm-crumbs" aria-label="Breadcrumb">'
                    f'{esc(APP_NAME)}<span class="sep">›</span>{trail}</nav></div>', unsafe_allow_html=True)
    with bell_col:
        notification_bell()
    with account_col:
        with st.popover(f"👤 {initials(user)} · {user['role_label']}", width="stretch"):
            sidebar_profile(user)
            st.write("")
            if st.button("🔑 Change password", key="hdr_change_pw", width="stretch"):
                go("account")
            if st.button("⎋ Sign out", key="danger_hdr_sign_out", width="stretch"):
                sign_out("You have been signed out.")
                st.rerun()


def notification_html(n: dict, compact: bool = False) -> str:
    tone = SEVERITY_TONE.get(n["severity"], T["accent"])
    unread = n["status"] == "UNREAD"
    status = ('<span class="vpm-dot" aria-hidden="true"></span><b>Unread</b>' if unread else "Read")
    vehicle = f" · Vehicle <b>{esc(n['vehicle_id'])}</b>" if n.get("vehicle_id") else ""
    message = "" if compact else f'<div class="m">{esc(n.get("message"))}</div>'
    action = (f'<div class="m">Recommended: <b>{esc(n["recommended_action"])}</b></div>'
              if not compact and n.get("recommended_action") else "")
    return (f'<div class="vpm-note{" unread" if unread else ""}" style="--tone:{tone}">'
            f'<div class="t">{NOTIFICATION_ICON.get(n["severity"], "ℹ️")} '
            f'{esc(SEVERITY_STYLE.get(n["severity"], n["severity"]))} · {esc(n["title"])}</div>'
            f'{message}{action}<div class="meta">{fmt_time(n["created_at"])}{vehicle} · {status}</div></div>')


def notification_bell() -> None:
    data = call(api().get, "/notifications", limit=8, quiet=True) or {"unread_count": 0, "notifications": []}
    unread = data["unread_count"]
    label = f"🔔 {unread} new" if unread else "🔔 0"
    with st.popover(label, help=f"{unread} unread notification(s)", width="stretch"):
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
