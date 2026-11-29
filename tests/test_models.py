"""Checks for Phases 3-4: no leakage, correct folds, baselines agree with Phase 2, nothing silently fell back."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import evaluate as E  # noqa: E402
from src import models as M  # noqa: E402
from src import panels as P  # noqa: E402

CFG = P.load_config(str(Path(__file__).resolve().parents[1] / "config.yaml"))
_, _, _, _, _, CT = P.build_all(CFG)
COMPS, MONTHS, Y = M.get_series(CT, CFG)
F1 = CFG["folds"][0]


def test_features_use_only_months_up_to_origin():
    y = Y["Cognizant"].copy(); a = M.feats(y, 40, 5)
    y2 = y.copy(); y2[41:] *= 7   # change everything after the origin except the same-month-last-year value (idx 45-12=33)
    assert np.allclose(a, M.feats(y2, 40, 5))
    y3 = y.copy(); y3[39] *= 7
    assert not np.allclose(a, M.feats(y3, 40, 5))


def test_training_targets_end_before_the_test_year():
    for f in CFG["folds"]:
        t_end = M.fold_bounds(f)[0]
        for h in (1, 6, 12):
            _, _, _, t = M.build_train(Y, COMPS, h, t_end)
            assert t.max() == t_end - 1 and t.min() >= 12
        assert f["test_fy"] == 2019 + t_end // 12 + 1


def test_baselines_agree_with_phase2():
    d = M.run_fold(Y, COMPS, MONTHS, F1, models=M.BASELINES)
    one = d[d.task == "1-step"]
    ref = E.baseline_predictions(CT, CFG); ref = ref[ref.fold == F1["name"]]
    names = {"Naive (last month)": "Naive", "Seasonal naive (same month last year)": "Seasonal naive", "3-month moving average": "3-month average"}
    for long, short in names.items():
        a = one[one.model == short].sort_values(["Company", "Month"]).yhat.to_numpy()
        b = ref[ref.model == long].sort_values(["Company", "Month"]).yhat.to_numpy()
        assert np.allclose(a, b)


def test_changing_a_test_month_never_changes_its_own_forecast():
    models = ["Ridge", "ETS", "SARIMA"]
    base = M.run_fold(Y, COMPS, MONTHS, F1, models=models)
    t_end, te0, _ = M.fold_bounds(F1); t = te0 + 3
    Y2 = {c: v.copy() for c, v in Y.items()}; Y2["Cognizant"][t] *= 3
    new = M.run_fold(Y2, COMPS, MONTHS, F1, models=models)
    key = ["Company", "Month", "task", "horizon", "model"]
    m = base.merge(new, on=key, suffixes=("_a", "_b"))
    assert (m.yhat_a[m.task == "12-step"] - m.yhat_b[m.task == "12-step"]).abs().max() < 1e-9   # 12-step uses nothing from the test year
    own = m[(m.task == "1-step") & (m.Company == "Cognizant") & (m.Month == MONTHS[t])]
    assert (own.yhat_a - own.yhat_b).abs().max() < 1e-9                                         # a month never sees itself
    nxt = m[(m.task == "1-step") & (m.Company == "Cognizant") & (m.Month == MONTHS[t + 1])]
    assert (nxt.yhat_a - nxt.yhat_b).abs().max() > 1e-6                                         # the next month does


def test_full_run_is_complete_and_nothing_fell_back():
    preds, scores, yearly, port, imp = M.run_all(CFG, CT)
    assert not M.FALLBACKS
    assert preds.groupby(["task", "model"]).size().eq(10 * 12 * 3).all() and preds.model.nunique() == len(M.ALL_MODELS)
    assert preds.yhat.notna().all() and (preds.yhat >= 0).all()
    assert (yearly.n == 12).all() and len(yearly) == 10 * 3 * len(M.ALL_MODELS)
    one = preds[(preds.task == "1-step") & (preds.model == "Naive")]
    assert one.Month.min() == "2022-10" and one.Month.max() == "2025-09"
    # ensemble = mean in log space of its four members
    k = ["Company", "Month", "task", "horizon"]
    mem = preds[preds.model.isin(M.ENSEMBLE_MEMBERS)].assign(l=lambda d: np.log1p(d.yhat)).groupby(k).l.mean().apply(np.expm1)
    ens = preds[preds.model == M.ENSEMBLE].set_index(k).yhat
    assert np.allclose(mem.loc[ens.index].values, ens.values)
    # yearly total equals the sum of the 12 monthly forecasts
    r = yearly[(yearly.Company == "Wipro") & (yearly.fold == "fold2") & (yearly.model == "Ridge")].iloc[0]
    s = preds[(preds.task == "12-step") & (preds.Company == "Wipro") & (preds.fold == "fold2") & (preds.model == "Ridge")].yhat.sum()
    assert np.isclose(r.yhat, s)


if __name__ == "__main__":
    for k, fn in [(k, v) for k, v in dict(globals()).items() if k.startswith("test_")]:
        fn(); print("PASS", k)
