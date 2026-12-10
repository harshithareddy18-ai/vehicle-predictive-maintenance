
import sys
from pathlib import Path
from datetime import datetime

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from sqlalchemy import text
from pymongo import DESCENDING
from pymongo.errors import PyMongoError


# ============================================================
# PROJECT PATHS AND DATABASE CONNECTIONS
# ============================================================

ROOT_DIR = Path(__file__).resolve().parent.parent

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.config import ConfigurationError

# Each database is imported independently so a missing configuration for one
# of them shows an error state instead of crashing the whole dashboard.
try:
    from backend.database.postgresql import engine, describe_db_error
    POSTGRES_CONFIG_ERROR = None
except ConfigurationError as config_error:
    engine = None
    POSTGRES_CONFIG_ERROR = str(config_error)

    def describe_db_error(error):
        return type(error).__name__

try:
    from backend.database.mongodb import db
    MONGO_CONFIG_ERROR = None
except ConfigurationError as config_error:
    db = None
    MONGO_CONFIG_ERROR = str(config_error)

UNAVAILABLE = "UNAVAILABLE"

# Names of data sources whose last query failed during this script run.
FAILED_SOURCES = set()


# ============================================================
# PAGE CONFIGURATION
# ============================================================

st.set_page_config(
    page_title="Fleet Intelligence | Predictive Maintenance",
    page_icon="◆",
    layout="wide",
    initial_sidebar_state="expanded"
)

# This page reads the databases directly, so it is restricted to a signed-in
# Admin of the main dashboard (dashboard/app.py). Session state lives on the
# server and cannot be set by the browser.
_signed_in = st.session_state.get("vpm_user") or {}
if _signed_in.get("role") != "ADMIN":
    st.error("Classic Analytics is available to administrators only. "
             "Sign in through the main dashboard: `streamlit run dashboard/app.py`.")
    st.stop()


# ============================================================
# INDUSTRIAL COMMAND CENTER STYLING
# ============================================================

st.markdown("""
<style>

    @import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=Inter:wght@400;500;600;700;800&display=swap');

    html, body, [class*="css"] {
        font-family: 'Inter', sans-serif;
    }

    .stApp {
        background: #090D18;
        color: #F8FAFC;
    }

    [data-testid="stSidebar"] {
        background: #0B1220;
        border-right: 1px solid #263449;
    }

    [data-testid="stSidebar"] * {
        color: #CBD5E1;
    }

    .block-container {
        padding-top: 4.25rem;
        padding-bottom: 3rem;
        max-width: 1600px;
    }

    h1, h2, h3, h4 {
        color: #F8FAFC !important;
        font-weight: 700 !important;
        letter-spacing: -0.5px;
    }

    .eyebrow {
        color: #38BDF8;
        font-family: 'IBM Plex Mono', monospace;
        font-size: 11px;
        font-weight: 600;
        letter-spacing: 2px;
        text-transform: uppercase;
        margin-bottom: 12px;
    }

    .page-subtitle {
        color: #94A3B8;
        font-size: 13px;
        margin-top: -8px;
        margin-bottom: 25px;
    }

    .section-label {
        color: #94A3B8;
        font-family: 'IBM Plex Mono', monospace;
        font-size: 11px;
        letter-spacing: 1.8px;
        font-weight: 600;
        margin-top: 18px;
        margin-bottom: 14px;
    }

    .metric-card {
        background: linear-gradient(180deg, #1A2638, #141D2D);
        border-radius: 14px;
        border: 1px solid #263449;
        padding: 20px;
        min-height: 125px;
        margin-bottom: 12px;
    }

    .metric-label {
        color: #94A3B8;
        font-family: 'IBM Plex Mono', monospace;
        font-size: 10px;
        letter-spacing: 1.3px;
        text-transform: uppercase;
        font-weight: 600;
    }

    .metric-value {
        color: #F8FAFC;
        font-size: 30px;
        font-weight: 700;
        margin-top: 12px;
        line-height: 1.1;
    }

    .metric-note {
        color: #64748B;
        font-size: 11px;
        margin-top: 9px;
    }

    .panel {
        background: #141D2D;
        border-radius: 14px;
        border: 1px solid #263449;
        padding: 18px;
        margin-bottom: 15px;
    }

    .status-good {
        color: #22C55E;
        font-weight: 700;
    }

    .status-warning {
        color: #F59E0B;
        font-weight: 700;
    }

    .status-danger {
        color: #EF4444;
        font-weight: 700;
    }

    .system-name {
        font-family: 'IBM Plex Mono', monospace;
        font-size: 11px;
        color: #94A3B8;
        letter-spacing: 1px;
    }

    .system-value {
        font-size: 17px;
        font-weight: 700;
        margin-top: 9px;
    }

    div[data-testid="stDataFrame"] {
        border: 1px solid #263449;
    }

    div[data-testid="stMetric"] {
        background: #141D2D;
        border: 1px solid #263449;
        padding: 15px;
    }

    .stButton button {
        background: #1A2638;
        color: #F8FAFC;
        border: 1px solid #263449;
        border-radius: 3px;
    }

    .stButton button:hover {
        background: #22314A;
        border-color: #38BDF8;
        color: white;
    }


    hr {
        border-color: #263449;
    }

    .sidebar-brand {
        font-family: 'IBM Plex Mono', monospace;
        font-size: 11px;
        color: #94A3B8;
        letter-spacing: 2px;
        margin-bottom: 12px;
    }

    .sidebar-title {
        font-size: 20px;
        font-weight: 800;
        color: #F8FAFC;
        margin-bottom: 25px;
    }

    .sidebar-footer {
        border-top: 1px solid #263449;
        margin-top: 35px;
        padding-top: 20px;
        color: #64748B;
        font-size: 11px;
        line-height: 1.8;
    }

</style>
""", unsafe_allow_html=True)


