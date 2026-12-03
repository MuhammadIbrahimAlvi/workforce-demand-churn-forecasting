"""Phase 2: walk-forward evaluation of simple baselines for Target A (company totals).

One-step-ahead monthly forecasts: to predict month t, a model may use actuals up to t-1 only.
Baselines need no training, so the three folds differ only in which test year is scored; the
training years matter for the MASE scale (in-sample naive error) and for the models in Phase 3.
"""
import numpy as np
import pandas as pd

BASELINES = {
    "Naive (last month)": "lag1",
    "Seasonal naive (same month last year)": "lag12",
    "3-month moving average": "roll3_mean",
}


def mae(y, p):
    return float(np.mean(np.abs(y - p)))


def smape(y, p):
    """Symmetric MAPE in %, 0 when both are 0 (an exact hit on a zero month)."""
    den = np.abs(y) + np.abs(p)
    out = np.where(den == 0, 0.0, 2 * np.abs(y - p) / np.where(den == 0, 1, den))
    return float(np.mean(out) * 100)


def wape(y, p):
    """Weighted absolute % error; NaN when the actuals add up to 0 (undefined, not infinite)."""
    den = np.abs(y).sum()
    return float(np.abs(y - p).sum() / den * 100) if den > 0 else np.nan


def mase_scale(train_y):
    """Mean absolute one-step naive error on the training months (consecutive months only).
    NaN when the series never changes (scale 0), so MASE is NaN instead of infinite."""
    d = np.abs(np.diff(train_y))
    s = float(np.mean(d)) if len(d) else np.nan
    return s if s > 0 else np.nan


def fold_masks(df, fold):
    lo, hi = fold["train_fy"]
    train = df["fy"].between(lo, hi)
    test = df["fy"] == fold["test_fy"]
    return train, test


def baseline_predictions(company_total, cfg):
    """Long table: Company, Month, fold, model, y, yhat (only rows where the baseline has a value)."""
    ct = company_total[company_total["role"] == "window"].sort_values(["Company", "Month"])
    rows = []
    for fold in cfg["folds"]:
        for comp, d in ct.groupby("Company", sort=False):
            _, te = fold_masks(d, fold)
            t = d[te]
            for name, col in BASELINES.items():
                rows.append(pd.DataFrame({"Company": comp, "Month": t["Month"].values, "fold": fold["name"],
                                          "test_fy": fold["test_fy"], "model": name,
                                          "y": t["positions"].values, "yhat": t[col].values}))
    return pd.concat(rows, ignore_index=True)


def score(preds, company_total, cfg):
    """Per company x fold x model scores, plus the training-naive scale for MASE."""
    ct = company_total[company_total["role"] == "window"].sort_values(["Company", "Month"])
    scale = {}
    for fold in cfg["folds"]:
        for comp, d in ct.groupby("Company", sort=False):
            tr, _ = fold_masks(d, fold)
            scale[(comp, fold["name"])] = mase_scale(d[tr]["positions"].values)
    out = []
    for (comp, fold, model), g in preds.dropna(subset=["yhat"]).groupby(["Company", "fold", "model"], sort=False):
        y, p = g["y"].values, g["yhat"].values
        out.append({"Company": comp, "fold": fold, "model": model, "n": len(g), "MAE": mae(y, p),
                    "sMAPE": smape(y, p), "WAPE": wape(y, p), "MASE": mae(y, p) / scale[(comp, fold)]})
    return pd.DataFrame(out)


def bar_to_beat(scores):
    """Best baseline per company by mean sMAPE across folds; Phase 3 models must beat this."""
    a = scores.groupby(["Company", "model"])[["MAE", "sMAPE", "WAPE", "MASE"]].mean().reset_index()
    best = a.loc[a.groupby("Company")["sMAPE"].idxmin()].rename(columns={"model": "best_baseline"})
    return best.sort_values("Company").reset_index(drop=True)
