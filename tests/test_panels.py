"""Checks for Phase 1 panels. Run: python -m pytest tests/test_panels.py  (or: python tests/test_panels.py)"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import panels as P  # noqa: E402

CFG = P.load_config(str(Path(__file__).resolve().parents[1] / "config.yaml"))
M, COMP, MS, MT, CS, CT = P.build_all(CFG)
FEATURES = [c for c in MT.columns if c.startswith(("lag", "roll", "lvl_", "new_share", "filings_lag"))]


def test_market_total_matches_raw():
    raw = M.groupby(M["Month"].astype(str))["pos"].sum()
    got = MT.set_index("Month")["positions"]
    assert (raw.loc[got.index] == got).all()


def test_stack_groups_add_up_to_total():
    s = MS.groupby("Month")["positions"].sum()
    assert (s == MT.set_index("Month")["positions"]).all()


def test_company_stacks_add_up_to_company_total():
    s = CS.groupby(["Company", "Month"])["positions"].sum()
    t = CT.set_index(["Company", "Month"])["positions"]
    assert (s.loc[t.index] == t).all()


def test_gap_months_are_absent_not_zero():
    months = set(MT["Month"])
    for mm in pd.period_range("2025-10", "2026-06", freq="M"):
        assert str(mm) not in months
    assert len(months) == 75


def test_lag_and_rolling_are_calendar_based():
    t = MT.set_index("Month")["positions"]
    r = MT.set_index("Month")
    assert r.loc["2024-05", "lag1"] == t["2024-04"]
    assert r.loc["2024-05", "lag12"] == t["2023-05"]
    assert np.isclose(r.loc["2024-05", "roll3_mean"], t[["2024-04", "2024-03", "2024-02"]].mean())
    assert np.isnan(r.loc["2019-10", "lag1"])


def test_stress_rows_do_not_bridge_the_gap():
    r = MT.set_index("Month")
    assert np.isnan(r.loc["2026-07", "lag1"]) and np.isnan(r.loc["2026-07", "roll3_mean"])
    assert r.loc["2026-07", "lag12"] == r.loc["2025-07", "positions"]      # real data 12 months earlier
    assert r.loc["2026-07", "post_sep_2025"] == 1 and r.loc["2025-09", "post_sep_2025"] == 0
    assert (r[r.role == "stress_2026"].index == ["2026-07", "2026-08", "2026-09"]).all()


def test_no_leakage_features_ignore_current_month():
    """Doubling one month's value must change its target but none of its own features."""
    target = pd.Period("2024-05", "M")
    m2 = M.copy(); m2.loc[m2["Month"] == target, "pos"] *= 2
    a = P.make_panel(M, [], CFG).set_index("Month"); b = P.make_panel(m2, [], CFG).set_index("Month")
    assert b.loc["2024-05", "positions"] == 2 * a.loc["2024-05", "positions"]
    pd.testing.assert_series_equal(a.loc["2024-05", FEATURES], b.loc["2024-05", FEATURES], check_names=False)
    assert not np.isclose(a.loc["2024-06", "lag1"], b.loc["2024-06", "lag1"])   # next month does see it


def test_top10_ranking_uses_training_years_only():
    tr = COMP[COMP["Month"].between(pd.Period("2019-10", "M"), pd.Period("2022-09", "M"))]
    rank = tr.groupby("Company")["pos"].sum().sort_values(ascending=False).index.tolist()
    assert rank == [c["name"] for c in CFG["top10"]]
    allm = M[M["Month"].between(pd.Period("2019-10", "M"), pd.Period("2022-09", "M"))]
    for r in CFG["reserves"]:
        keys = [k for k in allm["Client Key"].unique() if re.search(r["pattern"], k)]
        assert allm[allm["Client Key"].isin(keys)]["pos"].sum() < tr[tr.Company == CFG["top10"][-1]["name"]]["pos"].sum()


def _fy20_22_positions(pattern):
    allm = M[M["Month"].between(pd.Period("2019-10", "M"), pd.Period("2022-09", "M"))]
    keys = [k for k in allm["Client Key"].unique() if re.search(pattern, k)]
    return allm[allm["Client Key"].isin(keys)]["pos"].sum()


@pytest.mark.xfail(strict=False, reason="Open advisor decision (config.yaml 'to_confirm'): CGI and Zensar outrank "
                                       "Compunnel / Tech Mahindra on FY2020-22. Remove this mark once the list is settled.")
def test_no_candidate_outside_the_top10_ranks_above_the_tenth():
    tenth = _fy20_22_positions(CFG["top10"][-1]["pattern"])
    for r in CFG.get("to_confirm", []):
        assert _fy20_22_positions(r["pattern"]) < tenth, r["name"]


if __name__ == "__main__":
    fns = [v for k, v in dict(globals()).items() if k.startswith("test_") and not hasattr(v, "pytestmark")]
    for fn in fns:
        fn(); print("PASS", fn.__name__)
