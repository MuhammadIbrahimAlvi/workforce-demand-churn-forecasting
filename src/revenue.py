"""Phase 7 (optional): does parent-company revenue help the next-month and yearly forecasts?

Annual revenue (public pages, see data/external/revenue_annual.csv) enters the pooled Ridge model as two features: the log of the
latest annual revenue known at the forecast origin and its log growth over the year before. 'Known' means the fiscal year ended at
least REPORT_LAG months before the origin month (results are published about then). Both models (with and without revenue) are
trained on the same companies, so the only difference is the two extra columns. Companies without a full public series
(Compunnel is private; TCS misses FY2019-20) are left out of this test.
"""
import numpy as np
import pandas as pd

from . import evaluate as E
from . import models as M

REPORT_LAG = 3
START = pd.Period("2019-10", "M")


def load_revenue(path):
    r = pd.read_csv(path)
    r["end"] = pd.PeriodIndex(r.fiscal_year_end, freq="M")
    return r


def revenue_table(rev, comps):
    return {c: rev[rev.Company == c].set_index("end").revenue.sort_index() for c in comps if c in set(rev.Company)}


def rev_feats(series, o):
    """(log level, log growth) of the latest annual revenue known at origin index o (idx 0 = Oct 2019)."""
    m = START + o
    known = series[[e + REPORT_LAG <= m for e in series.index]]
    e = known.index[-1]
    prev = e - 12
    assert prev in series.index, (e, prev)
    assert e + REPORT_LAG <= m
    return [np.log(series[e]), np.log(series[e]) - np.log(series[prev])]


def complete_companies(rev, comps, last_origin=70):
    ok = []
    for c, s in revenue_table(rev, comps).items():
        try:
            for o in range(0, last_origin + 1):
                rev_feats(s, o)
            ok.append(c)
        except (AssertionError, IndexError):
            pass
    return ok


def build_train(Y, comps, R, h, t_end, use_rev):
    X, C, y, t = [], [], [], []
    for c in comps:
        for o in range(11, t_end - h):
            f = M.feats(Y[c], o, h) + (rev_feats(R[c], o) if use_rev else [])
            X.append(f); C.append(M.onehot(comps, c)); y.append(np.log1p(Y[c][o + h])); t.append(o + h)
    return np.array(X), np.array(C), np.array(y), np.array(t)


def run_fold(Y, comps, months, R, fold, use_rev, seed=42):
    t_end, te0, te1 = M.fold_bounds(fold)
    rows = []
    for h in range(1, 13):
        Xtr, Ctr, ytr, ttr = build_train(Y, comps, R, h, t_end, use_rev)
        assert ttr.max() < t_end
        m, sc, _ = M.fit_select("Ridge", Xtr, Ctr, ytr, ttr, seed)
        o = te0 - 1
        ex = lambda c, oo: (rev_feats(R[c], oo) if use_rev else [])
        Xte = np.array([M.feats(Y[c], o, h) + ex(c, o) for c in comps]); Cte = np.array([M.onehot(comps, c) for c in comps])
        for c, p in zip(comps, M.sk_predict(m, sc, Xte, Cte)):
            rows.append((c, months[te0 + h - 1], fold["name"], "12-step", h, Y[c][te0 + h - 1], p))
        if h == 1:
            Xr, Cr, key = [], [], []
            for c in comps:
                for t in range(te0, te1):
                    Xr.append(M.feats(Y[c], t - 1, 1) + ex(c, t - 1)); Cr.append(M.onehot(comps, c)); key.append((c, t))
            for (c, t), p in zip(key, M.sk_predict(m, sc, np.array(Xr), np.array(Cr))):
                rows.append((c, months[t], fold["name"], "1-step", 1, Y[c][t], p))
    return pd.DataFrame(rows, columns=["Company", "Month", "fold", "task", "horizon", "y", "yhat"])


def compare(Y, comps, months, R, cfg, seed=42):
    out = []
    for use in (False, True):
        p = pd.concat([run_fold(Y, comps, months, R, f, use, seed) for f in cfg["folds"]], ignore_index=True)
        p["model"] = "Ridge + revenue" if use else "Ridge (same companies)"
        out.append(p)
    return pd.concat(out, ignore_index=True)


def score(p):
    rows = []
    for (task, fold, model), g in p.groupby(["task", "fold", "model"]):
        rows.append({"task": task, "fold": fold, "model": model, "MAE": E.mae(g.y, g.yhat), "sMAPE": E.smape(g.y, g.yhat), "WAPE": E.wape(g.y, g.yhat)})
    d = pd.DataFrame(rows)
    allf = []
    for (task, model), g in p.groupby(["task", "model"]):
        allf.append({"task": task, "fold": "all", "model": model, "MAE": E.mae(g.y, g.yhat), "sMAPE": E.smape(g.y, g.yhat), "WAPE": E.wape(g.y, g.yhat)})
    return pd.concat([d, pd.DataFrame(allf)], ignore_index=True)


def by_company(p):
    rows = []
    for (task, c, model), g in p.groupby(["task", "Company", "model"]):
        rows.append({"task": task, "Company": c, "model": model, "MAE": E.mae(g.y, g.yhat)})
    d = pd.DataFrame(rows).pivot_table(index=["task", "Company"], columns="model", values="MAE").reset_index()
    d["change_%"] = (d["Ridge + revenue"] / d["Ridge (same companies)"] - 1) * 100
    return d
