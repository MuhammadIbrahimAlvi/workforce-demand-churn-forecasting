"""Stakeholder dashboard (Phase 8). Run:  streamlit run dashboard/app.py

Reads the files saved by Phases 3, 5 and 6. Nothing is trained here, so it opens in seconds.
Numbers are US H-1B certified worker positions (a proxy for hiring demand), top-10 IT consultancies and the whole IT market.
"""
import sys
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard import data as D  # noqa: E402

BLUE, GREY, LIGHT, RED = "#1f6f8b", "#9aa5b1", "#c8cfd6", "#c0504d"
PAGES = ["Overview", "Company forecast", "Stack calls (Target B)", "Client risk (churn proxy)", "How to read this"]


def fmt(n):
    return f"{n:,.0f}"


def banner():
    st.caption("Prototype for the R&D semester project (advisor: Sir Waqas). Counts are H-1B certified positions, a proxy for hiring demand, "
               "not total hiring. Results rest on three walk-forward test years, so treat them as indicative.")


# ------------------------------------------------------------------ pages
def page_overview(d):
    h = D.headline(d)
    st.title("Workforce demand and client churn forecasting")
    banner()
    c1, c2, c3 = st.columns(3)
    c1.metric("Top-10 positions, FY2025", fmt(h["fy2025_total"]))
    c2.metric("Jul-Sep 2026 vs Jul-Sep 2025", fmt(h["q_2026"]), f"{h['q_change_pct']:.0f}%", delta_color="inverse")
    c3.metric("Ridge forecast error in that quarter", f"+{h['ridge_too_high_pct']:.0f}%", "too high", delta_color="off")
    st.subheader("What the project found")
    st.markdown(
        f"- **Normal years are forecastable.** Next-month error (sMAPE) falls from {h['naive_smape']:.1f}% for the naive baseline to {h['best_smape']:.1f}% "
        f"for the best model ({h['best_model']}).\n"
        f"- **2026 breaks the history.** The 10 consultancies filed {fmt(h['q_2026'])} positions in Jul-Sep 2026 against {fmt(h['q_2025'])} a year earlier. "
        f"A model trained on normal years expected {fmt(h['ridge_q_forecast'])}.\n"
        f"- **FY2026 is a range, not a point.** If hiring recovers the 10-company total is about {fmt(h['recovers_total'])}; if the drop persists, about {fmt(h['persists_total'])} "
        f"(FY2025 was {fmt(h['fy2025_total'])}).\n"
        "- **Stack trends (Rising / Stable / Declining) are hard to call** from history alone; see the Stack calls page.\n"
        "- **Client churn can be ranked** better than chance, but it is a proxy (a client whose positions fall to half or less).")
    st.subheader("Where to go")
    st.markdown("**Company forecast:** one consultancy, history, forecast and FY2026 range. **Stack calls:** which IT stacks look Rising, Stable or Declining. "
                "**Client risk:** employers most likely to cut positions. **How to read this:** definitions and limits.")


