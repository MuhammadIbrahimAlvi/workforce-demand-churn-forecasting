"""Phase 1: build the market and company panels with leak-free features.

Row = entity x month. Target = positions in that month. Every feature uses months strictly before it
(lag 1 or earlier), so the model never sees the month it predicts. Gap months (no DOL data) are removed
from the panel and appear as NaN inside lags/rolling windows; they are never filled with zeros.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

RC = "Resource Count (worker positions)"
LEVELS = ["Junior", "Mid", "Senior", "Architect", "Management", "Unspecified"]


def load_config(path="config.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_monthly(cfg):
    m = pd.read_csv(cfg["data"]["monthly_file"], keep_default_na=False, na_values=[""])
    m["Month"] = pd.PeriodIndex(m["Month"], freq="M")
    m = m.rename(columns={RC: "pos", "LCA Filings": "filings", "New Employment Positions": "new_pos"})
    groups = cfg["stack_groups"]
    inv = {s: g for g, ss in groups.items() for s in ss}
    m["StackGroup"] = m["Stack"].map(lambda s: inv.get(s, s))
    return m


def assign_companies(m, cfg):
    pats = [(c["name"], re.compile(c["pattern"])) for c in cfg["top10"]]
    cache = {}
    for key in m["Client Key"].unique():
        cache[key] = next((n for n, p in pats if p.search(key)), None)
    out = m.assign(Company=m["Client Key"].map(cache))
    return out.dropna(subset=["Company"])


def month_calendar(cfg):
    w = cfg["windows"]
    full = pd.period_range(w["complete_start"], w["stress_end"], freq="M")
    observed = list(pd.period_range(w["complete_start"], w["complete_end"], freq="M")) + \
        list(pd.period_range(w["stress_start"], w["stress_end"], freq="M"))
    return full, set(observed)


def _entity_frame(raw, keys):
    """Aggregate to entity x month. keys=[] means a single total series."""
    g = raw.assign(_all="ALL").groupby((keys or ["_all"]) + ["Month"])
    base = g.agg(positions=("pos", "sum"), filings=("filings", "sum"), new_pos=("new_pos", "sum"),
                 n_employers=("Client Key", "nunique"))
    lv = raw.assign(_all="ALL").pivot_table(index=(keys or ["_all"]) + ["Month"], columns="Designation Level",
                                            values="pos", aggfunc="sum", fill_value=0)
    lv = lv.reindex(columns=LEVELS, fill_value=0).add_prefix("lvl_")
    return base.join(lv)


def make_panel(raw, keys, cfg):
    """keys: entity columns, e.g. ['StackGroup'] or ['Company','StackGroup'] or ['Company'] or []."""
    full, observed = month_calendar(cfg)
    f = cfg["features"]
    base = _entity_frame(raw, keys)
    ekeys = keys or ["_all"]
    value_cols = ["positions", "filings", "new_pos", "n_employers"] + [c for c in base.columns if c.startswith("lvl_")]

    # full grid: every entity x every calendar month; real zeros only for observed months, NaN for gaps
    ents = base.reset_index()[ekeys].drop_duplicates()
    grid = ents.merge(pd.DataFrame({"Month": full}), how="cross")
    grid = grid.merge(base.reset_index(), on=ekeys + ["Month"], how="left")
    is_obs = grid["Month"].isin(observed)
    grid.loc[is_obs, value_cols] = grid.loc[is_obs, value_cols].fillna(0)
    grid = grid.sort_values(ekeys + ["Month"]).reset_index(drop=True)
    gb = grid.groupby(ekeys, sort=False)

    feats = {}
    for k in f["lags"]:
        feats[f"lag{k}"] = gb["positions"].shift(k)
    shifted = gb["positions"].shift(1)
    for w in f["roll_windows"]:
        feats[f"roll{w}_mean"] = shifted.groupby([grid[c] for c in ekeys], sort=False) \
            .transform(lambda s, w=w: s.rolling(w, min_periods=w).mean())
    feats["new_share_lag1"] = (gb["new_pos"].shift(1) / gb["positions"].shift(1).replace(0, np.nan))
    feats["filings_lag1"] = gb["filings"].shift(1)

    # trailing level mix over months t-12..t-1 (strictly before t)
    W, need = f["level_mix_window"], f["level_mix_min_months"]
    lvl_cols = [c for c in grid.columns if c.startswith("lvl_")]
    tot = grid.groupby(ekeys, sort=False)["positions"].shift(1).groupby([grid[c] for c in ekeys], sort=False) \
        .transform(lambda s: s.rolling(W, min_periods=need).sum())
    for c in lvl_cols:
        s = grid.groupby(ekeys, sort=False)[c].shift(1).groupby([grid[x] for x in ekeys], sort=False) \
            .transform(lambda s: s.rolling(W, min_periods=need).sum())
        feats[f"{c}_share{W}m"] = s / tot.replace(0, np.nan)

    out = pd.concat([grid[ekeys + ["Month", "positions", "filings", "new_pos", "n_employers"]],
                     pd.DataFrame(feats)], axis=1)
    out = out[out["Month"].isin(observed)].copy()           # drop gap months entirely
    out["fy"] = out["Month"].dt.year + (out["Month"].dt.month >= 10).astype(int)
    out["month_of_year"] = out["Month"].dt.month
    out["post_sep_2025"] = (out["Month"] >= pd.Period(cfg["windows"]["policy_flag_from"], "M")).astype(int)
    out["role"] = np.where(out["Month"] <= pd.Period(cfg["windows"]["complete_end"], "M"), "window", "stress_2026")
    out["Month"] = out["Month"].astype(str)
    return out.rename(columns={"_all": "entity"}).reset_index(drop=True)


def build_all(cfg):
    m = load_monthly(cfg)
    market_stack = make_panel(m, ["StackGroup"], cfg)
    market_total = make_panel(m, [], cfg)
    comp = assign_companies(m, cfg)
    comp_stack = make_panel(comp, ["Company", "StackGroup"], cfg)
    comp_total = make_panel(comp, ["Company"], cfg)
    return m, comp, market_stack, market_total, comp_stack, comp_total


def main(cfg_path="config.yaml"):
    cfg = load_config(cfg_path)
    m, comp, ms, mt, cs, ct = build_all(cfg)
    out = Path(cfg["data"]["panel_dir"]); out.mkdir(parents=True, exist_ok=True)
    market = pd.concat([ms.assign(level="stack"), mt.assign(level="total", StackGroup="ALL").drop(columns="entity")], ignore_index=True)
    company = pd.concat([cs.assign(level="company_stack"), ct.assign(level="company_total", StackGroup="ALL")], ignore_index=True)
    market.to_csv(out / "market_panel.csv", index=False)
    company.to_csv(out / "company_panel.csv", index=False)
    print(f"market_panel.csv : {len(market):,} rows, {market['StackGroup'].nunique()} stack groups incl. ALL")
    print(f"company_panel.csv: {len(company):,} rows, {company['Company'].nunique()} companies")
    return market, company


if __name__ == "__main__":
    main(*sys.argv[1:])
