"""Presentation helpers used by the dashboard (no database, no models)."""

import pandas as pd

from dashboard import ui


def test_model_display_name_is_friendly_and_keeps_unknown_ids_readable():
    assert ui.model_display_name("aircraft_random_forest") == "Aircraft Random Forest"
    assert ui.model_display_name("truck_xgboost") == "Truck XGBoost"
    assert ui.model_display_name("ev_random_forest") == "EV Random Forest"
    assert ui.model_display_name("ev_xgboost") == "EV XGBoost"
    assert ui.model_display_name("custom_model") == "Custom Model"
    assert ui.model_display_name(None) == "Unknown model"


def test_failure_risk_wording_never_claims_vehicle_health():
    assert ui.failure_risk_text("HEALTHY") == "Low failure risk"
    assert ui.failure_risk_text("CRITICAL", derived=True) == "Critical failure risk · derived"
    assert ui.failure_risk_text(None) == "No failure-risk assessment"
    for level in ("HEALTHY", "MODERATE", "HIGH", "CRITICAL"):
        assert "health" not in ui.failure_risk_text(level).lower()


def test_small_risk_scores_keep_their_precision():
    assert ui.fmt_risk_score(0.0049) == "0.0049"
    assert ui.fmt_risk_score(0) == "0.00"
    assert ui.fmt_risk_score(0.734) == "0.73"
    assert ui.fmt_risk_score(None) == "—"


def test_vehicle_spec_uses_only_stored_values():
    generic = {"make": "Aircraft Manufacturer", "model_name": "Aircraft Model 1", "manufacturing_year": 2018}
    assert ui.vehicle_spec(generic) == {"make": None, "model": "Model 1", "year": 2018, "generic": True}
    assert ui.vehicle_line(generic) == "Model 1 · 2018 · generic catalogue entry"
    real = {"make": "ATR", "model_name": "72-600", "manufacturing_year": 2022}
    assert ui.vehicle_line(real) == "ATR 72-600 · 2022"
    assert ui.vehicle_name({"make": None, "model_name": "", "manufacturing_year": None}) == "Make and model not recorded"


def test_card_html_escapes_values():
    html = ui.card_html("Model", "<b>x</b>")
    assert "<b>x</b>" not in html and "&lt;b&gt;" in html


def test_mixed_precision_api_timestamps_parse():
    # Legacy rows have whole seconds; newer rows carry microseconds.
    parsed = pd.to_datetime(pd.Series(["2026-12-10T14:17:03.123456", "2026-11-02T09:15:00"]), format="ISO8601")
    assert parsed.notna().all()


# ---------------------------------------------------------------- failure risk vs. vehicle health

def test_missing_health_counts_as_not_assessed_never_good():
    from dashboard.views.fleet import health_counts
    counts = health_counts(["GOOD", None, None, "POOR", "UNKNOWN", "something-else"])
    assert counts == {"GOOD": 1, "FAIR": 0, "POOR": 1, "CRITICAL": 0, "UNKNOWN": 4}


def test_legacy_low_risk_vehicle_lands_in_low_risk_and_not_assessed_health():
    from dashboard.views.fleet import health_cards, health_counts, risk_cards
    # A legacy prediction: HEALTHY band derived from score, no health score -> health_category None.
    vehicles = [{"latest_risk_level": "HEALTHY", "health_category": None}]
    risk = {"HEALTHY": 1, "MODERATE": 0, "HIGH": 0, "CRITICAL": 0, "AWAITING": 0}
    risk_by_label = {label: n for label, n, *_ in risk_cards(risk)}
    health_by_label = {label: n for label, n, *_ in health_cards(health_counts(v["health_category"] for v in vehicles))}
    assert risk_by_label["Low failure risk"] == 1
    assert health_by_label["Good health"] == 0
    assert health_by_label["Health not assessed"] == 1


def test_overview_labels_never_present_risk_band_as_health():
    from dashboard.views.fleet import RISK_NAMES, health_cards, health_counts, risk_cards
    risk_labels = [label for label, *_ in risk_cards({})]
    assert all("failure risk" in label or label == "No prediction yet" for label in risk_labels)
    assert "Healthy" not in RISK_NAMES.values()
    assert all("health" in label.lower() for label, *_ in health_cards(health_counts([])))
    assert ui.RISK_STYLE["HEALTHY"][1] != "Healthy"


def test_table_cells_for_legacy_rows():
    assert ui.risk_cell("HEALTHY", derived=True) == "Low failure risk · derived"
    assert ui.risk_cell(None) == "No prediction yet"
    assert ui.health_cell(None) == "Not assessed"
    assert ui.health_cell(91.25) == "91.2"


def test_backend_label_map_matches_backend():
    from backend.services.risk import RISK_LABELS
    assert ui.RISK_LEVEL_BY_LABEL == {label: level for level, label in RISK_LABELS.items()}


# ------------------------------------------------------------------ redesign: photos, stat strip, distributions

def test_vehicle_photo_is_deterministic_per_category_and_exists_on_disk():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "dashboard"
    for category, key in (("Truck", "truck"), ("Electric Vehicle", "ev"), ("Aircraft", "aircraft"), ("ev", "ev")):
        url = ui.vehicle_photo_url({"vehicle_id": "TRK-0001", "vehicle_type": category})
        assert url == ui.vehicle_photo_url({"vehicle_id": "TRK-0001", "vehicle_type": category})
        assert url.startswith(f"app/static/vehicles/{key}-") and url.endswith(".jpg")
        assert (root / url.removeprefix("app/")).is_file()
    assert ui.vehicle_photo_url({"vehicle_id": "X", "vehicle_type": "Submarine"}) is None
    assert (root / "static" / "vehicles" / "ATTRIBUTION.md").is_file()


def test_stat_and_distribution_markup_keeps_label_value_pairs_and_escapes():
    import re
    html = ui.distribution_html("Failure risk", [("Low failure risk", 3, "#000"), ("<x>", 0, "#111")], "hint")
    assert re.search(r'Low failure risk</div><div class="v[^"]*">3</div>', html)
    assert "&lt;x&gt;" in html and "<x>" not in html
    assert ui.distribution_html("Empty", [("A", 0, "#000")]).count("<i ") == 0   # no segments when nothing to show
    assert re.search(r'Vehicles</div><div class="v[^"]*">7</div>', ui.card_html("Vehicles", 7))


def test_attention_order_puts_critical_first_and_labels_have_no_emoji():
    import re
    rows = [{"vehicle_id": "B", "latest_risk_level": "HEALTHY"}, {"vehicle_id": "A", "latest_risk_level": None},
            {"vehicle_id": "C", "latest_risk_level": "CRITICAL"}, {"vehicle_id": "D", "latest_risk_level": "HIGH"}]
    assert [v["vehicle_id"] for v in ui.sort_by_attention(rows)] == ["C", "D", "B", "A"]
    emoji = re.compile("[⌀-⏿☀-➿\U0001F000-\U0001FFFF️]")
    texts = [ui.risk_cell(k) for k in ("HEALTHY", "MODERATE", "HIGH", "CRITICAL", None)]
    texts += [ui.risk_badge(k) for k in ("HEALTHY", None)] + list(ui.SEVERITY_STYLE.values())
    assert not any(emoji.search(t) for t in texts)
