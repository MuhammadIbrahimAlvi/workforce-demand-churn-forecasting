"""Checks for Phase 6 (Target B, company-by-stack split, churn proxy)."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src import churn as C  # noqa: E402
from src import models as M  # noqa: E402
from src import panels as P  # noqa: E402
from src import split as SP  # noqa: E402
from src import targetb as T  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CFG = P.load_config(str(ROOT / "config.yaml"))
MK = pd.read_csv(ROOT / "data/processed/panels/market_panel.csv")
CP = pd.read_csv(ROOT / "data/processed/panels/company_panel.csv")
P3 = pd.read_csv(ROOT / "results/phase3/predictions.csv")
GROUPS, MONTHS, Y, TOTAL = T.stack_series(MK, CFG)
COMPS, STACKS, _, Z = SP.company_stack_series(CP, CFG)


def test_label_thresholds():
    assert T.label(0.101) == "Rising" and T.label(0.10) == "Stable" and T.label(-0.10) == "Stable" and T.label(-0.101) == "Declining"
    assert T.label(0.07, th=0.05) == "Rising" and T.label(0.07, th=0.15) == "Stable"


def test_labels_are_next_year_over_trailing_year():
    lab = T.growth_labels(Y, GROUPS)
    assert len(lab) == 27 and set(lab.label) <= set(T.CLASSES)
    r = lab[(lab["stack"] == "QA") & (lab.fold == "fold2")].iloc[0]
    y = Y["QA"]
    assert np.isclose(r.next12, y[48:60].sum()) and np.isclose(r.trailing12, y[36:48].sum())    # Oct 2023-Sep 2024 vs Oct 2022-Sep 2023
    assert "Software-Other" not in GROUPS and len(GROUPS) == 9


def test_direct_classifier_training_is_purged_and_ignores_the_future():
    for o in T.ORIGINS.values():
        X1, l1 = T.build_b_train(Y, GROUPS, TOTAL, o)
        Y2 = {g: v.copy() for g, v in Y.items()}; T2 = TOTAL.copy()
        for g in GROUPS:
            Y2[g][o + 1:] *= 7.0                      # change everything after the test origin
        T2[o + 1:] *= 7.0
        X2, l2 = T.build_b_train(Y2, GROUPS, T2, o)
        assert np.allclose(X1, X2) and list(l1) == list(l2)
        assert len(l1) == (o - 11 - 11) * len(GROUPS)  # training origins 11 .. o-12 only


def test_features_at_origin_ignore_later_months():
    o = 47
    Y2 = {g: v.copy() for g, v in Y.items()}; T2 = TOTAL.copy()
    for g in GROUPS:
        Y2[g][o + 1:] = 0.0
    T2[o + 1:] = 0.0
    assert np.allclose(T.feats_b(Y, GROUPS, TOTAL, o), T.feats_b(Y2, GROUPS, T2, o))


def test_company_stack_cells_add_up_to_company_total():
    for c in COMPS:
        tot = sum(Z[c][s] for s in STACKS)
        ct = CP[(CP.level == "company_total") & (CP.role == "window") & (CP.Company == c)].sort_values("Month").positions.to_numpy(float)
        assert np.allclose(tot, ct)
    d = SP.topdown(Z, COMPS, STACKS, P3, "Ridge")
    assert len(d) == 3 * 10 * len(STACKS)
    for (fold, c), g in d.groupby(["fold", "Company"]):
        tot = P3[(P3.task == "12-step") & (P3.fold == fold) & (P3.model == "Ridge") & (P3.Company == c)].yhat.sum()
        assert np.isclose(g.forecast.sum(), tot)
        assert np.isclose(SP.shares_at(Z, c, STACKS, T.ORIGINS[fold]).sum(), 1.0)


def test_churn_features_use_only_the_current_and_past_years():
    rows = []
    for fy, pos in ((2020, 20), (2021, 30), (2022, 40), (2023, 5)):
        rows.append({"Client Key": "A", "fy": fy, "pos": pos, "filings": pos, "newpos": 1, "months_active": 12, "h2": pos / 2, "n_stacks": 2, "top_pos": pos / 2})
    t = C.features(pd.DataFrame(rows))
    r = t[t.fy == 2022].iloc[0]
    assert r.at_risk == 1 and np.isclose(r.growth_log, np.log1p(40) - np.log1p(30))
    t2 = C.features(pd.DataFrame(rows).assign(pos=lambda d: np.where(d.fy == 2023, 500, d.pos)))
    r2 = t2[t2.fy == 2022].iloc[0]
    assert r2.at_risk == 0 and all(np.isclose(r[f], r2[f]) for f in C.FEATS)              # only the label changed


def test_precision_at_top_is_computed_on_the_highest_scores():
    y = np.array([0, 0, 1, 1, 0, 0, 0, 0, 0, 0]); s = np.array([.1, .2, .9, .3, .1, .1, .1, .1, .1, .1])
    p, r = C.precision_recall_top(y, s, 0.10)
    assert p == 1.0 and r == 0.5