def page_company(d):
    st.title("Company forecast")
    banner()
    comp = st.selectbox("Consultancy", D.companies(d))
    model = st.radio("Next-month forecast shown for the test years", D.NEXT_MONTH_MODELS, horizontal=True)
    span = st.radio("Time range", ["Test years and 2026 (Oct 2022 on)", "Full history (Oct 2019 on)"], horizontal=True)
    hist = D.history_for(d, comp)
    if span.startswith("Test"):
        hist = hist[hist.date >= pd.Timestamp("2022-10-01")]
    win = hist[hist.role == "window"]; q26 = hist[hist.role == "stress_2026"]
    pred = D.test_predictions(d, comp, model); st_fc = D.stress_for(d, comp)

    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.plot(win.date, win.positions, color=BLUE, lw=1.6, label="actual positions per month")
    ax.plot(pred.date, pred.yhat, color=GREY, lw=1.4, ls="--", label=f"{model}, next-month forecast (test years FY2023-25)")
    ax.axvspan(pd.Timestamp("2025-10-01"), pd.Timestamp("2026-06-30"), color=LIGHT, alpha=0.5, lw=0)
    ax.text(pd.Timestamp("2026-02-15"), ax.get_ylim()[1] * 0.92, "no data\nOct 2025 - Jun 2026", ha="center", va="top", fontsize=8, color="#555")
    if len(q26):
        ax.scatter(q26.date, q26.positions, color=BLUE, zorder=3, label="actual Jul-Sep 2026")
    if len(st_fc):
        ax.fill_between(st_fc.date, st_fc.lo, st_fc.hi, color=GREY, alpha=0.35, label="Ridge range (80%, from normal years)")
        ax.scatter(st_fc.date, st_fc.yhat, color=GREY, zorder=3, marker="s", label="Ridge forecast Jul-Sep 2026")
    ax.set_ylabel("certified positions per month"); ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.set_title(f"{comp}: monthly positions, forecasts and the 2026 drop", fontsize=10)
    ax.legend(fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=3); fig.tight_layout(); st.pyplot(fig); plt.close(fig)

    sc = d["stress_company"].set_index("Company").loc[comp]
    scen = d["scen"].set_index("Company").loc[comp]
    c1, c2, c3 = st.columns(3)
    c1.metric("Jul-Sep 2026 vs Jul-Sep 2025", fmt(sc["Jul-Sep 2026"]), f"{sc['change vs 2025 %']:.0f}%", delta_color="inverse")
    c2.metric("FY2025 actual", fmt(scen["FY2025 actual"]))
    c3.metric("FY2026 range (drop persists to hiring recovers)", f"{fmt(scen.persists)} to {fmt(scen.recovers)}")
    st.markdown("**Yearly planning, from September (sum of 12 monthly forecasts vs actual)**")
    y = D.yearly_for(d, comp).rename(columns={"test_fy": "fiscal year", "y": "actual", "yhat": "forecast", "error_%": "error %"})
    st.dataframe(y.round({"actual": 0, "forecast": 0, "error %": 1}), hide_index=True, width="stretch")
    with st.expander("How reliable is this company?"):
        sm = d["preds"]; sm = sm[(sm.Company == comp) & (sm.task == "1-step") & sm.model.isin(["Naive", "Ridge", D.AVG])]
        tab = sm.groupby("model").apply(lambda g: pd.Series({"MAE (positions)": (g.y - g.yhat).abs().mean(),
                                                              "sMAPE %": (200 * (g.y - g.yhat).abs() / (g.y.abs() + g.yhat.abs()).replace(0, float("nan"))).mean()})).round(1)
        st.dataframe(tab, width="stretch")
        st.caption("Next-month errors over the three test years. Infosys and Mastech Digital file in bursts, so they are the hardest to forecast.")


def page_stacks(d):
    st.title("Stack calls (Target B)")
    banner()
    st.markdown("Each IT stack is called **Rising, Stable or Declining** by comparing the forecast of the next 12 months with the last 12 months (threshold +-10%). "
                "Two routes make the call (forecast then label; a direct classifier). If they disagree, the call is **Uncertain**.")
    calls = d["calls"].copy()
    show = calls.rename(columns={"stack": "stack", "A": "route a: forecast", "B": "route b: classifier", "call": "FY2026 call",
                                 "actual_JulSep_2026_vs_2025": "actual Jul-Sep 2026 vs 2025", "actual_quarter_label": "label of that quarter"})
    cols = ["stack", "route a: forecast", "route b: classifier", "FY2026 call", "actual Jul-Sep 2026 vs 2025", "label of that quarter"]
    mark = {"Declining": "\U0001F534 Declining", "Stable": "\u26AA Stable", "Rising": "\U0001F535 Rising", "Uncertain": "\U0001F7E1 Uncertain"}
    tbl = show[cols].copy()
    for k in ["route a: forecast", "route b: classifier", "FY2026 call", "label of that quarter"]:
        tbl[k] = tbl[k].map(mark)
    tbl["actual Jul-Sep 2026 vs 2025"] = tbl["actual Jul-Sep 2026 vs 2025"].map(lambda v: f"{v:+.0%}")
    sty = tbl
    st.dataframe(sty, hide_index=True, width="stretch")
    firm = calls[calls.call != "Uncertain"]
    st.warning(f"Partial check: of {len(firm)} firm calls, {int((firm.call == firm.actual_quarter_label).sum())} match what Jul-Sep 2026 showed. "
               "The only Declining call (Data-AI) was wrong: Data-AI positions were up. History alone does not know about the 2025 policy change.")

    st.subheader("Suggested action (a rule, not a validated prediction)")
    st.dataframe(d["rules"].rename(columns={"market_call": "market call", "what_it_means": "what it means"}), hide_index=True, width="stretch")

    st.subheader("How exposed is each company?")
    ex = d["exposure"].set_index("Company")
    comp = st.selectbox("Consultancy", list(ex.index))
    row = ex.loc[comp]
    fig, ax = plt.subplots(figsize=(6, 2.2))
    ax.barh(["share of positions"], [row.Stable], color=GREY, label="Stable")
    left = row.Stable
    for k, c in (("Uncertain", "#e5b94a"), ("Declining", RED), ("Rising", BLUE)):
        ax.barh(["share of positions"], [row[k]], left=left, color=c, label=k); left += row[k]
    ax.set_xlim(0, 1); ax.xaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}")); ax.legend(ncol=4, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.35))
    ax.set_title(f"{comp}: share of trailing-12-month positions by market call", fontsize=9); fig.tight_layout(); st.pyplot(fig); plt.close(fig)

    with st.expander("How good are the calls? (27 test labels)"):
        st.dataframe(d["scores_b"].round(3), hide_index=True, width="stretch")
        st.caption("Only 9 stacks x 3 test years. Differences of a few points in macro-F1 are noise, and the ranking changes with the threshold (+-5%, +-15%).")


