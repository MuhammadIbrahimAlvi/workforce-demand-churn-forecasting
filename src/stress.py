"""Phase 5: 2026 stress test. Train on FY2020 to FY2025 (72 months, up to Sep 2025) and forecast Jul to Sep 2026.

Oct 2025 to Jun 2026 is not in the data, so the forecast origin is September 2025 and Jul, Aug, Sep 2026 are
horizons 10, 11 and 12. The 2026 actuals are used only to score the forecasts, never to fit them.
"""
import numpy as np
import pandas as pd

from . import evaluate as E
from . import models as M

T_END = 72          # training targets are idx < 72 (Oct 2019 .. Sep 2025)
ORIGIN = 71         # September 2025
H_STRESS = (10, 11, 12)
MONTHS_26 = ["2026-07", "2026-08", "2026-09"]


def get_actuals_2026(company_total, comps):
    s = company_total[company_total["role"] == "stress_2026"]
    return {c: s[s.Company == c].sort_values("Month")["positions"].to_numpy(float) for c in comps}


def stress_forecasts(Y, comps, seed=42, full_year=False):
    """Long table Company, Month, h, model, yhat for horizons 10-12 (or 1-12 when full_year=True)."""
    hs = list(range(1, 13)) if full_year else list(H_STRESS)
    mon = lambda h: str(pd.Period("2019-10", "M") + (ORIGIN + h))  # h=1 -> 2025-10 ... h=10 -> 2026-07
    rows = []
    for c in comps:
        y = Y[c]
        for h in hs:
            t = ORIGIN + h
            rows += [(c, mon(h), h, "Naive", y[ORIGIN]), (c, mon(h), h, "Seasonal naive", y[t - 12]),
                     (c, mon(h), h, "3-month average", y[ORIGIN - 2:ORIGIN + 1].mean())]
    for kind in M.SK_MODELS:
        for h in hs:
            Xtr, Ctr, ytr, ttr = M.build_train(Y, comps, h, T_END)
            assert ttr.max() < T_END
            m, sc, _ = M.fit_select(kind, Xtr, Ctr, ytr, ttr, seed)
            Xte = np.array([M.feats(Y[c], ORIGIN, h) for c in comps]); Cte = np.array([M.onehot(comps, c) for c in comps])
            for c, p in zip(comps, M.sk_predict(m, sc, Xte, Cte)):
                rows.append((c, mon(h), h, kind, p))
    for kind, fn in (("ETS", M.ets_forecasts), ("SARIMA", M.sarima_forecasts)):
        for c in comps:
            try:
                f12, _ = fn(np.log1p(Y[c]), T_END, [])
            except Exception as e:  # same rule as Phase 3: record it (callers assert M.FALLBACKS is empty), use naive
                M.FALLBACKS.append((c, "stress", kind, repr(e)))
                f12 = np.repeat(Y[c][ORIGIN], 12)
            for h in hs:
                rows.append((c, mon(h), h, kind, f12[h - 1]))
    df = pd.DataFrame(rows, columns=["Company", "Month", "h", "model", "yhat"])
    sub = df[df.model.isin(M.ENSEMBLE_MEMBERS)].assign(l=lambda d: np.log1p(d.yhat))
    ens = sub.groupby(["Company", "Month", "h"]).l.mean().apply(np.expm1).reset_index(name="yhat"); ens["model"] = M.ENSEMBLE
    return pd.concat([df, ens[df.columns]], ignore_index=True)


def interval_offsets(phase3_preds, q=(0.10, 0.90), horizons=H_STRESS):
    """Empirical quantiles of log-errors of the 12-step forecasts at the same horizons in the Phase 3 folds, per model."""
    p = phase3_preds[(phase3_preds.task == "12-step") & phase3_preds.horizon.isin(horizons)].copy()
    p["r"] = np.log1p(p.y) - np.log1p(p.yhat)
    return p.groupby("model").r.quantile(list(q)).unstack().rename(columns={q[0]: "lo", q[1]: "hi"})


def add_intervals(fc, offsets):
    out = fc.merge(offsets, left_on="model", right_index=True, how="left")
    out["lo"] = np.expm1(np.log1p(out.yhat) + out.lo).clip(lower=0)
    out["hi"] = np.expm1(np.log1p(out.yhat) + out.hi)
    return out


def score_stress(fc, actual):
    rows = []
    for (c, model), g in fc.groupby(["Company", "model"]):
        g = g.sort_values("h"); y = actual[c]
        rows.append({"Company": c, "model": model, "actual": y.sum(), "forecast": g.yhat.sum(), "MAE": E.mae(y, g.yhat.values),
                     "sMAPE": E.smape(y, g.yhat.values), "error_%": (g.yhat.sum() - y.sum()) / max(y.sum(), 1) * 100})
    return pd.DataFrame(rows)


def scenarios(fy_forecast, stress_fc, actual, model="Ridge"):
    """Whole-FY2026 range per company from the model's no-policy-break forecast F (12 months from Sep 2025).
    recovers: FY2026 = F. persists: F times the shortfall ratio seen in Jul-Sep 2026 (actual / forecast) for the whole year."""
    rows = []
    for c, y in actual.items():
        F = fy_forecast[(fy_forecast.Company == c) & (fy_forecast.model == model)].yhat.sum()
        f3 = stress_fc[(stress_fc.Company == c) & (stress_fc.model == model)].yhat.sum()
        ratio = y.sum() / max(f3, 1.0)
        rows.append({"Company": c, "model": model, "FY2026 forecast, no policy break (hiring recovers)": F,
                     "Jul-Sep 2026 actual / forecast": ratio, "FY2026 if drop persists": F * min(ratio, 1.0)})
    return pd.DataFrame(rows)


def run_stress(cfg, company_total, phase3_preds, out_dir=None):
    M.FALLBACKS.clear()
    comps, months, Y = M.get_series(company_total, cfg)
    actual = get_actuals_2026(company_total, comps)
    fc = add_intervals(stress_forecasts(Y, comps, seed=cfg["seed"]), interval_offsets(phase3_preds))
    fc["actual"] = [actual[c][MONTHS_26.index(m)] for c, m in zip(fc.Company, fc.Month)]
    fc["inside_80"] = (fc.actual >= fc.lo) & (fc.actual <= fc.hi)
    scores = score_stress(fc, actual)
    full = stress_forecasts(Y, comps, seed=cfg["seed"], full_year=True)
    scen = scenarios(full, fc, actual)
    assert not M.FALLBACKS, f"time-series fits failed: {M.FALLBACKS[:3]}"
    if out_dir is not None:
        from pathlib import Path
        out = Path(out_dir); out.mkdir(parents=True, exist_ok=True)
        fc.round(3).to_csv(out / "stress_forecasts.csv", index=False); scores.round(3).to_csv(out / "stress_scores.csv", index=False)
        scen.round(3).to_csv(out / "scenarios_fy2026.csv", index=False); full.round(3).to_csv(out / "fy2026_forecast_no_policy_break.csv", index=False)
    return fc, scores, scen, full
