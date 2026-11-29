"""Checks for Phase 8 (dashboard): data loads, headline numbers match the saved results, every page runs without an error."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard import data as D  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
APP = str(ROOT / "dashboard" / "app.py")
D10 = D.load()


def test_headline_matches_saved_results():
    h = D.headline(D10)
    assert round(h["q_2025"]) == 12894 and round(h["q_2026"]) == 5730 and round(h["fy2025_total"]) == 52250
    assert h["recovers_total"] > h["persists_total"] and abs(h["q_change_pct"] + 55.6) < 0.5
    assert h["best_smape"] < h["naive_smape"]


def test_every_company_has_history_forecasts_and_a_scenario():
    assert len(D.companies(D10)) == 10
    for c in D.companies(D10):
        h = D.history_for(D10, c)
        assert (h.role == "window").sum() == 72 and (h.role == "stress_2026").sum() == 3
        assert len(D.stress_for(D10, c)) == 3 and len(D.test_predictions(D10, c, "Ridge")) == 36
        assert len(D.yearly_for(D10, c)) == 9


def test_calls_cover_nine_stacks_with_valid_labels():
    c = D10["calls"]
    assert len(c) == 9 and set(c.call) <= {"Declining", "Stable", "Rising", "Uncertain"}
    assert ((D10["exposure"][["Declining", "Stable", "Rising", "Uncertain"]].sum(axis=1) - 1).abs() < 0.01).all()


@pytest.mark.parametrize("page", ["Overview", "Company forecast", "Stack calls (Target B)", "Client risk (churn proxy)", "How to read this"])
def test_each_page_runs_without_error(page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.title and at.title[0].value


def test_company_page_works_for_every_company_and_model():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Company forecast").run()
    for c in D.companies(D10):
        at.selectbox[0].set_value(c).run()
        assert not at.exception, (c, [e.value for e in at.exception])
    for m in D.NEXT_MONTH_MODELS:
        at.main.radio[0].set_value(m).run()
        assert not at.exception
