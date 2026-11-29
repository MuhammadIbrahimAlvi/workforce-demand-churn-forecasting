"""Data access for the dashboard. The app only reads files saved by Phases 1 to 7; it never trains a model."""
from functools import lru_cache
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
AVG = "Average of Ridge, GBM, ETS, SARIMA"
NEXT_MONTH_MODELS = ["Ridge", AVG, "Naive"]


@lru_cache(maxsize=1)
def load():
    d = {}
    cp = pd.read_csv(ROOT / "data/processed/panels/company_panel.csv")
    d["history"] = cp[cp.level == "company_total"][["Company", "Month", "positions", "role"]].copy()
    d["preds"] = pd.read_csv(RES / "phase3/predictions.csv")
    d["yearly"] = pd.read_csv(RES / "phase3/yearly_totals.csv")
    d["sum1"] = pd.read_csv(RES / "phase3/summary_1step.csv")
    d["sum12"] = pd.read_csv(RES / "phase3/summary_12step.csv")
    d["stress"] = pd.read_csv(RES / "phase5/stress_forecasts.csv")
    d["stress_company"] = pd.read_csv(RES / "phase5/by_company_ridge.csv")
    d["scen"] = pd.read_csv(RES / "phase5/scenarios_table.csv")
    d["calls"] = pd.read_csv(RES / "phase6/fy2026_call.csv")
    d["routes"] = pd.read_csv(RES / "phase6/fy2026_routes.csv")
    d["rules"] = pd.read_csv(RES / "phase6/rules.csv")
    d["exposure"] = pd.read_csv(RES / "phase6/exposure.csv")
    d["scores_b"] = pd.read_csv(RES / "phase6/scores_b.csv")
    d["sens"] = pd.read_csv(RES / "phase6/sensitivity.csv")
    d["risk"] = pd.read_csv(RES / "phase6/churn_top200_risk_fy2025.csv")
    d["risk_top10"] = pd.read_csv(RES / "phase6/churn_top10_companies.csv")
    d["churn_scores"] = pd.read_csv(RES / "phase6/churn_scores.csv")
    d["churn_balance"] = pd.read_csv(RES / "phase6/churn_balance.csv")
    d["cell_scores"] = pd.read_csv(RES / "phase6/cell_scores.csv")
    return d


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
    return y[(y.Company == company) & y.model.isin(["Ridge", AVG, "Naive"])][["test_fy", "model", "y", "yhat", "error_%"]].sort_values(["test_fy", "model"])
