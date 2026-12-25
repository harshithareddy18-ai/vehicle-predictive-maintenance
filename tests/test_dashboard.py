"""Classic Analytics page tests using Streamlit's AppTest (runs the script headlessly).

The six classic pages now live in dashboard/classic_analytics.py and are shown
to a signed-in Admin of dashboard/app.py; the tests sign in by setting the
server-side session state the main app would set.
"""

import pytest
from streamlit.testing.v1 import AppTest

from tests.conftest import INTEGRATION, PROJECT_ROOT

APP = str(PROJECT_ROOT / "dashboard" / "classic_analytics.py")
ADMIN_SESSION = {"user_id": 1, "email": "admin@example.test", "role": "ADMIN", "role_label": "Admin"}
PAGES = [
    "Operations Overview",
    "Fleet Registry",
    "Vehicle Diagnostics",
    "Failure Intelligence",
    "Maintenance Control",
    "Model Analytics",
]


def run_page(page):
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["vpm_user"] = ADMIN_SESSION
    at.run()
    if page != PAGES[0]:
        at.sidebar.radio[0].set_value(page).run()
    return at


def all_text(at):
    parts = [m.value for m in at.markdown] + [m.value for m in at.sidebar.markdown]
    parts += [e.value for e in at.error] + [w.value for w in at.warning]
    parts += [str(m.value) for m in at.metric]
    return "\n".join(str(p) for p in parts)


def test_classic_analytics_requires_admin_session():
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception
    assert "administrators only" in at.error[0].value
    assert not at.sidebar.radio  # nothing else rendered, no database access
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["vpm_user"] = {**ADMIN_SESSION, "role": "VEHICLE_OWNER"}
    at.run()
    assert "administrators only" in at.error[0].value


def test_dashboard_dependencies_import():
    import plotly.express  # noqa: F401
    import plotly.graph_objects  # noqa: F401
    import streamlit  # noqa: F401


@pytest.mark.skipif(INTEGRATION, reason="offline behaviour is tested in unit mode")
@pytest.mark.parametrize("page", PAGES)
def test_dashboard_pages_render_when_databases_are_down(page):
    at = run_page(page)
    assert not at.exception, [e.value for e in at.exception]
    text = all_text(at)
    assert "PostgreSQL offline" in text
    assert "MongoDB offline" in text
    assert "PostgreSQL is unavailable" in text


@pytest.mark.skipif(INTEGRATION, reason="offline behaviour is tested in unit mode")
def test_overview_shows_unavailable_not_zero_when_postgres_down():
    at = run_page("Operations Overview")
    text = all_text(at)
    assert "UNAVAILABLE" in text
    assert "● Connected" not in text  # infrastructure panel reflects real status


@pytest.mark.skipif(not INTEGRATION, reason="set VPM_INTEGRATION=1 to test against live databases")
@pytest.mark.parametrize("page", PAGES)
def test_dashboard_pages_with_live_databases(page):
    at = run_page(page)
    assert not at.exception, [e.value for e in at.exception]
    assert not at.error, [e.value for e in at.error]
    text = all_text(at)
    assert "PostgreSQL connected" in text and "MongoDB connected" in text
    assert "UNAVAILABLE" not in text
