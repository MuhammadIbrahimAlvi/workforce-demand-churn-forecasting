"""Data access for the dashboard. The app only reads files saved by Phases 1 to 7; it never trains a model."""
import sys
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from src import evaluate as E  # noqa: E402  (same metric definitions as the reported results)

RES = ROOT / "results"
AVG = "Average of Ridge, GBM, ETS, SARIMA"
NEXT_MONTH_MODELS = ["Ridge", AVG, "Naive"]

FILES = {
    "panel": ROOT / "data/processed/panels/company_panel.csv",
    "preds": RES / "phase3/predictions.csv",
    "yearly": RES / "phase3/yearly_totals.csv",
    "sum1": RES / "phase3/summary_1step.csv",
    "sum12": RES / "phase3/summary_12step.csv",
    "stress": RES / "phase5/stress_forecasts.csv",
    "stress_company": RES / "phase5/by_company_ridge.csv",
    "scen": RES / "phase5/scenarios_table.csv",
    "calls": RES / "phase6/fy2026_call.csv",
    "routes": RES / "phase6/fy2026_routes.csv",
    "rules": RES / "phase6/rules.csv",
    "exposure": RES / "phase6/exposure.csv",
    "scores_b": RES / "phase6/scores_b.csv",
    "sens": RES / "phase6/sensitivity.csv",
    "risk": RES / "phase6/churn_top200_risk_fy2025.csv",
    "risk_top10": RES / "phase6/churn_top10_companies.csv",
    "churn_scores": RES / "phase6/churn_scores.csv",
    "churn_balance": RES / "phase6/churn_balance.csv",
    "cell_scores": RES / "phase6/cell_scores.csv",
}


def _signature():
    """File modification times: a re-run of the pipeline changes them, so the cache below reloads."""
    return tuple((k, p.stat().st_mtime) for k, p in FILES.items())


@lru_cache(maxsize=1)
def _load(signature):
    d = {k: pd.read_csv(p) for k, p in FILES.items() if k != "panel"}
    cp = pd.read_csv(FILES["panel"])
    d["history"] = cp[cp.level == "company_total"][["Company", "Month", "positions", "role"]].copy()
    return d


def load():
    return _load(_signature())


def companies(d):
    return list(d["scen"].Company)


def headline(d):
    """Numbers for the overview cards."""
    sc = d["stress_company"]
    a25, a26 = sc["Jul-Sep 2025"].sum(), sc["Jul-Sep 2026"].sum()
    ridge_fc = sc["Ridge expected"].sum()
    s1 = d["sum1"].sort_values("sMAPE").iloc[0]
    return {"fy2025_total": float(d["scen"]["FY2025 actual"].sum()), "q_2025": float(a25), "q_2026": float(a26),
            "q_change_pct": float((a26 / a25 - 1) * 100), "ridge_q_forecast": float(ridge_fc),
            "ridge_too_high_pct": float((ridge_fc / a26 - 1) * 100),
            "recovers_total": float(d["scen"].recovers.sum()), "persists_total": float(d["scen"].persists.sum()),
            "best_model": s1.model, "best_smape": float(s1.sMAPE),
            "naive_smape": float(d["sum1"].set_index("model").loc["Naive", "sMAPE"])}


def portfolio_history(d):
    """Monthly total of the ten consultancies (complete window and the Jul-Sep 2026 quarter)."""
    h = d["history"].groupby(["Month", "role"], as_index=False).positions.sum()
    h["date"] = pd.to_datetime(h.Month + "-01")
    return h.sort_values("date")


def history_for(d, company):
    h = d["history"][d["history"].Company == company].copy()
    h["date"] = pd.to_datetime(h.Month + "-01")
    return h.sort_values("date")


def test_predictions(d, company, model):
    p = d["preds"]
    p = p[(p.Company == company) & (p.task == "1-step") & (p.model == model)].copy()
    p["date"] = pd.to_datetime(p.Month + "-01")
    return p.sort_values("date")


def stress_for(d, company, model="Ridge"):
    s = d["stress"][(d["stress"].Company == company) & (d["stress"].model == model)].copy()
    s["date"] = pd.to_datetime(s.Month + "-01")
    return s.sort_values("date")


def yearly_for(d, company):
    y = d["yearly"]
    return y[(y.Company == company) & y.model.isin(NEXT_MONTH_MODELS)][["test_fy", "model", "y", "yhat", "error_%"]].sort_values(["test_fy", "model"])


def next_month_errors(d, company=None, models=("Naive", "Ridge", AVG)):
    """MAE and sMAPE of the next-month forecasts over the three test years, with the project's own metric functions."""
    p = d["preds"]
    p = p[(p.task == "1-step") & p.model.isin(models)]
    if company is not None:
        p = p[p.Company == company]
    keys = ["model"] if company is not None else ["Company", "model"]
    rows = [{**dict(zip(keys, k if isinstance(k, tuple) else (k,))),
             "MAE (positions)": E.mae(g.y.to_numpy(), g.yhat.to_numpy()), "sMAPE %": E.smape(g.y.to_numpy(), g.yhat.to_numpy())}
            for k, g in p.groupby(keys)]
    return pd.DataFrame(rows)


def hardest_companies(d, model="Ridge", n=2):
    """Companies with the highest next-month sMAPE for the given model."""
    e = next_month_errors(d, models=(model,))
    return list(e.sort_values("sMAPE %", ascending=False).Company.head(n))


def call_check(d):
    """How the firm FY2026 stack calls compare with the Jul-Sep 2026 quarter."""
    c = d["calls"]
    firm = c[c.call != "Uncertain"]
    hit = firm.call == firm.actual_quarter_label
    missed = firm[~hit]
    return {"n_firm": int(len(firm)), "n_match": int(hit.sum()),
            "missed": [(r.stack, r.call, r.actual_quarter_label, float(r.actual_JulSep_2026_vs_2025)) for r in missed.itertuples()]}


def churn_auc_range(d, model="Logistic regression"):
    s = d["churn_scores"]
    s = s[s.model == model].AUC
    return float(s.min()), float(s.max())
