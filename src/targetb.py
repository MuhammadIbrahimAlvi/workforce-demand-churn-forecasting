"""Phase 6, part 1: Target B (Rising / Stable / Declining IT stack) and the company-by-stack split.

Target B is read at a forecast origin o (end of a fiscal year, Sep): the stack's next 12 months of positions are compared
with its trailing 12 months. growth = next12 / trailing12 - 1; Declining if growth < -th, Rising if > +th, else Stable.
Two routes give the call:
  (a) forecast the stack series with the Phase 3 models, label the forecast growth;
  (b) a classifier trained directly on past labels, with a purge: a training origin o' is used only if o' + 12 <= o,
      so the label window of every training row ends before the test origin.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.preprocessing import StandardScaler

from . import models as M
from . import stress as S

CLASSES = ["Declining", "Stable", "Rising"]
EXCLUDE = "Software-Other"           # catch-all group: not a field, so no trend call
ORIGINS = {"fold1": 35, "fold2": 47, "fold3": 59}   # Sep 2022, Sep 2023, Sep 2024 (index 0 = Oct 2019)
TH = 0.10
ROUTE_A_MODELS = ["Naive", "Ridge", M.ENSEMBLE]
FEATS_B = ["ratio3_12", "slope6", "share", "share_chg6", "log_level"]


def label(g, th=TH):
    return "Declining" if g < -th else ("Rising" if g > th else "Stable")


# ------------------------------------------------------------------ series
def stack_series(market_panel, cfg):
    ms = market_panel[(market_panel.level == "stack") & (market_panel.role == "window")]
    months = [str(m) for m in pd.period_range(cfg["windows"]["complete_start"], cfg["windows"]["complete_end"], freq="M")]
    groups = sorted(g for g in ms.StackGroup.unique() if g != EXCLUDE)
    Y = {}
    for g in groups:
        d = ms[ms.StackGroup == g].sort_values("Month")
        assert list(d.Month) == months, g
        Y[g] = d.positions.to_numpy(float)
    total = ms.groupby("Month").positions.sum().reindex(months).to_numpy(float)   # whole IT market, all groups
    return groups, months, Y, total


def trailing_sum(y, o):
    return y[o - 11:o + 1].sum()


def next_sum(y, o):
    return y[o + 1:o + 13].sum()


def growth(new, base):
    """new / base - 1, with the base floored at 1 position (same rule as feats_b) so an empty base never divides by 0."""
    return new / max(base, 1.0) - 1.0


def growth_labels(Y, groups, origins=ORIGINS, th=TH):
    """Actual Target B labels at each origin, plus the 'last year's trend' label (trailing 12 vs the 12 before)."""
    rows = []
    for fold, o in origins.items():
        for g in groups:
            y = Y[g]
            tr, nx, pv = trailing_sum(y, o), next_sum(y, o), trailing_sum(y, o - 12)
            rows.append((fold, o, g, tr, nx, growth(nx, tr), growth(tr, pv)))
    d = pd.DataFrame(rows, columns=["fold", "origin", "stack", "trailing12", "next12", "growth", "prev_growth"])
    d["label"] = d.growth.map(lambda v: label(v, th)); d["prev_label"] = d.prev_growth.map(lambda v: label(v, th))
    return d


def class_balance(Y, groups, ths=(0.05, 0.10, 0.15)):
    rows = []
    for th in ths:
        d = growth_labels(Y, groups, th=th)
        vc = d.label.value_counts()
        rows.append({"threshold": f"+-{int(th * 100)}%", **{c: int(vc.get(c, 0)) for c in CLASSES}, "n": len(d),
                     "trend_same_as_last_year_acc": round(float((d.label == d.prev_label).mean()), 3)})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ route (a): forecast then label
def route_a(Y, groups, months, cfg, seed=42):
    """12-step forecasts of every stack from each fold origin; returns predicted next12 and growth per model."""
    models = ["Ridge", "Gradient Boosting", "ETS", "SARIMA"]
    preds = pd.concat([M.run_fold(Y, groups, months, f, seed=seed, models=models) for f in cfg["folds"]], ignore_index=True)
    p = preds[(preds.task == "12-step") & preds.model.isin(ROUTE_A_MODELS)]
    nx = p.groupby(["fold", "model", "Company"]).yhat.sum().reset_index().rename(columns={"Company": "stack", "yhat": "pred_next12"})
    return preds, nx


def score_route_a(labels, nx, th=TH):
    d = labels.merge(nx, on=["fold", "stack"])
    d["pred_growth"] = d.pred_next12 / d.trailing12.clip(lower=1.0) - 1
    d["pred_label"] = d.pred_growth.map(lambda v: label(v, th))
    return d


# ------------------------------------------------------------------ route (b): direct classifier, purged
def feats_b(Y, groups, total, o):
    """Features at origin o from the last 12 months only (so training origins can start at month 11)."""
    rows = []
    mk12 = total[o - 11:o + 1].sum(); mk_prev6 = total[o - 11:o - 5].sum(); mk_last6 = total[o - 5:o + 1].sum()
    for g in groups:
        y = Y[g]; l12 = y[o - 11:o + 1]
        last6, prev6 = l12[6:].sum(), l12[:6].sum()
        rows.append([y[o - 2:o + 1].mean() / max(l12.mean(), 1.0), last6 / max(prev6, 1.0) - 1.0,
                     l12.sum() / mk12, last6 / mk_last6 - prev6 / mk_prev6, np.log1p(l12.sum())])
    return np.array(rows)


