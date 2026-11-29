"""Run Phases 3-4 end to end: python -m src.run_models"""
import time

import pandas as pd

from . import models as M
from . import panels as P


def main(cfg_path="config.yaml"):
    cfg = P.load_config(cfg_path)
    company = pd.read_csv(cfg["data"]["panel_dir"] + "/company_panel.csv")
    t = time.time()
    preds, scores, yearly, port, imp = M.run_all(cfg, company[company.level == "company_total"], out_dir="results/phase3", seed=cfg["seed"])
    print(f"done in {time.time() - t:.0f}s: {len(preds):,} forecasts, {len(scores)} score rows")
    print(scores.groupby(["task", "model"])[["MAE", "sMAPE", "MASE"]].mean().round(2))


if __name__ == "__main__":
    main()
