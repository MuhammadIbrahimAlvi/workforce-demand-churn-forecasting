"""Phases 3-4: learned models and walk-forward evaluation for Target A (company totals).

Two tasks are scored on the same three folds (test FY2023, FY2024, FY2025):
  1-step  : forecast month t using actuals up to t-1 (rolling origin). Comparable with Phase 2.
  12-step : at the end of the training year, forecast the next 12 months at once, then sum to the year.
            This is what a consultancy would use for yearly planning, and the yearly total is honest
            (no actuals from the test year are used).
Models: naive baselines, Ridge, Lasso, Gradient Boosting (pooled over companies, log scale, one
model per horizon), ETS and SARIMA per company, and a fixed average of Ridge, GBM, ETS and SARIMA.
Everything for a fold (scaling, tuning, fitting) uses that fold's training months only.
"""
import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingRegressor
from sklearn.linear_model import Lasso, Ridge
from sklearn.preprocessing import StandardScaler
from statsmodels.tsa.exponential_smoothing.ets import ETSModel
from statsmodels.tsa.statespace.sarimax import SARIMAX

from . import evaluate as E

warnings.filterwarnings("ignore")

NUM = ["lag0", "lag1", "lag2", "mean3", "mean12", "same_month_last_year", "month_sin", "month_cos"]
BASELINES = ["Naive", "Seasonal naive", "3-month average"]
SK_MODELS = ["Ridge", "Lasso", "Gradient Boosting"]
TS_MODELS = ["ETS", "SARIMA"]
FALLBACKS = []  # (company, fold, model, error) whenever a time-series fit failed; must stay empty
ENSEMBLE = "Average of Ridge, GBM, ETS, SARIMA"
ENSEMBLE_MEMBERS = ["Ridge", "Gradient Boosting", "ETS", "SARIMA"]
ALL_MODELS = BASELINES + SK_MODELS + TS_MODELS + [ENSEMBLE]
GRIDS = {
    "Ridge": [{"alpha": a} for a in (0.1, 1.0, 10.0, 100.0)],
    "Lasso": [{"alpha": a} for a in (0.001, 0.01, 0.1)],
    "Gradient Boosting": [{"n_estimators": n, "max_depth": d} for n in (100, 300) for d in (2, 3)],
}
DEFAULT = {"Ridge": {"alpha": 10.0}, "Lasso": {"alpha": 0.01}, "Gradient Boosting": {"n_estimators": 100, "max_depth": 2}}


# ---------------------------------------------------------------- data
def get_series(company_total, cfg):
    """Raw monthly positions per company for the 72 complete months (index 0 = Oct 2019)."""
    ct = company_total[company_total["role"] == "window"].sort_values(["Company", "Month"])
    months = [str(m) for m in pd.period_range(cfg["windows"]["complete_start"], cfg["windows"]["complete_end"], freq="M")]
    comps = [c["name"] for c in cfg["top10"]]
    Y = {}
    for c in comps:
        d = ct[ct.Company == c]
        assert list(d["Month"]) == months, f"{c}: months are not the 72 complete months"
        Y[c] = d["positions"].to_numpy(float)
    return comps, months, Y


def fold_bounds(fold):
    """(t_end, te0, te1): training targets are idx < t_end; test months are te0..te1-1 (12 months)."""
    t_end = (fold["train_fy"][1] - 2019) * 12
    return t_end, t_end, t_end + 12


def feats(y, o, h):
    """Features for forecasting month t=o+h from information up to month o only."""
    t = o + h
    moy = (t + 9) % 12 + 1  # idx 0 is October
    return [np.log1p(y[o]), np.log1p(y[o - 1]), np.log1p(y[o - 2]), np.log1p(y[o - 2:o + 1].mean()),
            np.log1p(y[o - 11:o + 1].mean()), np.log1p(y[t - 12]), np.sin(2 * np.pi * moy / 12), np.cos(2 * np.pi * moy / 12)]


def onehot(comps, c):
    v = np.zeros(len(comps)); v[comps.index(c)] = 1.0
    return v


def build_train(Y, comps, h, t_end):
    X, C, y, t = [], [], [], []
    for c in comps:
        for o in range(11, t_end - h):  # target o+h <= t_end-1
            X.append(feats(Y[c], o, h)); C.append(onehot(comps, c)); y.append(np.log1p(Y[c][o + h])); t.append(o + h)
    return np.array(X), np.array(C), np.array(y), np.array(t)


# ---------------------------------------------------------------- sklearn models
def _fit(kind, params, Xs, y, seed):
    if kind == "Ridge":
        m = Ridge(**params)
    elif kind == "Lasso":
        m = Lasso(max_iter=20000, **params)
    else:
        m = GradientBoostingRegressor(learning_rate=0.05, subsample=0.8, random_state=seed, **params)
    return m.fit(Xs, y)


