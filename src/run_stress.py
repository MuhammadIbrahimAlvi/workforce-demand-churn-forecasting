"""Run Phase 5: python -m src.run_stress   (needs results/phase3/predictions.csv from src.run_models)"""
import pandas as pd

from . import panels as P
from . import stress as S


def main(cfg_path="config.yaml"):
    cfg = P.load_config(cfg_path)
    co = pd.read_csv(cfg["data"]["panel_dir"] + "/company_panel.csv")
    p3 = pd.read_csv("results/phase3/predictions.csv")
    fc, scores, scen, full = S.run_stress(cfg, co[co.level == "company_total"], p3, out_dir="results/phase5")
    t = scores.groupby("model").agg(actual=("actual", "sum"), forecast=("forecast", "sum"), sMAPE=("sMAPE", "mean"))
    t["total_error_%"] = (t.forecast / t.actual - 1) * 100
    print(t.round(1))


if __name__ == "__main__":
    main()
