"""Checks for Phase 7 (revenue features): no look-ahead, same companies in both models."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import revenue as RV  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REV = RV.load_revenue(ROOT / "data/external/revenue_annual.csv")


def _series():
    return pd.Series({pd.Period("2018-03", "M"): 10.0, pd.Period("2019-03", "M"): 11.0, pd.Period("2020-03", "M"): 12.0},
                     name="revenue").sort_index()


def test_revenue_is_used_only_after_it_is_reported():
    s = _series()
    # idx 0 = Oct 2019. March 2020 revenue is known from June 2020 (idx 8), not before.
    assert np.isclose(rev := RV.rev_feats(s, 7)[0], np.log(11.0)), rev          # May 2020: still FY ending Mar 2019
    assert np.isclose(RV.rev_feats(s, 8)[0], np.log(12.0))                      # Jun 2020: FY ending Mar 2020 is known
    assert np.isclose(RV.rev_feats(s, 8)[1], np.log(12.0) - np.log(11.0))


def test_changing_future_revenue_does_not_change_earlier_features():
    s = _series(); s2 = s.copy(); s2[pd.Period("2020-03", "M")] = 999.0
    for o in range(0, 8):
        assert RV.rev_feats(s, o) == RV.rev_feats(s2, o)


def test_companies_with_a_public_series_are_tested_and_others_are_left_out():
    comps = ["Infosys", "Compunnel Software", "Tata Consultancy Services", "Wipro"]
    ok = RV.complete_companies(REV, comps)
    assert "Infosys" in ok and "Wipro" in ok and "Compunnel Software" not in ok and "Tata Consultancy Services" not in ok


def test_every_revenue_row_has_a_source():
    assert REV.source.notna().all() and (REV.revenue > 0).all()