def _design(Xnum, C, sc):
    return np.hstack([sc.transform(Xnum), C])


def fit_select(kind, Xnum, C, y, t, seed):
    """Choose hyper-parameters on the last 12 training target months (earlier months train), then refit on all."""
    best = DEFAULT[kind]
    val = t > t.max() - 12
    inn = ~val
    if inn.sum() >= 60 and val.sum() >= 20:
        sc = StandardScaler().fit(Xnum[inn])
        errs = []
        for p in GRIDS[kind]:
            m = _fit(kind, p, _design(Xnum[inn], C[inn], sc), y[inn], seed)
            pr = np.expm1(m.predict(_design(Xnum[val], C[val], sc)))
            errs.append(np.mean(np.abs(pr - np.expm1(y[val]))))
        best = GRIDS[kind][int(np.argmin(errs))]
    sc = StandardScaler().fit(Xnum)
    return _fit(kind, best, _design(Xnum, C, sc), y, seed), sc, best


def sk_predict(m, sc, Xnum, C):
    return np.maximum(np.expm1(m.predict(_design(Xnum, C, sc))), 0.0)


# ---------------------------------------------------------------- time-series models
def _ets(y):
    return ETSModel(y, error="add", trend="add", damped_trend=True, seasonal="add", seasonal_periods=12)


def ets_forecasts(ylog, t_end, te_idx):
    r = _ets(ylog[:t_end]).fit(disp=False)
    f12 = r.forecast(12)
    one = [float(_ets(ylog[:t]).smooth(r.params).forecast(1)[0]) for t in te_idx]
    return np.maximum(np.expm1(f12), 0), np.maximum(np.expm1(one), 0)


def sarima_forecasts(ylog, t_end, te_idx):
    r = SARIMAX(ylog[:t_end], order=(1, 0, 0), seasonal_order=(1, 0, 0, 12), trend="c").fit(disp=False)
    f12 = r.forecast(12)
    one = [float((r if t == t_end else r.append(ylog[t_end:t], refit=False)).forecast(1)[0]) for t in te_idx]
    return np.maximum(np.expm1(f12), 0), np.maximum(np.expm1(one), 0)


# ---------------------------------------------------------------- one fold
def run_fold(Y, comps, months, fold, seed=42, models=None, importance=None):
    models = models or ALL_MODELS
    t_end, te0, te1 = fold_bounds(fold)
    te_idx = list(range(te0, te1))
    rows = []

    def add(c, t, task, h, model, yhat):
        rows.append((c, months[t], fold["name"], fold["test_fy"], task, h, model, Y[c][t], float(yhat)))

    for c in comps:
        y = Y[c]
        for t in te_idx:
            add(c, t, "1-step", 1, "Naive", y[t - 1]); add(c, t, "1-step", 1, "Seasonal naive", y[t - 12])
            add(c, t, "1-step", 1, "3-month average", y[t - 3:t].mean())
            h = t - te0 + 1; o = te0 - 1
            add(c, t, "12-step", h, "Naive", y[o]); add(c, t, "12-step", h, "Seasonal naive", y[t - 12])
            add(c, t, "12-step", h, "3-month average", y[o - 2:o + 1].mean())

    for kind in [m for m in SK_MODELS if m in models]:
        for h in range(1, 13):
            Xtr, Ctr, ytr, ttr = build_train(Y, comps, h, t_end)
            assert ttr.max() < t_end
            m, sc, best = fit_select(kind, Xtr, Ctr, ytr, ttr, seed)
            if importance is not None and h == 1:
                coef = m.coef_ if kind != "Gradient Boosting" else m.feature_importances_
                for name, v in zip(NUM + [f"company:{c}" for c in comps], coef):
                    importance.append((fold["name"], kind, name, float(v)))
            o = te0 - 1; Xte = np.array([feats(Y[c], o, h) for c in comps]); Cte = np.array([onehot(comps, c) for c in comps])
            pr = sk_predict(m, sc, Xte, Cte)
            for c, p in zip(comps, pr):
                add(c, te0 + h - 1, "12-step", h, kind, p)
            if h == 1:  # rolling one-step: origin t-1 uses actuals
                Xr, Cr, cc = [], [], []
                for c in comps:
                    for t in te_idx:
                        Xr.append(feats(Y[c], t - 1, 1)); Cr.append(onehot(comps, c)); cc.append((c, t))
                pr = sk_predict(m, sc, np.array(Xr), np.array(Cr))
                for (c, t), p in zip(cc, pr):
                    add(c, t, "1-step", 1, kind, p)

    for kind, fn in [(k, f) for k, f in (("ETS", ets_forecasts), ("SARIMA", sarima_forecasts)) if k in models]:
        for c in comps:
            ylog = np.log1p(Y[c])
            try:
                f12, one = fn(ylog, t_end, te_idx)
            except Exception as e:  # recorded in FALLBACKS (tests require it to be empty)
                FALLBACKS.append((c, fold["name"], kind, repr(e)))
                f12 = np.repeat(Y[c][te0 - 1], 12); one = np.array([Y[c][t - 1] for t in te_idx])
            for k, t in enumerate(te_idx):
                add(c, t, "12-step", k + 1, kind, f12[k]); add(c, t, "1-step", 1, kind, one[k])

    df = pd.DataFrame(rows, columns=["Company", "Month", "fold", "test_fy", "task", "horizon", "model", "y", "yhat"])
    if all(m in models for m in ENSEMBLE_MEMBERS):
        key = ["Company", "Month", "fold", "test_fy", "task", "horizon"]
        sub = df[df.model.isin(ENSEMBLE_MEMBERS)].copy(); sub["l"] = np.log1p(sub.yhat)
        ens = sub.groupby(key).agg(y=("y", "first"), l=("l", "mean")).reset_index()
        ens["yhat"] = np.expm1(ens.l); ens["model"] = ENSEMBLE
        df = pd.concat([df, ens[df.columns]], ignore_index=True)
    return df


