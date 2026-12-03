"""Phase 6, part 2: company-by-stack split of the company forecast (top-down).

The company total is forecast first (Phase 3). Each company's forecast is then split over stacks by its own
trailing-12-month stack shares at the forecast origin, so the stack cells always add up to the company total.
The split assumes the company's mix stays as it was over the last year; the test below shows when that fails.
"""
import numpy as np
import pandas as pd

from . import evaluate as E
from . import models as M

ORIGINS = {"fold1": 35, "fold2": 47, "fold3": 59}


def company_stack_series(company_panel, cfg):
    cs = company_panel[(company_panel.level == "company_stack") & (company_panel.role == "window")]
    months = [str(m) for m in pd.period_range(cfg["windows"]["complete_start"], cfg["windows"]["complete_end"], freq="M")]
    comps = [c["name"] for c in cfg["top10"]]
    stacks = sorted(cs.StackGroup.unique())
    Z = {}
    for c in comps:
        d = cs[cs.Company == c]
        Z[c] = {s: d[d.StackGroup == s].set_index("Month").positions.reindex(months).fillna(0.0).to_numpy(float) for s in stacks}
    return comps, stacks, months, Z


def _normalise(v):
    """Shares that add up to 1; equal shares when there were no positions at all (keeps the company total intact)."""
    v = np.asarray(v, float)
    return v / v.sum() if v.sum() > 0 else np.full(len(v), 1.0 / len(v))


def shares_at(Z, c, stacks, o):
    """Trailing-12-month stack shares of company c at origin o (they add up to 1)."""
    return _normalise([Z[c][s][o - 11:o + 1].sum() for s in stacks])


def topdown(Z, comps, stacks, p3, model, origins=ORIGINS):
    """Cell forecast of next-12-month positions = company next-12 forecast (Phase 3 12-step, summed) x trailing share."""
    rows = []
    for fold, o in origins.items():
        for c in comps:
            tot = p3[(p3.task == "12-step") & (p3.fold == fold) & (p3.model == model) & (p3.Company == c)].yhat.sum()
            sh = shares_at(Z, c, stacks, o)
            for s, w in zip(stacks, sh):
                rows.append((fold, c, s, tot * w, Z[c][s][o + 1:o + 13].sum(), Z[c][s][o - 11:o + 1].sum()))
    return pd.DataFrame(rows, columns=["fold", "Company", "stack", "forecast", "actual", "last_year"])


def score_cells(d):
    """WAPE of cell forecasts vs 'same as last year' per fold, and the same at stack level (summed over the 10 companies)."""
    out = []
    for fold, g in d.groupby("fold"):
        st = g.groupby("stack")[["forecast", "actual", "last_year"]].sum()
        out.append({"fold": fold, "level": "company x stack (90 cells)", "WAPE_split": E.wape(g.actual, g.forecast),
                    "WAPE_last_year": E.wape(g.actual, g.last_year)})
        out.append({"fold": fold, "level": "stack, top-10 total (9 cells)", "WAPE_split": E.wape(st.actual, st.forecast),
                    "WAPE_last_year": E.wape(st.actual, st.last_year)})
    return pd.DataFrame(out)


def mix_shift(Z, comps, stacks, origins=ORIGINS):
    """How much each company's stack mix moved from the trailing year to the next year (total variation distance, 0 to 1)."""
    rows = []
    for fold, o in origins.items():
        for c in comps:
            a = shares_at(Z, c, stacks, o)
            b = _normalise([Z[c][s][o + 1:o + 13].sum() for s in stacks])
            rows.append((fold, c, 0.5 * np.abs(a - b).sum()))
    return pd.DataFrame(rows, columns=["fold", "Company", "mix_shift"])


def exposure(Z, comps, stacks, calls, o=71):
    """Share of each company's trailing-12-month positions that sit in Declining / Rising / Stable / Uncertain stacks."""
    rows = []
    for c in comps:
        sh = shares_at(Z, c, stacks, o)
        r = {"Company": c}
        for cls in ("Declining", "Stable", "Rising", "Uncertain"):
            r[cls] = float(sum(w for s, w in zip(stacks, sh) if calls.get(s, "Stable") == cls))
        rows.append(r)
    return pd.DataFrame(rows)
