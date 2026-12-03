"""Checks for Phase 5 (2026 stress test)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import models as M  # noqa: E402
from src import panels as P  # noqa: E402
from src import stress as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CFG = P.load_config(str(ROOT / "config.yaml"))
_, _, _, _, _, CT = P.build_all(CFG)
COMPS, MONTHS, Y = M.get_series(CT, CFG)
ACT = S.get_actuals_2026(CT, COMPS)
P3 = pd.read_csv(ROOT / "results/phase3/predictions.csv")
FC, SC, SCEN, FULL = S.run_stress(CFG, CT, P3)


def test_training_stops_in_september_2025_and_months_are_right():
    assert len(MONTHS) == 72 and MONTHS[-1] == "2025-09" and S.T_END == 72 and S.ORIGIN == 71
    assert sorted(FC.Month.unique()) == S.MONTHS_26
    h = FC[(FC.model == "Naive") & (FC.Company == "Wipro")].sort_values("h")
    assert list(h.h) == [10, 11, 12] and list(h.Month) == S.MONTHS_26


def test_forecasts_do_not_depend_on_2026_actuals():
    # Change the Jul-Sep 2026 actuals in the panel: the training series and every forecast must stay the same.
    ct2 = CT.copy()
    ct2.loc[ct2.role == "stress_2026", "positions"] *= 7
    _, _, Y2 = M.get_series(ct2, CFG)
    assert all(np.array_equal(Y[c], Y2[c]) for c in COMPS)
    key = ["Company", "Month", "model"]
    a = FC[key + ["yhat"]].sort_values(key).reset_index(drop=True)
    b = S.stress_forecasts(Y2, COMPS, seed=CFG["seed"])[key + ["yhat"]].sort_values(key).reset_index(drop=True)
    assert a[key].equals(b[key]) and np.allclose(a.yhat.values, b.yhat.values)
    # ... while the actuals used for scoring do change
    assert not np.allclose(S.get_actuals_2026(ct2, COMPS)["Wipro"], ACT["Wipro"])
    assert not set(FC.Month) - set(FULL.Month)


def test_seasonal_naive_is_july_to_september_2025():
    for c in COMPS:
        s = FC[(FC.model == "Seasonal naive") & (FC.Company == c)].sort_values("h").yhat.values
        assert np.allclose(s, Y[c][69:72])


def test_intervals_are_ordered_and_scores_complete():
    assert (FC.lo <= FC.yhat + 1e-9).all() and (FC.yhat <= FC.hi + 1e-9).all()
    assert FC.groupby("model").size().eq(30).all() and SC.groupby("model").size().eq(10).all()


def test_scenarios_order_and_full_year_has_twelve_months():
    assert FULL.groupby(["Company", "model"]).size().eq(12).all()
    assert (SCEN["FY2026 if drop persists"] <= SCEN["FY2026 forecast, no policy break (hiring recovers)"] + 1e-9).all()


if __name__ == "__main__":
    for k, fn in [(k, v) for k, v in dict(globals()).items() if k.startswith("test_")]:
        fn(); print("PASS", k)