# ---------------------------------------------------------------- scoring
def score_preds(preds, Y, cfg):
    scale = {}
    for fold in cfg["folds"]:
        t_end = fold_bounds(fold)[0]
        for c, y in Y.items():
            scale[(c, fold["name"])] = E.mase_scale(y[:t_end])
    out = []
    for (c, f, task, model), g in preds.groupby(["Company", "fold", "task", "model"], sort=False):
        y, p = g.y.to_numpy(), g.yhat.to_numpy()
        out.append({"Company": c, "fold": f, "test_fy": g.test_fy.iloc[0], "task": task, "model": model, "n": len(g),
                    "MAE": E.mae(y, p), "sMAPE": E.smape(y, p), "WAPE": E.wape(y, p), "MASE": E.mae(y, p) / scale[(c, f)]})
    return pd.DataFrame(out)


def yearly_scores(preds):
    """12-step only: sum the 12 monthly forecasts to the fiscal year and compare with the actual year."""
    g = preds[preds.task == "12-step"].groupby(["Company", "fold", "test_fy", "model"]).agg(y=("y", "sum"), yhat=("yhat", "sum"), n=("y", "size")).reset_index()
    assert (g.n == 12).all()
    g["error_%"] = (g.yhat - g.y) / g.y * 100
    return g


def portfolio_scores(preds):
    """Score the sum over the 10 companies (total demand of the group) per month."""
    p = preds.groupby(["task", "fold", "test_fy", "model", "Month"]).agg(y=("y", "sum"), yhat=("yhat", "sum")).reset_index()
    out = []
    for (task, f, fy, m), g in p.groupby(["task", "fold", "test_fy", "model"], sort=False):
        out.append({"task": task, "fold": f, "test_fy": fy, "model": m, "MAE": E.mae(g.y.values, g.yhat.values),
                    "sMAPE": E.smape(g.y.values, g.yhat.values), "WAPE": E.wape(g.y.values, g.yhat.values),
                    "year_error_%": (g.yhat.sum() - g.y.sum()) / g.y.sum() * 100 if task == "12-step" else np.nan})
    return pd.DataFrame(out)


def run_all(cfg, company_total, out_dir=None, seed=42):
    FALLBACKS.clear()
    comps, months, Y = get_series(company_total, cfg)
    imp = []
    preds = pd.concat([run_fold(Y, comps, months, f, seed=seed, importance=imp if f["name"] == cfg["folds"][-1]["name"] else None)
                       for f in cfg["folds"]], ignore_index=True)
    scores, yearly, port = score_preds(preds, Y, cfg), yearly_scores(preds), portfolio_scores(preds)
    importance = pd.DataFrame(imp, columns=["fold", "model", "feature", "value"])
    assert not FALLBACKS, f"time-series fits failed: {FALLBACKS[:3]}"   # check before anything is written to disk
    if out_dir is not None:
        from pathlib import Path
        out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
        preds.round(3).to_csv(out / "predictions.csv", index=False); scores.round(4).to_csv(out / "scores.csv", index=False)
        yearly.round(3).to_csv(out / "yearly_totals.csv", index=False); port.round(4).to_csv(out / "portfolio_scores.csv", index=False)
        importance.round(5).to_csv(out / "feature_importance.csv", index=False)
    return preds, scores, yearly, port, importance