# ============================================================
# DATABASE HELPER FUNCTIONS
# ============================================================

def run_query(query, params=None, source=None):
    """Execute a PostgreSQL query and return a DataFrame.

    On failure an empty DataFrame is returned, the error is shown once, and
    `source` is added to FAILED_SOURCES so callers can show an unavailable
    state instead of a misleading zero.
    """
    if engine is None:
        FAILED_SOURCES.add(source or "postgres")
        return pd.DataFrame()
    try:
        with engine.connect() as connection:
            return pd.read_sql_query(
                text(query),
                connection,
                params=params or {}
            )
    except Exception as error:
        FAILED_SOURCES.add(source or "postgres")
        st.error(
            f"PostgreSQL query failed ({source or 'query'}): "
            f"{describe_db_error(error)}"
        )
        return pd.DataFrame()


def run_scalar(query):
    """Return one value from PostgreSQL, or None if the query fails."""
    if engine is None:
        return None
    try:
        with engine.connect() as connection:
            result = connection.execute(text(query))
            return result.scalar()
    except Exception:
        return None


def metric_value(source, value):
    """Show UNAVAILABLE instead of a misleading value when `source` failed."""
    return UNAVAILABLE if source in FAILED_SOURCES else value


def show_empty(source, message, level="info"):
    """Explain an empty table: 'no records' vs. 'data could not be read'."""
    if source in FAILED_SOURCES:
        st.warning(
            f"Data unavailable: the {source} data could not be read from "
            "PostgreSQL. This does not mean there are no records."
        )
    elif level == "warning":
        st.warning(message)
    else:
        st.info(message)


def get_mongo_telemetry(vehicle_id=None, limit=100):
    """Retrieve telemetry records from MongoDB (None if MongoDB failed)."""
    if db is None:
        return None
    try:
        collection = db["telemetry_records"]

        query = {}
        if vehicle_id:
            query["vehicle_id"] = vehicle_id

        records = list(
            collection.find(query)
            .sort("timestamp", DESCENDING)
            .limit(limit)
        )

        return pd.DataFrame(records)

    except PyMongoError:
        return None


def get_prediction_events(vehicle_id=None, limit=50):
    """Retrieve prediction events from MongoDB."""
    if db is None:
        return pd.DataFrame()
    try:
        collection = db["prediction_events"]

        query = {}
        if vehicle_id:
            query["vehicle_id"] = vehicle_id

        records = list(
            collection.find(query)
            .sort("prediction_timestamp", DESCENDING)
            .limit(limit)
        )

        return pd.DataFrame(records)

    except PyMongoError:
        return pd.DataFrame()


def format_percentage(value):
    if isinstance(value, str) and value == UNAVAILABLE:
        return UNAVAILABLE
    try:
        return f"{float(value) * 100:.1f}%"
    except (TypeError, ValueError):
        return "N/A"


