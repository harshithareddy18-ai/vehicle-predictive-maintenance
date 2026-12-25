"""Design system: tokens, global CSS and the Plotly chart theme.

Native widgets are themed through .streamlit/config.toml (same tokens). This
module styles the custom components (stat strip, distribution bars, vehicle
cards, badges, header, login, notification items) and keeps every chart on the
same restrained template. Flat surfaces only: no gradients, glow, blur or
lift-on-hover. CSS targets our own classes, Streamlit's documented
``st-key-<key>`` classes and stable ``data-testid`` attributes.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

from dashboard import icons

T = {
    "bg": "#0B0F14", "sidebar": "#10161F", "card": "#151D27", "elevated": "#1B2633", "border": "#293543",
    "text": "#E8EDF3", "text2": "#98A6B5", "muted": "#6B7785", "accent": "#3B82F6",
    "success": "#22A06B", "warning": "#D69E36", "high": "#D0773C", "critical": "#D9534F", "awaiting": "#5B6B7D",
}
# Backwards-compatible aliases used by older call sites.
T["bg2"] = T["sidebar"]
T["accent2"] = T["muted"]

RISK_COLORS = {"HEALTHY": T["success"], "MODERATE": T["warning"], "HIGH": T["high"],
               "CRITICAL": T["critical"], "AWAITING": T["awaiting"], None: T["awaiting"]}
# Keyed by the failure-risk names in dashboard/views/fleet.py (RISK_NAMES): "Low" is a risk band, not health.
RISK_NAME_COLORS = {"Low": T["success"], "Moderate": T["warning"], "High": T["high"],
                    "Critical": T["critical"], "No prediction": T["awaiting"]}
HEALTH_COLORS = {"GOOD": T["success"], "FAIR": T["warning"], "POOR": T["high"], "CRITICAL": T["critical"],
                 "UNKNOWN": T["awaiting"]}
# One hue for single-series charts; a neutral ramp when categories carry no meaning.
CATEGORICAL = [T["accent"], "#7C8BA1", "#4B5A6B", "#A9B6C4", T["warning"], T["critical"]]

# ------------------------------------------------------------------ Plotly

# Streamlit's own UI font, so charts and text match.
FONT = '"Source Sans", "Source Sans Pro", system-ui, -apple-system, "Segoe UI", sans-serif'

pio.templates["vpm_dark"] = go.layout.Template(layout=go.Layout(
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    font={"family": FONT, "color": T["text2"], "size": 12},
    title={"font": {"color": T["text"], "size": 14}, "x": 0, "xanchor": "left", "pad": {"l": 4}},
    colorway=CATEGORICAL,
    xaxis={"gridcolor": "rgba(41,53,67,.6)", "linecolor": T["border"], "zerolinecolor": T["border"],
           "tickfont": {"color": T["text2"]}, "title": {"font": {"color": T["text2"], "size": 12}}},
    yaxis={"gridcolor": "rgba(41,53,67,.6)", "linecolor": T["border"], "zerolinecolor": T["border"],
           "tickfont": {"color": T["text2"]}, "title": {"font": {"color": T["text2"], "size": 12}}},
    legend={"bgcolor": "rgba(0,0,0,0)", "font": {"color": T["text2"], "size": 12}, "orientation": "h",
            "y": -0.2, "x": 0, "title": {"font": {"size": 12, "color": T["muted"]}}},
    hoverlabel={"bgcolor": T["elevated"], "bordercolor": T["border"], "font": {"color": T["text"]}},
    bargap=0.35,
    margin={"t": 44, "r": 12, "b": 36, "l": 8},
))
pio.templates.default = "plotly_dark+vpm_dark"


def chart(figure, height: int = 320, key: str | None = None) -> None:
    """Render a Plotly figure with the shared template (Streamlit theme off)."""
    figure.update_layout(template="plotly_dark+vpm_dark", height=height)
    st.plotly_chart(figure, theme=None, width="stretch", key=key,
                    config={"displaylogo": False, "displayModeBar": False})


def daily_axis(figure, days) -> None:
    """Readable day axis for per-day counts: whole days as ticks, padded when there is only one day,
    counts starting at zero (Plotly otherwise shows sub-second ticks for a single date)."""
    import pandas as pd
    days = pd.to_datetime(pd.Series(list(days))).dropna()
    if days.empty:
        return
    first, last = days.min(), days.max()
    span = (last - first).days
    figure.update_xaxes(type="date", tickformat="%d %b", dtick=86400000 if span <= 14 else None,
                        range=[first - pd.Timedelta(days=1), last + pd.Timedelta(days=1)] if span < 3 else None)
    figure.update_yaxes(rangemode="tozero")


# ------------------------------------------------------------------ navigation icons (Lucide, CSS masks)

# url_path of each page -> Lucide icon. Streamlit's st.Page only accepts emoji or Material
# icons, so the sidebar draws the Lucide icon itself with a CSS mask keyed by the link's href.
NAV_ICONS = {
    "admin": "layout-dashboard", "users": "users", "fleets": "truck", "vehicles": "car",
    "predictions": "activity", "all-notifications": "megaphone", "maintenance": "wrench",
    "uploads": "database", "models": "cpu", "health": "server", "classic": "chart-column",
    "fleet": "layout-dashboard", "fleet-vehicles": "car", "fleet-predictions": "activity",
    "my-vehicles": "car", "add-vehicle": "circle-plus", "upload": "upload", "results": "gauge",
    "history": "history", "vehicle-health": "heart-pulse", "recommendations": "lightbulb", "passport": "book-open",
    "vehicle": "search", "notifications": "bell", "account": "user", "pending": "clock",
}


def _nav_icon_css() -> str:
    rules = ['[data-testid="stSidebarNav"] a::before { content:""; width:16px; height:16px; flex:0 0 16px;'
             ' margin-right:.6rem; background: currentColor; opacity:.75;'
             ' -webkit-mask: var(--ico) center/contain no-repeat; mask: var(--ico) center/contain no-repeat; }']
    # Links without a mapped icon get an empty one (an undefined mask would paint a solid square).
    rules.append('[data-testid="stSidebarNav"] a { --ico: url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27/%3E"); }')
    for path, name in NAV_ICONS.items():
        uri = icons.data_uri(name)
        # Default pages are linked at the app root, so they are also matched by their page title (below).
        rules.append(f'[data-testid="stSidebarNav"] a[href$="/{path}"] {{ --ico: {uri}; }}')
    return "\n".join(rules)


def nav_default_icon(name: str) -> None:
    """The default page is linked at the app root ("/"), so its icon is set for the signed-in role."""
    if name in icons.PATHS:
        st.markdown(f'<style>[data-testid="stSidebarNav"] a[href$="/"] {{ --ico: {icons.data_uri(name)}; }}</style>',
                    unsafe_allow_html=True)


def _header_icon_css() -> str:
    return (f'.st-key-vpm_bell [data-testid="stPopover"] button {{ --ico: {icons.data_uri("bell")}; }}\n'
            f'.st-key-vpm_account [data-testid="stPopover"] button {{ --ico: {icons.data_uri("user")}; }}\n'
            '.st-key-vpm_bell [data-testid="stPopover"] button > div:first-child::before,'
            '.st-key-vpm_account [data-testid="stPopover"] button > div:first-child::before {'
            ' content:""; display:inline-block; width:15px; height:15px; margin-right:.45rem; vertical-align:-2px;'
            ' background: currentColor; -webkit-mask: var(--ico) center/contain no-repeat;'
            ' mask: var(--ico) center/contain no-repeat; }')


# ------------------------------------------------------------------ CSS

CSS = f"""
<style>
:root {{
  --bg:{T['bg']}; --side:{T['sidebar']}; --card:{T['card']}; --elev:{T['elevated']}; --border:{T['border']};
  --text:{T['text']}; --text2:{T['text2']}; --muted:{T['muted']}; --accent:{T['accent']};
  --ok:{T['success']}; --warn:{T['warning']}; --high:{T['high']}; --crit:{T['critical']}; --idle:{T['awaiting']};
}}
.stApp {{ font-feature-settings: "tnum" 1; }}
.stApp {{ background: var(--bg); }}
.block-container {{ padding-top: 4.25rem; padding-bottom: 3rem; max-width: 1360px; }}
h1, h2, h3, h4 {{ color: var(--text); letter-spacing: -.01em; font-weight: 600 !important; }}
a {{ color: #6EA3F8; }}
*:focus-visible {{ outline: 2px solid var(--accent) !important; outline-offset: 2px; }}
hr {{ border-color: var(--border) !important; }}
[data-testid="stCaptionContainer"] {{ color: var(--text2); }}

/* ---- sidebar ---- */
[data-testid="stSidebar"] {{ border-right: 1px solid var(--border); }}
[data-testid="stSidebarNav"] a {{ border-radius: 6px; display:flex; align-items:center; }}
[data-testid="stSidebarNav"] a:hover {{ background: var(--card); }}
[data-testid="stSidebarNav"] a[aria-current="page"] {{ background: var(--elev); box-shadow: inset 2px 0 0 var(--accent); }}
[data-testid="stSidebarNav"] a[aria-current="page"]::before {{ opacity: 1; background: var(--text); }}
[data-testid="stNavSectionHeader"] {{ color: var(--muted); font-size: .7rem; letter-spacing: .08em; text-transform: uppercase; }}
{_nav_icon_css()}

/* ---- buttons, forms ---- */
.stButton button, .stFormSubmitButton button, .stDownloadButton button, [data-testid="stPopover"] button {{
  font-weight: 500; box-shadow: none; transition: background-color .12s ease, border-color .12s ease;
}}
.stButton button:hover, .stFormSubmitButton button:hover, .stDownloadButton button:hover {{ border-color: #3D4D60; }}
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"] {{
  background: var(--accent); border: 1px solid var(--accent); color: #fff;
}}
.stButton button[kind="primary"]:hover, .stFormSubmitButton button[kind="primaryFormSubmit"]:hover {{
  background: #2F6FDB; border-color: #2F6FDB; color: #fff;
}}
.stButton button:disabled, .stFormSubmitButton button:disabled {{ opacity: .45; }}
[class*="st-key-danger"] button {{ color: #E8908D !important; }}
[class*="st-key-danger"] button:hover {{ border-color: var(--crit) !important; background: rgba(217,83,79,.08) !important; }}
[data-testid="stForm"] {{ border: 1px solid var(--border); border-radius: 8px; padding: 1rem 1rem .5rem; }}
[data-testid="stFileUploaderDropzone"] {{ background: var(--card) !important; border: 1px dashed #3D4D60 !important;
  border-radius: 8px !important; }}
[data-testid="stFileUploaderDropzone"]:hover {{ border-color: var(--accent) !important; }}
[data-testid="stExpander"] details {{ border-color: var(--border); border-radius: 8px; }}
[data-testid="stDataFrame"] {{ border-radius: 6px; overflow: hidden; }}
[data-testid="stPlotlyChart"] {{ border: 1px solid var(--border); border-radius: 8px; padding: 4px 8px; background: var(--card); }}
[data-testid="stMetric"] {{ border: 1px solid var(--border); border-radius: 8px; padding: 10px 14px; background: var(--card); }}
[data-testid="stAlert"] {{ border-radius: 6px; }}

/* ---- page structure ---- */
.vpm-topbar {{ display:flex; align-items:center; min-height:38px; }}
.vpm-crumbs {{ color: var(--muted); font-size:.82rem; }}
.vpm-crumbs b {{ color: var(--text2); font-weight:500; }}
.vpm-crumbs .sep {{ margin: 0 .45rem; color: #3D4D60; }}
.vpm-pagehead {{ margin: .4rem 0 1.25rem; }}
.vpm-pagehead .eyebrow {{ color: var(--muted); font-size:.75rem; font-weight:500; letter-spacing:.04em; }}
.vpm-pagehead h1 {{ font-size: 1.5rem; line-height:1.25; margin: .1rem 0 .2rem; padding: 0; }}
.vpm-pagehead p {{ color: var(--text2); margin: 0; font-size: .9rem; max-width: 62rem; }}
.vpm-section {{ display:flex; align-items:baseline; gap:.6rem; flex-wrap:wrap; margin: 1.6rem 0 .6rem;
  color: var(--text); font-weight:600; font-size:.95rem; }}
.vpm-section span.hint {{ color: var(--muted); font-weight:400; font-size:.8rem; }}
.vpm-sub {{ color: var(--text2); font-size: .85rem; }}
.vpm-muted {{ color: var(--muted); font-size: .8rem; }}
.vpm-panel {{ background: var(--card); border:1px solid var(--border); border-radius:8px; padding: 14px 16px; }}
.vpm-kv {{ display:grid; grid-template-columns: max-content 1fr; gap: .35rem 1.1rem; font-size:.87rem; margin:0; }}
.vpm-kv dt {{ color: var(--text2); }} .vpm-kv dd {{ margin:0; color: var(--text); }}
.vpm-bar {{ height: 6px; border-radius: 3px; background: var(--elev); overflow:hidden; margin-top:.4rem; }}
.vpm-bar > i {{ display:block; height:100%; background: var(--tone, var(--accent)); }}
.vpm-empty {{ padding: 1.6rem 1.2rem; border:1px dashed var(--border); border-radius:8px; color: var(--text2); }}
.vpm-empty h4 {{ margin:0 0 .25rem; font-size:.95rem; padding:0; }} .vpm-empty p {{ margin:0; font-size:.87rem; }}
.vpm-empty .i {{ color: var(--muted); margin-bottom:.4rem; }}
.future {{ border:1px dashed var(--border); border-radius:8px; padding:12px 14px; color: var(--text2); }}
.ico {{ flex: 0 0 auto; }}

/* ---- stat strip: one bordered surface, divided cells (not a row of coloured cards) ---- */
.vpm-stats {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); margin: .2rem 0 1rem;
  background: var(--card); border:1px solid var(--border); border-radius:8px; overflow:hidden; }}
.vpm-stat {{ padding: 12px 16px; border-left: 1px solid var(--border); margin-left:-1px; min-width:0; }}
.vpm-stat .lbl {{ color: var(--text2); font-size:.78rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.vpm-stat .v {{ color: var(--text); font-size: 1.45rem; font-weight: 600; line-height:1.25; margin-top:.2rem; overflow-wrap:anywhere; }}
.vpm-stat .v.small {{ font-size: 1.05rem; padding-top:.2rem; }}
.vpm-stat .note {{ color: var(--muted); font-size:.75rem; margin-top:.1rem; }}

/* ---- distribution: segmented bar + legend with counts ---- */
.vpm-dist {{ background: var(--card); border:1px solid var(--border); border-radius:8px; padding: 14px 16px 6px; height:100%; }}
.vpm-dist .hd {{ display:flex; justify-content:space-between; align-items:baseline; gap:.6rem; flex-wrap:wrap; }}
.vpm-dist .hd b {{ font-weight:600; font-size:.9rem; color: var(--text); }}
.vpm-dist .hd span {{ color: var(--muted); font-size:.78rem; }}
.vpm-seg {{ display:flex; height:8px; border-radius:4px; overflow:hidden; background: var(--elev); margin: .7rem 0 .4rem; gap:2px; }}
.vpm-seg > i {{ display:block; height:100%; }}
.vpm-legend {{ display:grid; grid-template-columns: repeat(auto-fit, minmax(118px, 1fr)); gap: 0 .8rem; }}
.vpm-legend .vpm-stat {{ border:0; margin:0; padding: 8px 0; }}
.vpm-legend .vpm-stat .v {{ font-size:1.15rem; }}
.vpm-legend .sw {{ display:inline-block; width:8px; height:8px; border-radius:2px; margin-right:.45rem; vertical-align:1px; }}

/* ---- badges: dot + text, tinted, never colour alone ---- */
.badge {{ display:inline-flex; align-items:center; gap:.4rem; padding: 2px 8px; border-radius: 4px; font-weight: 500;
  font-size: .78rem; line-height:1.5; background: var(--elev); color: var(--text); white-space:nowrap; }}
.badge::before {{ content:""; width:7px; height:7px; border-radius:50%; background: var(--tone, var(--idle)); flex:0 0 7px; }}
.risk-healthy  {{ --tone: var(--ok); }}
.risk-moderate {{ --tone: var(--warn); }}
.risk-high     {{ --tone: var(--high); }}
.risk-critical {{ --tone: var(--crit); background: rgba(217,83,79,.14); }}
.risk-awaiting {{ --tone: var(--idle); color: var(--text2); }}
.vpm-legacy {{ display:inline-block; margin-left:.4rem; padding:1px 7px; border-radius:4px; font-size:.7rem; font-weight:500;
  letter-spacing:.03em; color: var(--text2); border:1px solid var(--border); }}

/* ---- band scale (failure risk 0–1, vehicle health 0–100) ---- */
.vpm-scale {{ background: var(--card); border:1px solid var(--border); border-radius:8px; padding: 12px 16px 10px; margin-bottom:.6rem; }}
.vpm-scale .hd {{ display:flex; justify-content:space-between; gap:.6rem; color: var(--text2); font-size:.82rem; }}
.vpm-scale .hd b {{ color: var(--text); font-weight:600; }}
.vpm-scale .track {{ position:relative; height:8px; margin: .8rem 0 .35rem; border-radius:4px; background: var(--elev); }}
.vpm-scale .track i {{ position:absolute; top:0; bottom:0; opacity:.38; }}
.vpm-scale .track i:first-child {{ border-radius:4px 0 0 4px; }} .vpm-scale .track i:last-of-type {{ border-radius:0 4px 4px 0; }}
.vpm-scale .track em {{ position:absolute; top:-5px; width:3px; height:18px; margin-left:-1.5px; border-radius:2px; background: var(--text); }}
.vpm-scale .ticks {{ position:relative; height:1rem; font-size:.7rem; color: var(--muted); }}
.vpm-scale .ticks span {{ position:absolute; transform: translateX(-50%); }}
.vpm-scale .ticks span:first-child {{ transform:none; }} .vpm-scale .ticks span:last-child {{ transform: translateX(-100%); }}
.vpm-scale .note {{ color: var(--muted); font-size:.75rem; margin-top:.3rem; }}

/* ---- upload steps ---- */
.vpm-steps {{ display:flex; gap:0; list-style:none; padding:0; margin:.2rem 0 1.2rem; border:1px solid var(--border);
  border-radius:8px; background: var(--card); overflow:hidden; }}
ol.vpm-steps {{ padding-left:0 !important; margin-left:0 !important; }}
.vpm-steps li {{ margin:0 !important; padding-left:14px !important; }}
.vpm-steps li {{ flex:1 1 0; display:flex; align-items:center; gap:.6rem; padding: 10px 14px; color: var(--text2);
  font-size:.86rem; border-left:1px solid var(--border); }}
.vpm-steps li:first-child {{ border-left:0; }}
.vpm-steps .n {{ width:22px; height:22px; border-radius:50%; border:1px solid var(--border); display:inline-flex;
  align-items:center; justify-content:center; font-size:.75rem; color: var(--text2); flex:0 0 22px; }}
.vpm-steps .s {{ margin-left:auto; font-size:.72rem; color: var(--muted); }}
.vpm-steps li.done {{ color: var(--text); }}
.vpm-steps li.done .n {{ background: var(--ok); border-color: var(--ok); color:#fff; }}
.vpm-steps li.done .s {{ color: var(--ok); }}

/* ---- notifications ---- */
.vpm-note {{ border:1px solid var(--border); border-left: 2px solid var(--tone, var(--border)); border-radius: 6px;
  padding: 9px 12px; margin-bottom: .5rem; background: var(--card); }}
.vpm-note .t {{ font-weight:600; color: var(--text); font-size:.88rem; display:flex; gap:.5rem; align-items:baseline; flex-wrap:wrap; }}
.vpm-note .sev {{ font-size:.72rem; font-weight:600; letter-spacing:.04em; text-transform:uppercase; color: var(--tone); }}
.vpm-note .m {{ color: var(--text2); font-size:.85rem; margin-top:.15rem; }}
.vpm-note .meta {{ color: var(--muted); font-size:.75rem; margin-top:.3rem; }}
.vpm-dot {{ display:inline-block; width:6px; height:6px; border-radius:50%; background: var(--accent); margin-right:.3rem; vertical-align:1px; }}

/* ---- brand, profile ---- */
.vpm-brand {{ display:flex; align-items:center; gap:.6rem; }}
.vpm-brand .logo {{ width:30px; height:30px; border-radius:6px; display:flex; align-items:center; justify-content:center;
  background: var(--accent); color:#fff; font-weight:600; font-size:.8rem; }}
.vpm-brand .name {{ font-weight:600; color: var(--text); line-height:1.2; }}
.vpm-brand .tag {{ color: var(--text2); font-size:.78rem; }}
.vpm-profile {{ border-top:1px solid var(--border); padding:12px 2px 4px; margin-top:.4rem; }}
.vpm-avatar {{ width:30px; height:30px; border-radius:50%; display:inline-flex; align-items:center; justify-content:center;
  background: var(--elev); border:1px solid var(--border); color: var(--text); font-weight:600; font-size:.78rem;
  margin-right:.55rem; flex: 0 0 30px; }}
.vpm-role {{ display:inline-block; font-size:.72rem; color: var(--text2); }}

/* ---- sticky page header: stays just below Streamlit's fixed 3.75rem toolbar ---- */
/* Streamlit wraps keyed containers in a same-height stLayoutWrapper, so the wrapper is what sticks. */
[data-testid="stLayoutWrapper"]:has(> .st-key-vpm_header) {{ position: sticky; top: 3.75rem; z-index: 50; }}
.st-key-vpm_header {{ background: var(--bg); border-bottom: 1px solid var(--border); padding: .35rem 0 .45rem; margin-bottom: .2rem; }}
.st-key-vpm_header [data-testid="stPopover"] button p {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.st-key-vpm_header .vpm-crumbs {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; display:block; }}
{_header_icon_css()}

/* ---- vehicle cards ---- */
[class*="st-key-vcard_"] {{ background: var(--card); border:1px solid var(--border) !important; border-radius:8px;
  padding: 0 0 12px !important; overflow:hidden; gap: .55rem; transition: border-color .12s ease; }}
[class*="st-key-vcard_"] > * {{ flex-shrink: 0; }}
[class*="st-key-vcard_"]:hover {{ border-color: #46586D !important; }}
[class*="st-key-vcard_"] .stButton, [class*="st-key-vcard_"] [data-testid="stMarkdownContainer"] {{ padding: 0 14px; }}
[class*="st-key-vcard_"] [data-testid="stElementContainer"]:first-child [data-testid="stMarkdownContainer"] {{ padding:0; }}
.vpm-vphoto {{ position:relative; aspect-ratio: 16 / 9; background: var(--elev); overflow:hidden; }}
.vpm-vphoto img {{ width:100%; height:100%; object-fit:cover; display:block; }}
.vpm-vphoto .cat {{ position:absolute; left:10px; top:10px; display:inline-flex; align-items:center; gap:.35rem;
  background: rgba(11,15,20,.82); color: var(--text); font-size:.72rem; font-weight:500; padding: 3px 8px; border-radius:4px; }}
/* Streamlit pulls a markdown block's last child up by 1rem; card parts must keep their real height. */
[class*="st-key-vcard_"] [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.vpm-vc {{ padding-top: .1rem; }}
.vpm-vc .id {{ font-weight:600; color: var(--text); font-size:.95rem; display:flex; justify-content:space-between; gap:.5rem; align-items:baseline; }}
.vpm-vc .id span {{ color: var(--text2); font-weight:400; font-size:.8rem; white-space:nowrap; }}
.vpm-vc .nm {{ color: var(--text2); font-size:.82rem; margin-top:.1rem; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.vpm-vc dl {{ display:grid; grid-template-columns: max-content minmax(0,1fr); gap:.3rem .8rem; margin:.7rem 0 0; font-size:.8rem; }}
.vpm-vc dt {{ color: var(--muted); display:flex; align-items:center; gap:.35rem; }} .vpm-vc dd {{ margin:0; color: var(--text); text-align:right; }}
.vpm-photo-note {{ color: var(--muted); font-size:.72rem; margin-top:.35rem; }}
.st-key-vbrowse_grid [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; gap: 14px; }}
.st-key-vbrowse_grid [data-testid="stColumn"] {{ min-width: 240px; }}

/* ---- vehicle summary (Vehicle Detail) ---- */
.vpm-vsum {{ display:grid; grid-template-columns: 260px minmax(0,1.2fr) minmax(0,1fr) minmax(220px,.9fr); gap: 1rem 1.4rem;
  background: var(--card); border:1px solid var(--border); border-radius:8px; padding: 14px; margin: .2rem 0 1.2rem; align-items: start; }}
.vpm-vsum .photo {{ aspect-ratio: 16/10; border-radius:6px; overflow:hidden; background: var(--elev); }}
.vpm-vsum .photo img {{ width:100%; height:100%; object-fit:cover; display:block; }}
.vpm-vsum .eyebrow {{ color: var(--text2); font-size:.78rem; display:flex; gap:.4rem; align-items:center; }}
.vpm-vsum h2 {{ margin: .2rem 0 .1rem; padding:0; font-size: 1.35rem; line-height:1.25; overflow-wrap:anywhere; }}
.vpm-vsum .reg {{ color: var(--text2); font-size:.9rem; }}
.vpm-vsum .spec {{ color: var(--muted); font-size:.82rem; margin-top:.35rem; }}
.vpm-vsum .vpm-kv {{ grid-template-columns: max-content minmax(0,1fr); font-size:.84rem; }}
.vpm-vsum .vpm-kv dd {{ overflow-wrap:anywhere; }}
.vpm-vsum .status {{ display:flex; flex-direction:column; gap:.8rem; }}
.vpm-vsum .blk .lbl {{ color: var(--text2); font-size:.75rem; margin-bottom:.3rem; }}
.vpm-reporthead {{ display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:.5rem .9rem; margin: .2rem 0 .8rem; }}

/* ---- tabs ---- */
[data-testid="stTabs"] [role="tablist"] {{ gap: .2rem; border-bottom: 1px solid var(--border); overflow-x: auto; scrollbar-width: thin; }}
[data-testid="stTabs"] [role="tab"] {{ padding: .4rem .75rem; white-space: nowrap; }}
[data-testid="stTabs"] [role="tabpanel"] {{ padding-top: 1rem; }}

/* ---- sign-in ---- */
.vpm-login-photo {{ border-radius:8px; overflow:hidden; border:1px solid var(--border); aspect-ratio: 16/10; background: var(--elev); }}
.vpm-login-photo img {{ width:100%; height:100%; object-fit:cover; display:block; }}
.vpm-login-copy {{ margin-top: 1.2rem; }}
.vpm-login-copy h1 {{ font-size: 1.6rem; line-height:1.25; margin: 1.1rem 0 .4rem; padding:0; }}
.vpm-login-copy p {{ color: var(--text2); max-width: 34rem; margin:0 0 .8rem; font-size:.92rem; }}
.vpm-login-copy ul {{ list-style:none; padding:0; margin: .6rem 0 0; }}
.vpm-login-copy li {{ color: var(--text2); margin: .45rem 0; display:flex; gap:.6rem; align-items:flex-start; font-size:.88rem; }}
.vpm-login-copy li svg {{ color: var(--text); margin-top:2px; }}
.vpm-login-copy li b {{ color: var(--text); font-weight:500; }}
.vpm-authhead h2 {{ margin: 0 0 .15rem; font-size:1.3rem; padding:0; }} .vpm-authhead p {{ color: var(--text2); margin:0 0 .6rem; font-size:.9rem; }}

/* ---- responsive ---- */
@media (max-width: 1150px) {{
  /* tablet: controls take their natural width, breadcrumbs shrink with an ellipsis */
  .st-key-vpm_header [data-testid="stHorizontalBlock"] {{ flex-wrap: nowrap !important; }}
  .st-key-vpm_header [data-testid="stColumn"]:first-child {{ flex: 1 1 auto !important; min-width: 0 !important; width: auto !important; }}
  .st-key-vpm_header [data-testid="stColumn"]:not(:first-child) {{ flex: 0 0 auto !important; width: auto !important; min-width: 0 !important; }}
  .vpm-vsum {{ grid-template-columns: 220px minmax(0,1fr) minmax(0,1fr); }}
  .vpm-vsum .status {{ grid-column: 1 / -1; flex-direction: row; flex-wrap: wrap; }}
  .vpm-vsum .status .blk {{ flex: 1 1 220px; }}
}}
@media (max-width: 900px) {{
  .block-container {{ padding-left: 1rem; padding-right: 1rem; }}
  .vpm-pagehead h1 {{ font-size: 1.3rem; }}
  .vpm-stats {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .vpm-stat {{ border-top: 1px solid var(--border); margin-top:-1px; }}
  .vpm-vsum {{ grid-template-columns: minmax(0,1fr) minmax(0,1fr); }}
  .vpm-vsum .photo {{ grid-column: 1 / -1; aspect-ratio: 21/9; }}
}}
@media (max-width: 640px) {{
  .vpm-vsum {{ grid-template-columns: minmax(0,1fr); }}
  .vpm-vsum h2 {{ font-size: 1.2rem; }}
  /* keep bell + account side by side (breadcrumbs hidden) so the sticky bar stays one row */
  .st-key-vpm_header [data-testid="stHorizontalBlock"] {{ flex-direction: row !important; flex-wrap: nowrap !important; gap: .5rem; }}
  .st-key-vpm_header [data-testid="stColumn"] {{ min-width: 0 !important; width: auto !important; flex: 1 1 0 !important; }}
  .st-key-vpm_header [data-testid="stColumn"]:first-child {{ display: none; }}
}}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; }} }}
</style>
"""


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
