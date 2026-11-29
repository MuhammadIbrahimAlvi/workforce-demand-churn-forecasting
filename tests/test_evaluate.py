"""Checks for Phase 2 baselines and metrics."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import evaluate as E  # noqa: E402
from src import panels as P  # noqa: E402

CFG = P.load_config(str(Path(__file__).resolve().parents[1] / "config.yaml"))
_, _, _, _, _, CT = P.build_all(CFG)
PRED = E.baseline_predictions(CT, CFG)


def test_metrics_hand_values():
    y, p = np.array([10.0, 20.0, 0.0]), np.array([12.0, 15.0, 0.0])
    assert E.mae(y, p) == (2 + 5 + 0) / 3
    assert np.isclose(E.wape(y, p), 7 / 30 * 100)
    assert np.isclose(E.smape(y, p), (2 * 2 / 22 + 2 * 5 / 35 + 0) / 3 * 100)
    assert E.mase_scale(np.array([5.0, 8.0, 4.0])) == 3.5


def test_baselines_use_only_earlier_months():
    t = CT.set_index(["Company", "Month"])["positions"]
    r = PRED[(PRED.model == "Naive (last month)") & (PRED.Company == "Cognizant")].dropna(subset=["yhat"]).iloc[10]
    prev = str(pd.Period(r.Month, "M") - 1)
    assert r.yhat == t[("Cognizant", prev)]
    r = PRED[(PRED.model == "Seasonal naive (same month last year)") & (PRED.Company == "Cognizant")].dropna(subset=["yhat"]).iloc[10]
    assert r.yhat == t[("Cognizant", str(pd.Period(r.Month, "M") - 12))]
    r = PRED[(PRED.model == "3-month moving average") & (PRED.Company == "Cognizant")].dropna(subset=["yhat"]).iloc[10]
    m = pd.Period(r.Month, "M")
    assert np.isclose(r.yhat, np.mean([t[("Cognizant", str(m - k))] for k in (1, 2, 3)]))


def test_folds_test_years_follow_training_years_and_are_complete():
    for f in CFG["folds"]:
        assert f["test_fy"] > f["train_fy"][1]
        g = PRED[(PRED.fold == f["name"]) & (PRED.Company == "Infosys") & (PRED.model == "Naive (last month)")]
        assert len(g) == 12 and g.Month.min() == f"{f['test_fy'] - 1}-10" and g.Month.max() == f"{f['test_fy']}-09"
    assert PRED.groupby("fold").test_fy.nunique().eq(1).all()


def test_no_stress_or_gap_months_in_scoring():
    assert PRED.Month.max() <= "2025-09" and PRED.Month.min() >= "2022-10"


def test_scores_complete_for_every_company_fold_model():
    s = E.score(PRED, CT, CFG)
    assert s[["MAE", "sMAPE", "WAPE", "MASE"]].notna().all().all()
    assert len(s) == 10 * 3 * 3


if __name__ == "__main__":
    for k, fn in [(k, v) for k, v in dict(globals()).items() if k.startswith("test_")]:
        fn(); print("PASS", k)