def metric_card(label, value, note=""):
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">{label}</div>
            <div class="metric-value">{value}</div>
            <div class="metric-note">{note}</div>
        </div>
        """,
        unsafe_allow_html=True
    )


def section_heading(title, subtitle=None):
    st.markdown(f"### {title}")
    if subtitle:
        st.caption(subtitle)


def page_heading(eyebrow, title, subtitle):
    st.markdown(
        f"""
        <div class="eyebrow">{eyebrow}</div>
        <h1>{title}</h1>
        <div class="page-subtitle">{subtitle}</div>
        """,
        unsafe_allow_html=True
    )


# ============================================================
# DATABASE STATUS
# ============================================================

def check_postgres():
    if engine is None:
        return False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def check_mongodb():
    if db is None:
        return False
    try:
        db.command("ping")
        return True
    except Exception:
        return False


# ============================================================
# DATA RETRIEVAL
# ============================================================

def get_fleet():
    return run_query("""
        SELECT
            v.vehicle_id,
            v.source_vehicle_id,
            v.registration_no,
            v.make,
            v.model_name,
            v.manufacturing_year,
            vt.name AS vehicle_category,
            COUNT(c.component_id) AS component_count
        FROM vehicle v
        JOIN vehicle_type vt
            ON v.vehicle_type_id = vt.vehicle_type_id
        LEFT JOIN component c
            ON c.vehicle_id = v.vehicle_id
        GROUP BY
            v.vehicle_id,
            v.source_vehicle_id,
            v.registration_no,
            v.make,
            v.model_name,
            v.manufacturing_year,
            vt.name
        ORDER BY v.registration_no
    """, source="fleet")


def get_predictions():
    return run_query("""
        SELECT
            p.prediction_id,
            v.source_vehicle_id AS vehicle_id,
            v.registration_no,
            m.model_name,
            p.predicted_failure,
            p.risk_score,
            p.confidence,
            p.rul_estimate,
            p.predicted_at
        FROM prediction p
        JOIN vehicle v
            ON p.vehicle_id = v.vehicle_id
        JOIN ml_model m
            ON p.model_id = m.model_id
        ORDER BY p.predicted_at DESC
    """, source="predictions")


def get_components(source_vehicle_id):
    return run_query("""
        SELECT
            c.component_id,
            c.source_component_id,
            c.component_name,
            c.status,
            c.installation_date
        FROM component c
        JOIN vehicle v
            ON c.vehicle_id = v.vehicle_id
        WHERE v.source_vehicle_id = :vehicle_id
        ORDER BY c.component_id
    """, {"vehicle_id": source_vehicle_id}, source="components")


def get_maintenance_records():
    return run_query("""
        SELECT
            mr.maintenance_id,
            v.source_vehicle_id AS vehicle_id,
            v.registration_no,
            c.component_name,
            mr.maintenance_date,
            mr.maintenance_type,
            mr.description,
            mr.status
        FROM maintenance_record mr
        JOIN vehicle v
            ON mr.vehicle_id = v.vehicle_id
        JOIN component c
            ON mr.component_id = c.component_id
        ORDER BY mr.maintenance_date DESC
    """, source="maintenance")


def get_failure_records():
    return run_query("""
        SELECT
            fr.failure_id,
            v.source_vehicle_id AS vehicle_id,
            v.registration_no,
            c.component_name,
            fr.failure_timestamp,
            fr.failure_type,
            fr.source,
            fr.severity
        FROM failure_record fr
        JOIN vehicle v
            ON fr.vehicle_id = v.vehicle_id
        JOIN component c
            ON fr.component_id = c.component_id
        ORDER BY fr.failure_timestamp DESC
    """, source="failures")


def get_models():
    return run_query("""
        SELECT
            m.model_id,
            m.model_name,
            m.version,
            m.model_type,
            m.created_at,
            d.name AS dataset_name,
            d.source AS dataset_source
        FROM ml_model m
        JOIN dataset d
            ON m.dataset_id = d.dataset_id
        ORDER BY m.model_id
    """, source="models")


# ============================================================
# SIDEBAR NAVIGATION
# ============================================================

with st.sidebar:

    st.markdown(
        '<div class="sidebar-brand">FLEET INTELLIGENCE</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<div class="sidebar-title">◆ OPERATIONS</div>',
        unsafe_allow_html=True
    )

    st.divider()

    st.markdown("**NAVIGATION**")

    page = st.radio(
        "Navigation",
        [
            "Operations Overview",
            "Fleet Registry",
            "Vehicle Diagnostics",
            "Failure Intelligence",
            "Maintenance Control",
            "Model Analytics"
        ],
        label_visibility="collapsed"
    )

    st.divider()

    postgres_ok = check_postgres()
    mongo_ok = check_mongodb()

    st.markdown(
        '<div class="section-label">SYSTEM STATUS</div>',
        unsafe_allow_html=True
    )

    if postgres_ok:
        st.markdown(
            '<span class="status-good">● POSTGRESQL CONNECTED</span>',
            unsafe_allow_html=True
        )
    else:
        st.markdown(
            '<span class="status-danger">● POSTGRESQL OFFLINE</span>',
            unsafe_allow_html=True
        )

    if mongo_ok:
        st.markdown(
            '<span class="status-good">● MONGODB CONNECTED</span>',
            unsafe_allow_html=True
        )
    else:
        st.markdown(
            '<span class="status-danger">● MONGODB OFFLINE</span>',
            unsafe_allow_html=True
        )

    if POSTGRES_CONFIG_ERROR:
        st.caption(f"PostgreSQL config: {POSTGRES_CONFIG_ERROR}")

    if MONGO_CONFIG_ERROR:
        st.caption(f"MongoDB config: {MONGO_CONFIG_ERROR}")

    st.markdown(
        """
        <div class="sidebar-footer">
            PREDICTIVE MAINTENANCE PLATFORM<br>
            VERSION 1.0.0<br>
            <br>
            DATABASE: POSTGRESQL + MONGODB<br>
            ANALYTICS: MACHINE LEARNING
        </div>
        """,
        unsafe_allow_html=True
    )


# ============================================================
# LOAD COMMON DATA
# ============================================================

POSTGRES_SOURCES = ["fleet", "predictions", "maintenance", "failures", "models", "components"]

if postgres_ok:
    fleet = get_fleet()
    predictions = get_predictions()
    maintenance = get_maintenance_records()
    failures = get_failure_records()
    models = get_models()
else:
    # Show one clear message instead of one error per query.
    FAILED_SOURCES.update(POSTGRES_SOURCES)
    fleet = predictions = maintenance = failures = models = pd.DataFrame()
    st.error(
        "PostgreSQL is unavailable, so fleet, prediction, maintenance and "
        "model data cannot be shown. Values marked UNAVAILABLE are not zero; "
        "they could not be read. Start the database with `docker compose up -d` "
        "and press ↻ Refresh."
        + (f" Configuration problem: {POSTGRES_CONFIG_ERROR}" if POSTGRES_CONFIG_ERROR else "")
    )

if not mongo_ok:
    st.warning(
        "MongoDB is unavailable: sensor telemetry and prediction event logs "
        "cannot be shown."
        + (f" Configuration problem: {MONGO_CONFIG_ERROR}" if MONGO_CONFIG_ERROR else "")
    )

if not predictions.empty:
    average_risk = predictions["risk_score"].mean()
    predicted_failures = predictions[
        predictions["predicted_failure"].astype(str).str.upper().isin(
            ["1", "TRUE", "FAILURE PREDICTED", "YES"]
        )
    ].shape[0]
else:
    average_risk = None  # shown as N/A: no predictions recorded yet
    predicted_failures = 0

# Counts become UNAVAILABLE (not 0) when their query failed.
total_vehicles = metric_value("fleet", len(fleet))
total_predictions = metric_value("predictions", len(predictions))
total_failures = metric_value("failures", len(failures))
total_maintenance = metric_value("maintenance", len(maintenance))
predicted_failures = metric_value("predictions", predicted_failures)
average_risk = metric_value("predictions", average_risk)


# ============================================================
# 1. OPERATIONS OVERVIEW
# ============================================================

if page == "Operations Overview":

    page_heading(
        "FLEET MANAGEMENT / COMMAND CENTER",
        "Operations Overview",
        "Fleet health, predictive intelligence and maintenance monitoring"
    )

    if st.button("↻ Refresh data"):
        st.cache_data.clear()
        st.rerun()

    st.divider()

    st.markdown(
        '<div class="section-label">FLEET PERFORMANCE INDICATORS</div>',
        unsafe_allow_html=True
    )

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        metric_card(
            "Registered Vehicles",
            total_vehicles,
            "Across all vehicle domains"
        )

    with c2:
        metric_card(
            "Predictions Generated",
            total_predictions,
            "Stored prediction records"
        )

    with c3:
        metric_card(
            "Failures Predicted",
            predicted_failures,
            "Predictions classified as failure"
        )

    with c4:
        metric_card(
            "Average Risk Score",
            format_percentage(average_risk),
            "Across recorded predictions"
        )

    st.markdown("---")

    left, right = st.columns([1.6, 1])

    with left:

        section_heading("Prediction activity")

        if not predictions.empty:

            activity = predictions.copy()

            activity["predicted_at"] = pd.to_datetime(
                activity["predicted_at"]
            )

            activity = (
                activity.groupby(
                    activity["predicted_at"].dt.floor("D")
                )
                .size()
                .reset_index(name="Predictions")
            )

            activity.columns = ["Date", "Predictions"]

            fig = px.line(
                activity,
                x="Date",
                y="Predictions",
                markers=True
            )

            fig.update_traces(
                line=dict(color="#38BDF8", width=3),
                marker=dict(size=7)
            )

            fig.update_layout(
                height=320,
                paper_bgcolor="#141D2D",
                plot_bgcolor="#141D2D",
                font_color="#CBD5E1",
                margin=dict(l=10, r=10, t=20, b=10),
                xaxis=dict(showgrid=False),
                yaxis=dict(gridcolor="#263449")
            )

            st.plotly_chart(fig, use_container_width=True)

        else:
            show_empty("predictions", "No prediction activity has been recorded yet.")

    with right:

        section_heading("Data infrastructure")

        def status_badge(ok):
            if ok:
                return '<span class="status-good">● Connected</span>'
            return '<span class="status-danger">● Offline</span>'

        st.markdown(
            f"""
            <div class="panel">
                <div class="system-name">POSTGRESQL</div>
                <div class="system-value">
                    {status_badge(postgres_ok)}
                </div>
                <div class="metric-note">
                    Fleet and prediction records
                </div>
            </div>

            <div class="panel">
                <div class="system-name">MONGODB</div>
                <div class="system-value">
                    {status_badge(mongo_ok)}
                </div>
                <div class="metric-note">
                    Telemetry and prediction event storage
                </div>
            </div>
            """,
            unsafe_allow_html=True
        )

        telemetry_count = None

        if mongo_ok:
            try:
                telemetry_count = db["telemetry_records"].count_documents({})
            except PyMongoError:
                telemetry_count = None

        st.metric(
            "Telemetry records",
            f"{telemetry_count:,}" if telemetry_count is not None else UNAVAILABLE
        )

    st.markdown("---")

    section_heading("Recent prediction records")

    if not predictions.empty:

        display = predictions.head(10).copy()

        display["risk_score"] = display["risk_score"].apply(
            format_percentage
        )

        st.dataframe(
            display,
            use_container_width=True,
            hide_index=True
        )

    else:
        show_empty("predictions", "No prediction records available.")


# ============================================================
# 2. FLEET REGISTRY
# ============================================================

elif page == "Fleet Registry":

    page_heading(
        "ASSET MANAGEMENT / REGISTERED FLEET",
        "Fleet Registry",
        "Vehicle inventory, classification and asset information"
    )

    if fleet.empty:
        show_empty("fleet", "No vehicle records found in PostgreSQL.", "warning")

    else:

        f1, f2, f3 = st.columns([1, 1, 2])

        categories = ["All"] + sorted(
            fleet["vehicle_category"].dropna().unique().tolist()
        )

        years = ["All"] + sorted(
            fleet["manufacturing_year"]
            .dropna()
            .astype(int)
            .unique()
            .tolist(),
            reverse=True
        )

        with f1:
            selected_category = st.selectbox(
                "Vehicle category",
                categories
            )

        with f2:
            selected_year = st.selectbox(
                "Manufacturing year",
                years
            )

        with f3:
            search_text = st.text_input(
                "Search registration / manufacturer",
                placeholder="Enter registration number or make..."
            )

        filtered = fleet.copy()

        if selected_category != "All":
            filtered = filtered[
                filtered["vehicle_category"] == selected_category
            ]

        if selected_year != "All":
            filtered = filtered[
                filtered["manufacturing_year"] == selected_year
            ]

        if search_text:
            mask = (
                filtered["registration_no"].astype(str).str.contains(
                    search_text, case=False, na=False
                )
                |
                filtered["make"].astype(str).str.contains(
                    search_text, case=False, na=False
                )
                |
                filtered["model_name"].astype(str).str.contains(
                    search_text, case=False, na=False
                )
            )

            filtered = filtered[mask]

        st.markdown(
            '<div class="section-label">ASSET DISTRIBUTION</div>',
            unsafe_allow_html=True
        )

        counts = fleet["vehicle_category"].value_counts()

        aircraft_count = int(
            counts.get("Aircraft", 0)
        )

        truck_count = int(
            counts.get("Truck", 0)
        )

        ev_count = int(
            counts.get("EV", 0)
        )

        if ev_count == 0:
            ev_count = int(counts.get("Electric Vehicle", 0))

        c1, c2, c3, c4 = st.columns(4)

        with c1:
            metric_card("Total Assets", len(filtered), "Filtered inventory")

        with c2:
            metric_card("Aircraft", aircraft_count, "Registered aircraft")

        with c3:
            metric_card("Trucks", truck_count, "Registered trucks")

        with c4:
            metric_card("Electric Vehicles", ev_count, "Registered EVs")

        st.markdown("---")

        section_heading("Asset inventory")

        inventory_columns = [
            "registration_no",
            "vehicle_category",
            "make",
            "model_name",
            "manufacturing_year",
            "component_count"
        ]

        inventory = filtered[inventory_columns].copy()

        inventory.columns = [
            "Registration",
            "Category",
            "Manufacturer",
            "Model",
            "Year",
            "Components"
        ]

        st.dataframe(
            inventory,
            use_container_width=True,
            hide_index=True
        )

        st.caption(
            f"Showing {len(filtered)} of {len(fleet)} registered vehicles."
        )


# ============================================================
# 3. VEHICLE DIAGNOSTICS
# ============================================================

elif page == "Vehicle Diagnostics":

    page_heading(
        "ASSET INTELLIGENCE / CONDITION MONITORING",
        "Vehicle Diagnostics",
        "Sensor telemetry, component condition and predictive failure assessment"
    )

    if fleet.empty:
        show_empty("fleet", "No registered vehicles found.", "warning")
        st.stop()

    vehicle_options = fleet["source_vehicle_id"].dropna().tolist()

    if not vehicle_options:
        st.warning("Vehicle source IDs are missing.")
        st.stop()

    selected_vehicle = st.selectbox(
        "Select vehicle",
        vehicle_options
    )

    selected_row = fleet[
        fleet["source_vehicle_id"] == selected_vehicle
    ].iloc[0]

    st.markdown("---")

    section_heading("Asset information")

    a1, a2, a3, a4 = st.columns(4)

    with a1:
        metric_card(
            "Registration",
            selected_row["registration_no"],
            "Asset registration"
        )

    with a2:
        metric_card(
            "Category",
            selected_row["vehicle_category"],
            "Vehicle domain"
        )

    with a3:
        metric_card(
            "Manufacturer",
            selected_row["make"] or "N/A",
            "Asset manufacturer"
        )

    with a4:
        metric_card(
            "Model",
            selected_row["model_name"] or "N/A",
            "Vehicle model"
        )

    st.markdown("---")

    section_heading("Component inventory")

    components = get_components(selected_vehicle)

    if not components.empty:

        component_display = components[
            [
                "source_component_id",
                "component_name",
                "status",
                "installation_date"
            ]
        ].copy()

        component_display.columns = [
            "Component ID",
            "Component",
            "Status",
            "Installation date"
        ]

        st.dataframe(
            component_display,
            use_container_width=True,
            hide_index=True
        )

    else:
        show_empty("components", "No component records found for this vehicle.")

    st.markdown("---")

    section_heading("Sensor telemetry")

    telemetry = get_mongo_telemetry(
        selected_vehicle,
        limit=1
    )

    sensor_values = {}

    if telemetry is None:
        st.warning(
            "Telemetry unavailable: MongoDB could not be queried. "
            "This does not mean the vehicle has no telemetry."
        )

    elif not telemetry.empty:

        record = telemetry.iloc[0].to_dict()

        sensor_values = record.get("sensor_data", {})

        if not isinstance(sensor_values, dict):
            sensor_values = {}

    else:
        st.warning(
            "No telemetry record found for this vehicle in MongoDB."
        )

    if sensor_values:

        sensor_items = list(sensor_values.items())

        for start in range(0, len(sensor_items), 3):

            row_items = sensor_items[start:start + 3]
            cols = st.columns(3)

            for col, (name, value) in zip(cols, row_items):

                with col:
                    metric_card(
                        name.replace("_", " ").upper(),
                        f"{value}",
                        "Latest recorded sensor reading"
                    )

        st.caption(
            "Readings are retrieved from stored MongoDB telemetry."
        )

    st.markdown("---")

    section_heading("Predictive failure assessment")

    if "vehicle_id" in predictions.columns:
        vehicle_predictions = predictions[
            predictions["vehicle_id"] == selected_vehicle
        ].copy()
    else:
        vehicle_predictions = pd.DataFrame()

    if not vehicle_predictions.empty:

        latest = vehicle_predictions.iloc[0]

        risk = float(latest["risk_score"])
        confidence = latest["confidence"]

        risk_col, conf_col, model_col = st.columns(3)

        with risk_col:
            metric_card(
                "Failure Risk Score",
                format_percentage(risk),
                str(latest["predicted_failure"])
            )

        with conf_col:
            metric_card(
                "Model Confidence",
                format_percentage(confidence),
                "Recorded confidence value"
            )

        with model_col:
            metric_card(
                "Model Used",
                latest["model_name"],
                "Registered ML model"
            )

        fig = go.Figure(
            go.Indicator(
                mode="gauge+number",
                value=risk * 100,
                number={"suffix": "%"},
                title={"text": "Predicted failure probability"},
                gauge={
                    "axis": {"range": [0, 100]},
                    "bar": {"color": "#38BDF8"},
                    "steps": [
                        {"range": [0, 40], "color": "#214a3c"},
                        {"range": [40, 70], "color": "#51452c"},
                        {"range": [70, 100], "color": "#512c2c"}
                    ],
                    "threshold": {
                        "line": {"color": "#EF4444", "width": 4},
                        "thickness": 0.75,
                        "value": 70
                    }
                }
            )
        )

        fig.update_layout(
            height=330,
            paper_bgcolor="#090D18",
            font_color="#F8FAFC",
            margin=dict(l=35, r=35, t=50, b=10)
        )

        st.plotly_chart(fig, use_container_width=True)

        st.caption(
            f"Model: {latest['model_name']} | "
            f"Prediction recorded: {latest['predicted_at']}"
        )

        if risk >= 0.70:
            st.error(
                "High risk: Prioritise component inspection and maintenance."
            )
        elif risk >= 0.40:
            st.warning(
                "Elevated risk: Review sensor readings and schedule inspection."
            )
        else:
            st.success(
                "Low predicted risk: Continue routine condition monitoring."
            )

        st.markdown("#### Prediction history")

        history = vehicle_predictions[
            [
                "prediction_id",
                "model_name",
                "predicted_failure",
                "risk_score",
                "confidence",
                "predicted_at"
            ]
        ].copy()

        history["risk_score"] = history["risk_score"].apply(
            format_percentage
        )

        st.dataframe(
            history,
            use_container_width=True,
            hide_index=True
        )

    else:
        st.info(
            "No PostgreSQL prediction records exist for this vehicle yet."
        )


# ============================================================
# 4. FAILURE INTELLIGENCE
# ============================================================

elif page == "Failure Intelligence":

    page_heading(
        "RELIABILITY ENGINEERING / FAILURE ANALYSIS",
        "Failure Intelligence",
        "Historical failures, severity distribution and predictive risk monitoring"
    )

    c1, c2, c3, c4 = st.columns(4)

    with c1:
        metric_card(
            "Recorded Failures",
            total_failures,
            "Historical failure records"
        )

    with c2:
        unique_vehicles = (
            failures["vehicle_id"].nunique()
            if not failures.empty else 0
        )

        metric_card(
            "Affected Vehicles",
            metric_value("failures", unique_vehicles),
            "Vehicles with recorded failures"
        )

    with c3:
        metric_card(
            "Predicted Failures",
            predicted_failures,
            "From ML prediction records"
        )

    with c4:
        high_risk = (
            predictions[predictions["risk_score"] >= 0.70].shape[0]
            if not predictions.empty else 0
        )

        metric_card(
            "High Risk Predictions",
            metric_value("predictions", high_risk),
            "Risk score at least 70%"
        )

    st.markdown("---")

    left, right = st.columns(2)

    with left:

        section_heading("Failure categories")

        if not failures.empty:

            if failures["failure_type"].notna().any():

                failure_types = (
                    failures["failure_type"]
                    .fillna("Unspecified")
                    .value_counts()
                    .reset_index()
                )

                failure_types.columns = [
                    "Failure Type",
                    "Count"
                ]

                fig = px.bar(
                    failure_types,
                    x="Failure Type",
                    y="Count"
                )

                fig.update_traces(marker_color="#38BDF8")

                fig.update_layout(
                    height=330,
                    paper_bgcolor="#141D2D",
                    plot_bgcolor="#141D2D",
                    font_color="#CBD5E1",
                    margin=dict(l=10, r=10, t=20, b=10),
                    xaxis=dict(showgrid=False),
                    yaxis=dict(gridcolor="#263449")
                )

                st.plotly_chart(fig, use_container_width=True)

            else:
                st.info("Failure type information is not available.")

        else:
            show_empty("failures", "No historical failure records available.")

    with right:

        section_heading("Severity distribution")

        if not failures.empty and failures["severity"].notna().any():

            severity = (
                failures["severity"]
                .fillna("Unspecified")
                .value_counts()
                .reset_index()
            )

            severity.columns = ["Severity", "Count"]

            fig = px.pie(
                severity,
                names="Severity",
                values="Count",
                hole=0.55
            )

            fig.update_layout(
                height=330,
                paper_bgcolor="#141D2D",
                font_color="#CBD5E1",
                margin=dict(l=10, r=10, t=20, b=10)
            )

            st.plotly_chart(fig, use_container_width=True)

        else:
            st.info("Severity information is not available.")

    st.markdown("---")

    section_heading("Historical failure register")

    if not failures.empty:

        st.dataframe(
            failures,
            use_container_width=True,
            hide_index=True
        )

    else:
        show_empty("failures", "No failure records have been registered.")


# ============================================================
# 5. MAINTENANCE CONTROL
# ============================================================

elif page == "Maintenance Control":

    page_heading(
        "SERVICE OPERATIONS / MAINTENANCE MANAGEMENT",
        "Maintenance Control",
        "Maintenance history, component service records and fleet upkeep"
    )

    c1, c2, c3 = st.columns(3)

    completed = 0
    pending = 0

    if not maintenance.empty and "status" in maintenance.columns:

        statuses = maintenance["status"].fillna("").str.lower()

        completed = statuses.isin(
            ["completed", "complete", "closed"]
        ).sum()

        pending = len(maintenance) - completed

    with c1:
        metric_card(
            "Maintenance Records",
            total_maintenance,
            "Total registered maintenance events"
        )

    with c2:
        metric_card(
            "Completed",
            metric_value("maintenance", completed),
            "Completed maintenance records"
        )

    with c3:
        metric_card(
            "Pending / Other",
            metric_value("maintenance", pending),
            "Records not marked completed"
        )

    st.markdown("---")

    section_heading("Maintenance activity")

    if not maintenance.empty:

        maintenance["maintenance_date"] = pd.to_datetime(
            maintenance["maintenance_date"],
            errors="coerce"
        )

        activity = (
            maintenance.dropna(subset=["maintenance_date"])
            .groupby(
                maintenance["maintenance_date"].dt.to_period("M")
            )
            .size()
            .reset_index(name="Records")
        )

        if not activity.empty:

            activity["Month"] = activity[
                "maintenance_date"
            ].astype(str)

            fig = px.bar(
                activity,
                x="Month",
                y="Records"
            )

            fig.update_traces(marker_color="#6366F1")

            fig.update_layout(
                height=320,
                paper_bgcolor="#141D2D",
                plot_bgcolor="#141D2D",
                font_color="#CBD5E1",
                margin=dict(l=10, r=10, t=20, b=10),
                xaxis=dict(showgrid=False),
                yaxis=dict(gridcolor="#263449")
            )

            st.plotly_chart(fig, use_container_width=True)

    else:
        show_empty("maintenance", "No maintenance activity has been recorded.")

    st.markdown("---")

    section_heading("Maintenance register")

    if not maintenance.empty:

        st.dataframe(
            maintenance,
            use_container_width=True,
            hide_index=True
        )

    else:
        show_empty("maintenance", "No maintenance records found.")


# ============================================================
# 6. MODEL ANALYTICS
# ============================================================

elif page == "Model Analytics":

    page_heading(
        "MACHINE LEARNING / MODEL PERFORMANCE",
        "Model Analytics",
        "Registered predictive models, datasets and evaluation reports"
    )

    c1, c2, c3 = st.columns(3)

    with c1:
        metric_card(
            "Registered Models",
            metric_value("models", len(models)),
            "Models registered in PostgreSQL"
        )

    with c2:
        metric_card(
            "Datasets",
            metric_value(
                "models",
                models["dataset_name"].nunique() if not models.empty else 0
            ),
            "Associated training datasets"
        )

    with c3:
        metric_card(
            "Prediction Records",
            total_predictions,
            "Predictions stored in database"
        )

    st.markdown("---")

    section_heading("Registered model inventory")

    if not models.empty:

        st.dataframe(
            models,
            use_container_width=True,
            hide_index=True
        )

    else:
        show_empty("models", "No ML models are registered in PostgreSQL.")

    st.markdown("---")

    section_heading("Prediction distribution by model")

    if not predictions.empty:

        model_counts = (
            predictions["model_name"]
            .value_counts()
            .reset_index()
        )

        model_counts.columns = [
            "Model",
            "Predictions"
        ]

        fig = px.bar(
            model_counts,
            x="Model",
            y="Predictions"
        )

        fig.update_traces(marker_color="#38BDF8")

        fig.update_layout(
            height=330,
            paper_bgcolor="#141D2D",
            plot_bgcolor="#141D2D",
            font_color="#CBD5E1",
            margin=dict(l=10, r=10, t=20, b=10),
            xaxis=dict(showgrid=False),
            yaxis=dict(gridcolor="#263449")
        )

        st.plotly_chart(fig, use_container_width=True)

    else:
        show_empty("predictions", "No model prediction records are available.")

    st.markdown("---")

    section_heading("Model evaluation reports")

    report_dir = ROOT_DIR / "ml_models" / "reports"

    if report_dir.exists():

        comparison_file = report_dir / "model_comparison.csv"

        if comparison_file.exists():

            st.markdown("#### Model comparison")

            comparison = pd.read_csv(comparison_file)

            st.dataframe(
                comparison,
                use_container_width=True,
                hide_index=True
            )

        evaluation_dir = report_dir / "evaluation"

        if evaluation_dir.exists():

            image_files = sorted(
                evaluation_dir.glob("*.png")
            )

            if image_files:

                st.markdown("#### Evaluation visualisations")

                for start in range(0, len(image_files), 2):

                    cols = st.columns(2)

                    for col, image_file in zip(
                        cols,
                        image_files[start:start + 2]
                    ):

                        with col:
                            st.markdown(
                                f"**{image_file.stem.replace('_', ' ').title()}**"
                            )

                            st.image(
                                str(image_file),
                                use_container_width=True
                            )

        else:
            st.info("Evaluation visualisations have not been generated yet.")

    else:
        st.info("ML reports directory not found.")


# ============================================================
# FOOTER
# ============================================================

st.markdown("---")

st.markdown(
    """
    <div style="
        display:flex;
        justify-content:space-between;
        color:#778691;
        font-family:'IBM Plex Mono', monospace;
        font-size:10px;
        letter-spacing:1px;
        padding-top:8px;
    ">
        <span>FLEET INTELLIGENCE SYSTEM</span>
        <span>VEHICLE PREDICTIVE MAINTENANCE · VERSION 1.0.0</span>
    </div>
    """,
    unsafe_allow_html=True
)
