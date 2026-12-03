"""Phase 6 runner: python -m src.run_phase6  (needs results/phase3/predictions.csv). Writes results/phase6/*.csv."""
from pathlib import Path

import numpy as np
import pandas as pd

from . import churn as C
from . import models as M
from . import panels as P
from . import split as SP
from . import targetb as T

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results" / "phase6"

RULES = pd.DataFrame([
    ("Rising", "Hire", "Open requisitions and recruit; plan training for the extra headcount."),
    ("Stable", "Hold", "Keep headcount; replace leavers only."),
    ("Declining", "Reskill", "Move people toward Rising stacks; do not add headcount."),
    ("Uncertain", "Hold and review", "The two routes disagree: keep current staffing and re-check next quarter."),
], columns=["market_call", "action", "what_it_means"])


def run(save=True, seed=42):
    cfg = P.load_config(str(ROOT / "config.yaml"))
    mk = pd.read_csv(ROOT / "data/processed/panels/market_panel.csv")
    cp = pd.read_csv(ROOT / "data/processed/panels/company_panel.csv")
    p3 = pd.read_csv(ROOT / "results/phase3/predictions.csv")
    M.FALLBACKS.clear()          # route (a) and the FY2026 call fit ETS / SARIMA on stack series; failures are checked below
    R = {}

    # ---- Target B
    groups, months, Y, total = T.stack_series(mk, cfg)
    R["groups"], R["months"], R["Y"], R["total"] = groups, months, Y, total
    lab = T.growth_labels(Y, groups); R["labels"] = lab
    R["balance"] = T.class_balance(Y, groups)
    preds, nx = T.route_a(Y, groups, months, cfg, seed)
    a = T.score_route_a(lab, nx); b = T.route_b(Y, groups, total, lab, seed=seed)
    allr = pd.concat([a, b, T.baselines(lab)], ignore_index=True)
    R["target_b"] = allr; R["scores_b"] = T.score_labels(allr)
    R["confusions"] = {m: T.confusion(allr, m) for m in allr.model.unique()}
    R["combined"] = T.combine_routes(a, b)
    sens = []                                          # threshold sensitivity (labels and route (a) calls re-cut at each threshold)
    for th in (0.05, 0.10, 0.15):
        l2 = T.growth_labels(Y, groups, th=th)
        a2 = T.score_route_a(l2, nx, th); b2 = T.route_b(Y, groups, total, l2, th=th, seed=seed)
        s = T.score_labels(pd.concat([a2, b2, T.baselines(l2)], ignore_index=True)); s.insert(0, "threshold", f"+-{int(th * 100)}%")
        sens.append(s)
    R["sensitivity"] = pd.concat(sens, ignore_index=True)

    # ---- the FY2026 call (origin Sep 2025) and the partial check on Jul-Sep 2026
    fa, fb, fc = T.fy2026_call(Y, groups, total, months, seed=seed)
    R["fy2026_a"], R["fy2026_b"] = fa, fb
    agree = fa[fa.model == M.ENSEMBLE].set_index("stack").pred_label.to_frame("A").join(
        fb[fb.model == "Logistic regression"].set_index("stack").pred_label.rename("B"))
    agree["call"] = np.where(agree.A == agree.B, agree.A, "Uncertain")
    ms = mk[(mk.level == "stack")]
    q = lambda mm: ms[ms.Month.isin(mm)].groupby("StackGroup").positions.sum()
    q26 = q(["2026-07", "2026-08", "2026-09"]); q25 = q(["2025-07", "2025-08", "2025-09"])
    agree["actual_JulSep_2026_vs_2025"] = (q26 / q25 - 1).reindex(agree.index)
    pf = fc[fc.model == "Ridge"].query("h >= 10").groupby("Company").yhat.sum()
    agree["ridge_forecast_JulSep_2026_vs_2025"] = (pf / q25.reindex(pf.index) - 1).reindex(agree.index)
    agree["actual_quarter_label"] = agree.actual_JulSep_2026_vs_2025.map(lambda v: T.label(v))
    R["fy2026_call"] = agree.reset_index()
    R["calls"] = agree.call.to_dict()

    # ---- company x stack
    comps, stacks, mm, Z = SP.company_stack_series(cp, cfg)
    R["Z"], R["stacks"], R["comps"] = Z, stacks, comps
    cells = pd.concat([SP.topdown(Z, comps, stacks, p3, m).assign(model=m) for m in ("Ridge", M.ENSEMBLE)], ignore_index=True)
    R["cells"] = cells
    R["cell_scores"] = pd.concat([SP.score_cells(g).assign(model=m) for m, g in cells.groupby("model")], ignore_index=True)
    R["mix_shift"] = SP.mix_shift(Z, comps, stacks)
    R["exposure"] = SP.exposure(Z, comps, stacks, R["calls"])

    # ---- churn proxy
    monthly = pd.read_csv(ROOT / "data/processed/h1b/workforce_demand_monthly.csv.gz", keep_default_na=False, na_values=[""],
                          usecols=["Client Key", "Month", "Stack", "Resource Count (worker positions)", "LCA Filings", "New Employment Positions"])
    monthly = monthly[monthly.Month <= cfg["windows"]["complete_end"]]
    t = C.features(C.client_year_table(monthly)); R["client_table"] = t
    bal = [{"fiscal_year": y, "clients_10plus": len(C.eligible(t, y)), "at_risk_next_year": int(C.eligible(t, y).at_risk.sum()),
            "share_at_risk": float(C.eligible(t, y).at_risk.mean())} for y in range(2021, 2025)]
    R["churn_balance"] = pd.DataFrame(bal)
    R["churn_scores"], R["churn_scored"] = C.walk_forward(t, seed)
    latest = C.score_latest(t, seed); R["churn_latest"] = latest
    key = {c["name"]: c["pattern"] for c in cfg["top10"]}
    R["churn_top10"] = pd.concat([latest[latest["Client Key"].str.contains(p, regex=True, na=False)].assign(Company=n)
                                  for n, p in key.items()])[["Company", "Client Key", "pos", "growth_log", "risk"]]
    R["rules"] = RULES
    assert not M.FALLBACKS, f"time-series fits failed: {M.FALLBACKS[:3]}"
    if save:
        OUT.mkdir(parents=True, exist_ok=True)
        for k in ("balance", "scores_b", "sensitivity", "fy2026_call", "cell_scores", "mix_shift", "exposure", "churn_balance", "churn_scores", "rules"):
            R[k].round(4).to_csv(OUT / f"{k}.csv", index=False)
        R["target_b"].round(4).to_csv(OUT / "target_b_predictions.csv", index=False)
        R["cells"].round(2).to_csv(OUT / "company_stack_cells.csv", index=False)
        pd.concat([R["fy2026_a"].assign(route="a"), R["fy2026_b"].assign(route="b")]).round(4).to_csv(OUT / "fy2026_routes.csv", index=False)
        R["churn_latest"].sort_values("risk", ascending=False).head(200)[["Client Key", "pos", "growth_log", "risk"]].round(4).to_csv(OUT / "churn_top200_risk_fy2025.csv", index=False)
        R["churn_top10"].round(4).to_csv(OUT / "churn_top10_companies.csv", index=False)
    return R


if __name__ == "__main__":
    r = run()
    print(r["scores_b"].round(3).to_string()); print(r["fy2026_call"].round(3).to_string()); print(r["churn_scores"].round(3).to_string())
