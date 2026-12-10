"""Design system: tokens, global CSS and the Plotly chart theme.

Native widgets are themed through .streamlit/config.toml (same tokens). This
module adds the custom components (cards, badges, header, login, notification
items) and keeps every chart on the same dark template. CSS only targets
our own classes, Streamlit's documented ``st-key-<key>`` classes and stable
``data-testid`` attributes.
"""

from __future__ import annotations

import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

T = {
    "bg": "#090D18", "bg2": "#0F1726", "sidebar": "#0B1220", "card": "#141D2D", "elevated": "#1A2638",
    "border": "#263449", "text": "#F8FAFC", "text2": "#94A3B8", "muted": "#64748B",
    "accent": "#38BDF8", "accent2": "#6366F1", "success": "#22C55E", "warning": "#F59E0B",
    "high": "#FB923C", "critical": "#EF4444", "awaiting": "#64748B",
}

RISK_COLORS = {"HEALTHY": T["success"], "MODERATE": T["warning"], "HIGH": T["high"],
               "CRITICAL": T["critical"], "AWAITING": T["awaiting"], None: T["awaiting"]}
RISK_NAME_COLORS = {"Healthy": T["success"], "Moderate": T["warning"], "High": T["high"],
                    "Critical": T["critical"], "Awaiting data": T["awaiting"]}
HEALTH_COLORS = {"GOOD": T["success"], "FAIR": T["warning"], "POOR": T["high"], "CRITICAL": T["critical"],
                 "UNKNOWN": T["awaiting"]}
CATEGORICAL = [T["accent"], T["accent2"], T["success"], T["warning"], T["critical"], "#A78BFA", "#2DD4BF"]

# ------------------------------------------------------------------ Plotly

pio.templates["vpm_dark"] = go.layout.Template(layout=go.Layout(
    paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
    font={"family": "Inter, system-ui, -apple-system, Segoe UI, sans-serif", "color": "#CBD5E1", "size": 13},
    title={"font": {"color": T["text"], "size": 15}, "x": 0.01, "xanchor": "left"},
    colorway=CATEGORICAL,
    xaxis={"gridcolor": "rgba(38,52,73,.55)", "linecolor": T["border"], "zerolinecolor": T["border"],
           "tickfont": {"color": T["text2"]}, "title": {"font": {"color": T["text2"]}}},
    yaxis={"gridcolor": "rgba(38,52,73,.55)", "linecolor": T["border"], "zerolinecolor": T["border"],
           "tickfont": {"color": T["text2"]}, "title": {"font": {"color": T["text2"]}}},
    legend={"bgcolor": "rgba(0,0,0,0)", "font": {"color": "#CBD5E1"}, "orientation": "h", "y": -0.18},
    hoverlabel={"bgcolor": T["elevated"], "bordercolor": T["border"], "font": {"color": T["text"]}},
    margin={"t": 48, "r": 16, "b": 36, "l": 16},
))
pio.templates.default = "plotly_dark+vpm_dark"


def chart(figure, height: int = 320, key: str | None = None) -> None:
    """Render a Plotly figure with the shared dark template (Streamlit theme off)."""
    figure.update_layout(template="plotly_dark+vpm_dark", height=height)
    st.plotly_chart(figure, theme=None, width="stretch", key=key,
                    config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]})


# ------------------------------------------------------------------ CSS

CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
:root {{
  --bg:{T['bg']}; --bg2:{T['bg2']}; --card:{T['card']}; --elev:{T['elevated']}; --border:{T['border']};
  --text:{T['text']}; --text2:{T['text2']}; --muted:{T['muted']}; --accent:{T['accent']};
  --accent2:{T['accent2']}; --ok:{T['success']}; --warn:{T['warning']}; --high:{T['high']}; --crit:{T['critical']};
}}
html, body, .stApp, .stApp button, .stApp input, .stApp textarea {{
  font-family: Inter, system-ui, -apple-system, "Segoe UI", sans-serif;
}}
.stApp {{
  background: radial-gradient(1200px 600px at 85% -10%, rgba(99,102,241,.10), transparent 60%),
              radial-gradient(900px 500px at -10% 110%, rgba(56,189,248,.07), transparent 60%), var(--bg);
}}
.block-container {{ padding-top: 4.25rem; padding-bottom: 3rem; max-width: 1480px; }}
h1, h2, h3, h4 {{ color: var(--text); letter-spacing: -.02em; }}
h1 {{ font-weight: 800 !important; }}
a {{ color: var(--accent); }}
*:focus-visible {{ outline: 2px solid var(--accent) !important; outline-offset: 2px; }}
hr {{ border-color: var(--border) !important; opacity: .6; }}
[data-testid="stSidebar"] {{ border-right: 1px solid #1E293B; }}
[data-testid="stSidebarNav"] a {{ border-radius: 8px; transition: background .15s ease; }}
[data-testid="stSidebarNav"] a:hover {{ background: rgba(56,189,248,.08); }}
[data-testid="stSidebarNav"] a[aria-current="page"] {{
  background: linear-gradient(90deg, rgba(56,189,248,.18), rgba(99,102,241,.06));
  box-shadow: inset 3px 0 0 var(--accent);
}}
.stButton button, .stFormSubmitButton button, .stDownloadButton button, [data-testid="stPopover"] button {{
  transition: transform .12s ease, box-shadow .15s ease, border-color .15s ease, background .15s ease;
  font-weight: 600;
}}
.stButton button:hover, .stFormSubmitButton button:hover, .stDownloadButton button:hover {{
  transform: translateY(-1px); box-shadow: 0 6px 18px rgba(2,6,23,.45); border-color: var(--accent);
}}
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primaryFormSubmit"] {{
  background: linear-gradient(135deg, #38BDF8, #6366F1); border: 0; color: #04101F;
}}
.stButton button:disabled, .stFormSubmitButton button:disabled {{ opacity: .45; transform: none; box-shadow: none; }}
[class*="st-key-danger"] button {{ border-color: rgba(239,68,68,.55) !important; color: #FCA5A5 !important; }}
[class*="st-key-danger"] button:hover {{ background: rgba(239,68,68,.12) !important; border-color: var(--crit) !important; }}
[data-testid="stForm"] {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.2rem 1.2rem .6rem; }}
[data-testid="stFileUploaderDropzone"] {{
  background: linear-gradient(180deg, rgba(56,189,248,.06), rgba(99,102,241,.04)) !important;
  border: 1.5px dashed rgba(56,189,248,.45) !important; border-radius: 14px !important; padding: 1.4rem !important;
}}
[data-testid="stFileUploaderDropzone"]:hover {{ border-color: var(--accent) !important; }}
[data-testid="stExpander"] details {{ background: var(--card); border-color: var(--border); border-radius: 12px; }}
[data-testid="stDataFrame"] {{ border-radius: 12px; overflow: hidden; }}
[data-testid="stPlotlyChart"] {{ background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 6px 8px; }}
[data-testid="stMetric"] {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ transition: border-color .15s ease; }}

/* ---- components ---- */
.vpm-topbar {{ display:flex; align-items:center; gap:.6rem; min-height:44px; }}
.vpm-crumbs {{ color: var(--muted); font-size:.82rem; letter-spacing:.02em; }}
.vpm-crumbs b {{ color: var(--text); font-weight:600; }}
.vpm-crumbs .sep {{ margin: 0 .4rem; color: #334155; }}
.vpm-pagehead {{ margin: .2rem 0 1.1rem; }}
.vpm-pagehead .eyebrow {{ color: var(--accent); font-size:.74rem; font-weight:700; letter-spacing:.14em; text-transform:uppercase; }}
.vpm-pagehead h1 {{ font-size: 1.85rem; margin: .15rem 0 .2rem; padding: 0; }}
.vpm-pagehead p {{ color: var(--text2); margin: 0; font-size: .95rem; }}
.vpm-section {{ display:flex; align-items:center; gap:.5rem; margin: 1.3rem 0 .6rem; color: var(--text); font-weight:700; font-size:1.02rem; }}
.vpm-section span.hint {{ color: var(--muted); font-weight:500; font-size:.82rem; }}
.vpm-card {{
  background: linear-gradient(180deg, var(--elev), var(--card)); border: 1px solid var(--border);
  border-radius: 14px; padding: 14px 16px; height: 100%; min-height: 104px;
  transition: transform .15s ease, border-color .15s ease, box-shadow .15s ease; position: relative; overflow: hidden;
}}
.vpm-card:hover {{ transform: translateY(-2px); border-color: #34507A; box-shadow: 0 10px 26px rgba(2,6,23,.5); }}
.vpm-card::after {{ content:""; position:absolute; inset:0 0 auto 0; height:2px; background: var(--tone, var(--accent)); opacity:.85; }}
.vpm-card .lbl {{ color: var(--text2); font-size:.74rem; font-weight:600; letter-spacing:.08em; text-transform:uppercase; display:flex; gap:.45rem; align-items:center; }}
.vpm-card .ico {{ width:26px; height:26px; border-radius:8px; display:inline-flex; align-items:center; justify-content:center;
  background: color-mix(in srgb, var(--tone, var(--accent)) 16%, transparent); font-size:.9rem; }}
.vpm-card .v {{ color: var(--text); font-size: 1.7rem; font-weight: 800; margin-top: .35rem; line-height:1.15; word-break: break-word; }}
.vpm-card .note {{ color: var(--muted); font-size: .78rem; margin-top: .2rem; }}
.badge {{ display:inline-flex; align-items:center; gap:.35rem; padding: 3px 11px; border-radius: 999px; font-weight: 700;
  font-size: .8rem; border: 1px solid; letter-spacing:.01em; }}
.risk-healthy  {{ color:#86EFAC; background: rgba(34,197,94,.12);  border-color: rgba(34,197,94,.45); }}
.risk-moderate {{ color:#FCD34D; background: rgba(245,158,11,.12); border-color: rgba(245,158,11,.45); }}
.risk-high     {{ color:#FDBA74; background: rgba(251,146,60,.13); border-color: rgba(251,146,60,.5); }}
.risk-critical {{ color:#FCA5A5; background: rgba(239,68,68,.14);  border-color: rgba(239,68,68,.55); }}
.risk-awaiting {{ color:#CBD5E1; background: rgba(100,116,139,.15); border-color: rgba(100,116,139,.45); }}
.vpm-sub {{ color: var(--text2); font-size: .86rem; }}
.vpm-muted {{ color: var(--muted); font-size: .8rem; }}
.vpm-panel {{ background: var(--card); border:1px solid var(--border); border-radius:14px; padding: 16px 18px; }}
.vpm-kv {{ display:grid; grid-template-columns: max-content 1fr; gap: .35rem 1rem; font-size:.9rem; }}
.vpm-kv dt {{ color: var(--muted); }} .vpm-kv dd {{ margin:0; color: var(--text); font-weight:500; }}
.vpm-bar {{ height: 8px; border-radius: 99px; background: #1E293B; overflow:hidden; margin-top:.4rem; }}
.vpm-bar > i {{ display:block; height:100%; border-radius:99px; background: var(--tone, var(--accent)); }}
.vpm-empty {{ text-align:center; padding: 2.2rem 1rem; border:1px dashed var(--border); border-radius:14px; background: rgba(20,29,45,.5); }}
.vpm-empty .i {{ font-size: 2rem; }} .vpm-empty h4 {{ margin:.4rem 0 .2rem; }} .vpm-empty p {{ color: var(--text2); margin:0; }}
.vpm-note {{ border-left: 3px solid var(--tone, var(--accent)); background: var(--card); border-radius: 10px;
  padding: 10px 14px; margin-bottom: .55rem; border-top:1px solid var(--border); border-right:1px solid var(--border); border-bottom:1px solid var(--border); }}
.vpm-note.unread {{ background: linear-gradient(90deg, color-mix(in srgb, var(--tone) 10%, var(--card)), var(--card)); }}
.vpm-note .t {{ font-weight:700; color: var(--text); }} .vpm-note .m {{ color: var(--text2); font-size:.88rem; margin-top:.15rem; }}
.vpm-note .meta {{ color: var(--muted); font-size:.76rem; margin-top:.3rem; }}
.vpm-dot {{ display:inline-block; width:8px; height:8px; border-radius:50%; background: var(--accent); margin-right:.3rem; }}
.future {{ border:1px dashed #475569; border-radius:12px; padding:14px 16px; background: rgba(15,23,38,.7); color: var(--text2); }}
.vpm-brand {{ display:flex; align-items:center; gap:.65rem; }}
.vpm-brand .logo {{ width:38px; height:38px; border-radius:11px; display:flex; align-items:center; justify-content:center;
  background: linear-gradient(135deg, #38BDF8, #6366F1); color:#04101F; font-weight:900; font-size:1.05rem; box-shadow: 0 6px 18px rgba(56,189,248,.25); }}
.vpm-brand .name {{ font-weight:800; color: var(--text); line-height:1.1; }}
.vpm-brand .tag {{ color: var(--text2); font-size:.74rem; letter-spacing:.06em; }}
.vpm-profile {{ background: var(--card); border:1px solid var(--border); border-radius:12px; padding:10px 12px; margin-top:.4rem; }}
.vpm-avatar {{ width:32px; height:32px; border-radius:50%; display:inline-flex; align-items:center; justify-content:center;
  background: linear-gradient(135deg,#1E3A5F,#312E81); color:#E0F2FE; font-weight:700; font-size:.85rem; margin-right:.55rem; }}
.vpm-role {{ display:inline-block; font-size:.7rem; font-weight:700; letter-spacing:.06em; text-transform:uppercase;
  color: var(--accent); background: rgba(56,189,248,.10); border:1px solid rgba(56,189,248,.35); border-radius:999px; padding:1px 8px; }}

/* ---- login ---- */
.vpm-hero {{ padding: 2.4rem 2rem; border-radius: 22px; min-height: 520px; position: relative; overflow:hidden;
  background: radial-gradient(500px 300px at 20% 10%, rgba(56,189,248,.22), transparent 70%),
              radial-gradient(500px 320px at 90% 90%, rgba(99,102,241,.28), transparent 70%), #0B1220;
  border: 1px solid var(--border); }}
.vpm-hero h1 {{ font-size: 2.4rem; line-height:1.1; margin: 1.6rem 0 .4rem; }}
.vpm-hero .tagline {{ font-size: 1.15rem; font-weight:700; background: linear-gradient(90deg,#38BDF8,#A5B4FC);
  -webkit-background-clip:text; background-clip:text; color: transparent; }}
.vpm-hero p {{ color: var(--text2); max-width: 30rem; }}
.vpm-hero ul {{ list-style:none; padding:0; margin: 1.6rem 0 0; }}
.vpm-hero li {{ color: #CBD5E1; margin: .55rem 0; display:flex; gap:.6rem; align-items:flex-start; }}
.vpm-hero li b {{ color: var(--text); }}
.vpm-hero .chip {{ display:inline-block; margin: 1.4rem .4rem 0 0; padding: 4px 10px; border-radius:999px; font-size:.78rem;
  color:#BAE6FD; background: rgba(56,189,248,.08); border:1px solid rgba(56,189,248,.3); }}
.vpm-authhead h2 {{ margin-bottom: .1rem; }} .vpm-authhead p {{ color: var(--text2); margin-top:0; }}

/* ---- responsive ---- */
@media (max-width: 900px) {{
  .block-container {{ padding-left: 1rem; padding-right: 1rem; }}
  .vpm-pagehead h1 {{ font-size: 1.45rem; }}
  .vpm-card .v {{ font-size: 1.35rem; }}
  .vpm-hero {{ min-height: auto; padding: 1.6rem 1.3rem; }}
  .vpm-hero h1 {{ font-size: 1.7rem; }}
}}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; }} }}
</style>
"""


def inject() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