def page_clients(d):
    st.title("Client risk (churn proxy)")
    banner()
    st.markdown("A client (sponsoring employer) is **at risk** if its positions next year fall to **half or less** (including zero). "
                "This is a proxy: the data has no contracts, and a company that changes its legal name also looks like churn. Scores are for FY2025, "
                "so they predict FY2026, which is not finished and cannot be checked yet.")
    r = d["risk"]
    c1, c2 = st.columns(2)
    minpos = c1.slider("Smallest client to show (positions in FY2025)", 10, 100, 10, step=5)
    n = c2.slider("How many clients", 5, 50, 20, step=5)
    tbl = r[r.pos >= minpos].sort_values("risk", ascending=False).head(n).rename(columns={"pos": "positions FY2025", "growth_log": "log change vs FY2024", "risk": "risk score"})
    st.dataframe(tbl.round(3), hide_index=True, width="stretch")
    st.caption("The highest scores are small, one-off filers. The list holds the 200 highest scores out of all clients with 10 or more positions.")
    st.subheader("The ten consultancies")
    t = d["risk_top10"].sort_values("pos", ascending=False).rename(columns={"pos": "positions FY2025", "growth_log": "log change vs FY2024", "risk": "risk score"})
    st.dataframe(t.round(3), hide_index=True, width="stretch")
    st.subheader("How well does the ranking work? (walk-forward)")
    cs = d["churn_scores"]
    tab = cs.pivot_table(index="model", columns="label_year", values=["AUC", "precision_top10pct"]).round(2)
    st.dataframe(tab, width="stretch")
    base = cs.groupby("label_year").base_rate.first().round(2).to_dict()
    st.caption(f"AUC 0.5 means no skill. Precision is the share of truly at-risk clients among the top 10% by score; share at risk overall by label year: {base}.")


def page_help(d):
    st.title("How to read this")
    banner()
    st.markdown("""
**Data.** US Department of Labor H-1B LCA disclosure files, October 2019 to September 2025 complete, plus July to September 2026. Oct 2025 to Jun 2026 is missing and is never filled with zeros.
A *position* is one certified H-1B worker position on a labour condition application. It is a proxy for hiring demand, not headcount.

**Targets.** *A:* next month and next fiscal year (Oct-Sep) positions for the top-10 IT consultancies. *B:* Rising / Stable / Declining for each IT stack across the market.

**Validation.** Walk-forward: train on FY2020-22 and test FY2023, then add a year and repeat. No shuffling. Company selection and tuning use training years only.

**Models.** Naive baselines, Ridge, Lasso, Gradient Boosting, ETS, SARIMA and an average. Revenue was tested and did not help.

**Limits.**
- Three test years and 27 Target B labels: indicative only.
- 2026 is a policy-shift quarter; normal-year models over-forecast it, and their 80% ranges are too narrow.
- Stack and level come from keyword rules; most positions have generic titles.
- Churn is a proxy; name changes count as churn.
- The hire / hold / reskill table is a rule, not a tested prediction.
""")
    st.subheader("Next-month and yearly scores of every model")
    c1, c2 = st.columns(2)
    c1.markdown("**Next month**"); c1.dataframe(d["sum1"].round(2), hide_index=True, width="stretch")
    c2.markdown("**Yearly planning**"); c2.dataframe(d["sum12"].round(2), hide_index=True, width="stretch")


def main():
    st.set_page_config(page_title="Workforce demand forecasting", layout="wide")
    d = D.load()
    page = st.sidebar.radio("Page", PAGES)
    st.sidebar.caption("Reads saved results from `results/`; nothing is re-trained.")
    {"Overview": page_overview, "Company forecast": page_company, "Stack calls (Target B)": page_stacks,
     "Client risk (churn proxy)": page_clients, "How to read this": page_help}[page](d)


main()
