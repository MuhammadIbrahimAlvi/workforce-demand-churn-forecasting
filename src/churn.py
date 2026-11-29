"""Phase 6, part 3: churn proxy.

The DOL data has no contracts, so 'churn' is a proxy: a sponsoring employer (client) with at least MIN_POS positions in a
fiscal year is 'at risk' if its positions in the next fiscal year fall to DROP_TO of this year or less (a drop of 50% or more,
including zero). A client that changes its legal name also looks like churn; this is stated as a limit, not hidden.
Features are known at the end of fiscal year Y (September); the label is fiscal year Y+1. Walk-forward on fiscal-year
transitions: a transition Y' -> Y'+1 is used for training only if Y'+1 <= Y (its label was known by the test origin).
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

MIN_POS = 10
DROP_TO = 0.5
FEATS = ["log_pos", "growth_log", "has_prev", "new_share", "months_active", "h2_share", "n_stacks", "top_stack_share", "log_filings"]
TEST_YEARS = [2022, 2023, 2024]     # features at end of FY, label = next FY (2023, 2024, 2025)


def client_year_table(monthly):
    m = monthly.copy()
    m["P"] = pd.PeriodIndex(m["Month"], freq="M")
    m["fy"] = m.P.dt.year + (m.P.dt.month >= 10).astype(int)
    m["pos"] = m["Resource Count (worker positions)"]
    m["h2"] = np.where(m.P.dt.month.isin([4, 5, 6, 7, 8, 9]), m.pos, 0)
    g = m.groupby(["Client Key", "fy"])
    t = g.agg(pos=("pos", "sum"), filings=("LCA Filings", "sum"), newpos=("New Employment Positions", "sum"),
              months_active=("Month", "nunique"), h2=("h2", "sum"), n_stacks=("Stack", "nunique")).reset_index()
    sp = m.groupby(["Client Key", "fy", "Stack"]).pos.sum().reset_index()
    top = sp.groupby(["Client Key", "fy"]).pos.max().rename("top_pos").reset_index()
    t = t.merge(top, on=["Client Key", "fy"])
    return t


def features(t):
    """One row per client-year with features at the end of that year and the label for the next year."""
    t = t.copy()
    prev = t[["Client Key", "fy", "pos"]].assign(fy=lambda d: d.fy + 1).rename(columns={"pos": "pos_prev"})
    nxt = t[["Client Key", "fy", "pos"]].assign(fy=lambda d: d.fy - 1).rename(columns={"pos": "pos_next"})
    t = t.merge(prev, on=["Client Key", "fy"], how="left").merge(nxt, on=["Client Key", "fy"], how="left")
    t["has_prev"] = t.pos_prev.notna().astype(int)
    t["log_pos"] = np.log1p(t.pos)
    t["growth_log"] = np.where(t.has_prev == 1, np.log1p(t.pos) - np.log1p(t.pos_prev.fillna(0)), 0.0)
    t["new_share"] = t.newpos / t.pos.clip(lower=1)
    t["h2_share"] = t.h2 / t.pos.clip(lower=1)
    t["top_stack_share"] = t.top_pos / t.pos.clip(lower=1)
    t["log_filings"] = np.log1p(t.filings)
    t["next_pos"] = t.pos_next.fillna(0.0)          # a client absent next year has zero positions (a drop to zero)
    t["at_risk"] = (t.next_pos <= DROP_TO * t.pos).astype(int)
    return t


def eligible(t, y):
    return t[(t.fy == y) & (t.pos >= MIN_POS)]


def _clf(kind, seed=42):
    if kind == "Logistic regression":
        return LogisticRegression(C=1.0, class_weight="balanced", max_iter=3000)
    return RandomForestClassifier(n_estimators=300, max_depth=6, min_samples_leaf=20, class_weight="balanced", random_state=seed, n_jobs=-1)


def precision_recall_top(y, score, frac=0.10):
    k = max(1, int(round(len(y) * frac)))
    idx = np.argsort(-np.asarray(score), kind="stable")[:k]
    y = np.asarray(y)
    return float(y[idx].mean()), float(y[idx].sum() / max(y.sum(), 1))


def walk_forward(t, seed=42, test_years=TEST_YEARS):
    """Rows: test year x model with AUC and top-decile precision/recall; plus the scores themselves."""
    rows, scored = [], []
    for y in test_years:
        te = eligible(t, y)
        tr = pd.concat([eligible(t, yy) for yy in range(2021, y)])          # transitions yy -> yy+1 with yy+1 <= y
        assert tr.fy.max() + 1 <= y
        sc = StandardScaler().fit(tr[FEATS])
        base = te.at_risk.mean()
        scores = {"Last year's decline (baseline)": -te.growth_log.to_numpy(), "Low second-half share (baseline)": -te.h2_share.to_numpy()}
        for kind in ("Logistic regression", "Random forest"):
            clf = _clf(kind, seed).fit(sc.transform(tr[FEATS]), tr.at_risk)
            scores[kind] = clf.predict_proba(sc.transform(te[FEATS]))[:, 1]
        for name, s in scores.items():
            p, r = precision_recall_top(te.at_risk, s)
            rows.append({"test_year": y, "label_year": y + 1, "model": name, "n_clients": len(te), "base_rate": base,
                         "n_train": len(tr), "AUC": float(roc_auc_score(te.at_risk, s)), "precision_top10pct": p, "recall_top10pct": r})
        scored.append(te.assign(**{f"s_{k}": v for k, v in scores.items()}))
    return pd.DataFrame(rows), pd.concat(scored, ignore_index=True)


def score_latest(t, seed=42, model="Logistic regression"):
    """Risk score for FY2025 clients (label FY2026 is not observable: FY2026 is partial). Trained on all transitions to FY2025."""
    tr = pd.concat([eligible(t, yy) for yy in range(2021, 2025)])
    sc = StandardScaler().fit(tr[FEATS]); clf = _clf(model, seed).fit(sc.transform(tr[FEATS]), tr.at_risk)
    te = eligible(t, 2025).copy()
    te["risk"] = clf.predict_proba(sc.transform(te[FEATS]))[:, 1]
    return te
