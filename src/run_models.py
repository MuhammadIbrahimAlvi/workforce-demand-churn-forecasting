"""Run Phases 3-4 end to end: python -m src.run_models   (works from any folder: paths are resolved from the project root)"""
import time
from pathlib import Path

import pandas as pd

from . import models as M
from . import panels as P

ROOT = Path(__file__).resolve().parents[1]


def main(cfg_path=ROOT / "config.yaml"):
    cfg = P.load_config(cfg_path)
    company = pd.read_csv(ROOT / cfg["data"]["panel_dir"] / "company_panel.csv")
    t = time.time()
    preds, scores, yearly, port, imp = M.run_all(cfg, company[company.level == "company_total"], out_dir=ROOT / "results/phase3", seed=cfg["seed"])
    print(f"done in {time.time() - t:.0f}s: {len(preds):,} forecasts, {len(scores)} score rows")
    print(scores.groupby(["task", "model"])[["MAE", "sMAPE", "MASE"]].mean().round(2))


if __name__ == "__main__":
    main()