def build_b_train(Y, groups, total, o_test, th=TH):
    X, lab = [], []
    for o in range(11, o_test - 11):         # o + 12 <= o_test  ->  o <= o_test - 12  (range end is exclusive)
        assert o + 12 <= o_test
        Xo = feats_b(Y, groups, total, o)
        for i, g in enumerate(groups):
            X.append(Xo[i]); lab.append(label(growth(next_sum(Y[g], o), trailing_sum(Y[g], o)), th))
    return np.array(X), np.array(lab)


def make_classifier(kind, seed=42):
    if kind == "Logistic regression":
        return LogisticRegression(C=1.0, class_weight="balanced", max_iter=2000)
    return RandomForestClassifier(n_estimators=300, max_depth=3, min_samples_leaf=3, class_weight="balanced", random_state=seed)


def route_b(Y, groups, total, labels, th=TH, seed=42):
    rows = []
    for fold, o in ORIGINS.items():
        X, lab = build_b_train(Y, groups, total, o, th)
        sc = StandardScaler().fit(X); Xte = sc.transform(feats_b(Y, groups, total, o))
        for kind in ("Logistic regression", "Random forest"):
            clf = make_classifier(kind, seed).fit(sc.transform(X), lab)
            for g, p in zip(groups, clf.predict(Xte)):
                rows.append((fold, kind, g, p, len(lab)))
    pr = pd.DataFrame(rows, columns=["fold", "model", "stack", "pred_label", "n_train"])
    return labels.merge(pr, on=["fold", "stack"])


# ------------------------------------------------------------------ scoring
def score_labels(d):
    """Macro-F1, accuracy and Declining precision/recall per model, pooled over the three origins (27 rows)."""
    rows = []
    for model, g in d.groupby("model"):
        y, p = g.label, g.pred_label
        dec = (p == "Declining"); act = (y == "Declining")
        rows.append({"model": model, "n": len(g), "accuracy": float((y == p).mean()),
                     "macro_F1": float(f1_score(y, p, labels=CLASSES, average="macro", zero_division=0)),
                     "Declining_precision": float((dec & act).sum() / dec.sum()) if dec.sum() else np.nan,
                     "Declining_recall": float((dec & act).sum() / act.sum()) if act.sum() else np.nan})
    return pd.DataFrame(rows).sort_values("macro_F1", ascending=False)


def baselines(labels):
    b = labels.copy()
    out = []
    for name, col in (("Trend same as last year", b.prev_label), ("Always Stable", pd.Series("Stable", index=b.index))):
        t = b.copy(); t["model"] = name; t["pred_label"] = col.values; out.append(t)
    return pd.concat(out, ignore_index=True)


def confusion(d, model):
    g = d[d.model == model]
    return pd.DataFrame(confusion_matrix(g.label, g.pred_label, labels=CLASSES), index=[f"actual {c}" for c in CLASSES],
                        columns=[f"pred {c}" for c in CLASSES])


def combine_routes(a, b, model_a=M.ENSEMBLE, model_b="Logistic regression"):
    """Route (a) and route (b) agree -> that call; disagree -> 'Uncertain'. Returns the table with accuracy by agreement."""
    x = a[a.model == model_a][["fold", "stack", "label", "pred_label"]].rename(columns={"pred_label": "A"})
    y = b[b.model == model_b][["fold", "stack", "pred_label"]].rename(columns={"pred_label": "B"})
    d = x.merge(y, on=["fold", "stack"])
    d["agree"] = d.A == d.B
    d["call"] = np.where(d.agree, d.A, "Uncertain")
    return d


# ------------------------------------------------------------------ the FY2026 call (origin Sep 2025) and the partial check
def fy2026_call(Y, groups, total, months, seed=42, th=TH):
    """Target B calls for FY2026 from the last origin (Sep 2025, idx 71), by both routes, plus the Jul-Sep 2026 check."""
    o = S.ORIGIN
    fc = S.stress_forecasts(Y, groups, seed=seed, full_year=True)
    tr = {g: trailing_sum(Y[g], o) for g in groups}
    a = fc[fc.model.isin(ROUTE_A_MODELS)].groupby(["Company", "model"]).yhat.sum().reset_index().rename(columns={"Company": "stack"})
    a["trailing12"] = a["stack"].map(tr); a["pred_growth"] = a.yhat / a.trailing12.clip(lower=1.0) - 1; a["pred_label"] = a.pred_growth.map(lambda v: label(v, th))
    X, lab = build_b_train(Y, groups, total, o, th)
    sc = StandardScaler().fit(X); Xte = sc.transform(feats_b(Y, groups, total, o))
    bb = []
    for kind in ("Logistic regression", "Random forest"):
        clf = make_classifier(kind, seed).fit(sc.transform(X), lab)
        bb += [(g, kind, p) for g, p in zip(groups, clf.predict(Xte))]
    b = pd.DataFrame(bb, columns=["stack", "model", "pred_label"])
    return a, b, fc
