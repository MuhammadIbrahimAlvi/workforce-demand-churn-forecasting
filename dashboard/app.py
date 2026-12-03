"""Stakeholder dashboard (Phase 8). Run from the project root:  streamlit run dashboard/app.py

Reads the files saved by Phases 3, 5 and 6. Nothing is trained here, so it opens in seconds.
Numbers are US H-1B certified worker positions (a proxy for hiring demand), top-10 IT consultancies and the whole IT market.
"""
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dashboard import data as D  # noqa: E402

# ------------------------------------------------------------------ design tokens
# Series colours follow the validated categorical order (slot 1 blue, slot 2 orange). Market calls use a diverging
# scale: Rising (blue) <-> Stable (neutral grey) <-> Declining (red), plus yellow for Uncertain. Every coloured mark
# also carries a text label, tooltip or table, so colour is never the only cue.
BLUE, ORANGE, RED, YELLOW, NEUTRAL = "#257de0", "#f47230", "#ec4647", "#f2a600", "#9aa3ad"
TEXT, TEXT2, GRID, GAP_FILL, BORDER = "#191919", "#666666", "#e9ecef", "#eef0f3", "#e3e6ea"
SERIES = {"Actual": BLUE, "Forecast": ORANGE}
CALLS = ["Rising", "Stable", "Uncertain", "Declining"]
CALL_COLOR = {"Rising": BLUE, "Stable": NEUTRAL, "Uncertain": YELLOW, "Declining": RED}
CALL_TINT = {"Rising": "#e3effc", "Stable": "#f1f2f4", "Uncertain": "#fdf1d6", "Declining": "#fde6e6"}
FONT = "Inter, -apple-system, 'Segoe UI', Roboto, sans-serif"

PAGES = ["Overview", "Company forecast", "Stack calls (Target B)", "Client risk (churn proxy)", "How to read this"]
GAP = pd.DataFrame({"start": [pd.Timestamp("2025-10-01")], "end": [pd.Timestamp("2026-06-30")],
                    "mid": [pd.Timestamp("2026-02-15")], "label": ["No data\nOct–Jun"]})

CSS = f"""
<style>
#MainMenu, footer {{visibility: hidden;}}
html, body, [class*="css"] {{font-family: {FONT};}}
.block-container {{padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1240px;}}
h1 {{font-size: 1.85rem !important; font-weight: 650 !important; letter-spacing: -0.015em; margin-bottom: 0 !important;}}
h3 {{font-size: 1.08rem !important; font-weight: 600 !important; margin-top: 1.6rem !important;}}
.eyebrow {{font-size: .72rem; font-weight: 600; letter-spacing: .08em; text-transform: uppercase; color: {BLUE}; margin-bottom: .15rem;}}
.lede {{color: {TEXT2}; font-size: .95rem; margin: .35rem 0 1.2rem 0; max-width: 860px;}}
[data-testid="stMetric"] {{background: #fff; border: 1px solid {BORDER}; border-radius: 10px; padding: 14px 18px;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04);}}
[data-testid="stMetricLabel"] p {{font-size: .74rem !important; color: {TEXT2}; text-transform: uppercase; letter-spacing: .05em; font-weight: 600;}}
[data-testid="stMetricValue"] {{font-size: 1.65rem !important; font-weight: 650; color: {TEXT};}}
.card {{border: 1px solid {BORDER}; border-radius: 10px; padding: 14px 18px; background: #fff; height: 100%;
    box-shadow: 0 1px 2px rgba(16, 24, 40, .04);}}
.card h4 {{font-size: .92rem; font-weight: 650; margin: 0 0 .35rem 0; color: {TEXT};}}
.card p {{font-size: .88rem; color: {TEXT2}; margin: 0; line-height: 1.45;}}
.card .bar {{width: 28px; height: 3px; border-radius: 2px; background: {BLUE}; margin-bottom: .6rem;}}
.chart-title {{font-size: .98rem; font-weight: 600; color: {TEXT}; margin: 1.2rem 0 .1rem 0;}}
.chart-sub {{font-size: .82rem; color: {TEXT2}; margin-bottom: .3rem;}}
.brand {{font-size: 1.05rem; font-weight: 700; line-height: 1.25; color: {TEXT};}}
.brand-sub {{font-size: .78rem; color: {TEXT2}; margin: .2rem 0 1rem 0;}}
.foot {{font-size: .76rem; color: {TEXT2}; border-top: 1px solid {BORDER}; padding-top: .8rem; margin-top: 2.5rem;}}
</style>
"""


# ------------------------------------------------------------------ helpers
def fmt(n):
    return f"{n:,.0f}"


def header(eyebrow, title, lede):
    st.markdown(f'<div class="eyebrow">{eyebrow}</div>', unsafe_allow_html=True)
    st.title(title)
    st.markdown(f'<div class="lede">{lede}</div>', unsafe_allow_html=True)


def chart_title(title, sub=None):
    st.markdown(f'<div class="chart-title">{title}</div>' + (f'<div class="chart-sub">{sub}</div>' if sub else ""), unsafe_allow_html=True)


def card(col, title, body):
    col.markdown(f'<div class="card"><div class="bar"></div><h4>{title}</h4><p>{body}</p></div>', unsafe_allow_html=True)


def footer():
    st.markdown('<div class="foot">R&amp;D semester project (advisor: Sir Waqas). Counts are US H-1B certified worker positions, a proxy for '
                'hiring demand, not total hiring. Results rest on three walk-forward test years (FY2023 to FY2025): treat them as indicative.</div>',
                unsafe_allow_html=True)


def show_chart(chart):
    try:
        st.altair_chart(chart, width="stretch")
    except TypeError:                                   # older Streamlit
        st.altair_chart(chart, use_container_width=True)


def show_table(df, **kw):
    try:
        st.dataframe(df, hide_index=True, width="stretch", **kw)
    except TypeError:
        st.dataframe(df, hide_index=True, use_container_width=True, **kw)


def style(chart, height):
    return (chart.properties(height=height, width="container")
            .configure(font=FONT, background="transparent")
            .configure_view(strokeWidth=0)
            .configure_axis(labelColor=TEXT2, titleColor=TEXT2, gridColor=GRID, domainColor=GRID, tickColor=GRID,
                            labelFontSize=11, titleFontSize=11, titleFontWeight="normal", titlePadding=10)
            .configure_legend(labelColor=TEXT, labelFontSize=11, orient="top", symbolStrokeWidth=2.5, padding=0, offset=6))


def call_cells(v):
    return f"background-color: {CALL_TINT[v]}; color: {TEXT}; font-weight: 600" if v in CALL_TINT else ""


def ts_chart(long, band=None, forecast_title="Forecast", height=340):
    """Monthly series: lines for the test years, dots for Jul-Sep 2026, the 80% band, the data gap and a hover tooltip.
    long: date, value, series ('Actual' / 'Forecast'), seg ('hist' / 'test' / '2026')."""
    y_title = "Certified positions per month"
    long = long.assign(key=long.series + long.seg)
    domain = [s for s in SERIES if s in set(long.series)]
    color = alt.Color("series:N", scale=alt.Scale(domain=domain, range=[SERIES[s] for s in domain]), legend=alt.Legend(title=None))
    dash = alt.StrokeDash("series:N", scale=alt.Scale(domain=domain, range=[[1, 0] if s == "Actual" else [6, 4] for s in domain]), legend=None)
    x = alt.X("date:T", title=None, axis=alt.Axis(format="%b %Y", labelAngle=0, tickCount=8, grid=False))

    layers = [alt.Chart(GAP).mark_rect(color=GAP_FILL).encode(x="start:T", x2="end:T"),
              alt.Chart(GAP).mark_text(baseline="top", fontSize=10.5, color=TEXT2, lineBreak="\n").encode(x="mid:T", y=alt.value(8), text="label:N")]
    if band is not None and len(band):
        layers.append(alt.Chart(band).mark_area(color=ORANGE, opacity=0.16).encode(x="date:T", y=alt.Y("lo:Q", title=y_title), y2="hi:Q"))
    layers.append(alt.Chart(long).mark_line(strokeWidth=2).encode(
        x=x, y=alt.Y("value:Q", title=y_title, axis=alt.Axis(format=",.0f")), color=color, strokeDash=dash, detail="key:N"))
    dots = long[long.seg == "2026"]
    if len(dots):
        layers.append(alt.Chart(dots).mark_circle(size=85, opacity=1, stroke="white", strokeWidth=2).encode(
            x="date:T", y=alt.Y("value:Q", title=y_title), color=color))

    # hover: full-height invisible month bands (big hit targets) show a rule and one tooltip with every value
    wide = long.pivot_table(index="date", columns="series", values="value", aggfunc="first").reset_index()
    wide = wide.rename(columns={"Actual": "actual", "Forecast": "forecast"}).reindex(columns=["date", "actual", "forecast"])
    if band is not None and len(band):
        wide = wide.merge(band[["date", "lo", "hi"]], on="date", how="left")
    wide["x0"], wide["x1"] = wide.date - pd.Timedelta(days=15), wide.date + pd.Timedelta(days=15)
    tips = [alt.Tooltip("date:T", title="Month", format="%b %Y"), alt.Tooltip("actual:Q", title="Actual", format=",.0f")]
    if wide.forecast.notna().any():
        tips.append(alt.Tooltip("forecast:Q", title=forecast_title, format=",.0f"))
    if "lo" in wide:
        tips += [alt.Tooltip("lo:Q", title="80% range, low", format=",.0f"), alt.Tooltip("hi:Q", title="80% range, high", format=",.0f")]
    hover = alt.selection_point(fields=["date"], on="mouseover", clear="mouseout", empty=False)
    layers.append(alt.Chart(wide).mark_rule(color=TEXT2, strokeWidth=1).encode(
        x="date:T", opacity=alt.condition(hover, alt.value(0.45), alt.value(0))))
    layers.append(alt.Chart(wide).mark_rect(opacity=0).encode(x="x0:T", x2="x1:T", tooltip=tips).add_params(hover))
    return style(alt.layer(*layers), height)


# ------------------------------------------------------------------ pages
def page_overview(d):
    h = D.headline(d)
    header("Executive summary", "Workforce demand and client churn forecasting",
           "How many H-1B positions will the ten largest IT consultancies need, which IT stacks are rising or falling, "
           "and which sponsoring employers are likely to cut back. All figures come from walk-forward tests on FY2023 to FY2025.")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Top-10 positions, FY2025", fmt(h["fy2025_total"]))
    c2.metric("Jul–Sep 2026 positions", fmt(h["q_2026"]), f"{h['q_change_pct']:.0f}% vs Jul–Sep 2025", delta_color="normal")
    c3.metric("Ridge error, Jul–Sep 2026", f"+{h['ridge_too_high_pct']:.0f}%", "over-forecast", delta_color="off")
    c4.metric(f"Next-month error ({h['best_model'] if len(h['best_model']) < 18 else 'best model'})", f"{h['best_smape']:.1f}%",
              f"{h['best_smape'] - h['naive_smape']:+.1f} pts vs naive", delta_color="inverse")

    ph = D.portfolio_history(d)
    long = pd.concat([ph.assign(value=ph.positions, series="Actual", seg=ph.role.map({"window": "hist", "stress_2026": "2026"}))[["date", "value", "series", "seg"]]])
    sf = d["stress"][d["stress"].model == "Ridge"].groupby("Month", as_index=False).yhat.sum()
    sf = sf.assign(date=pd.to_datetime(sf.Month + "-01"), value=sf.yhat, series="Forecast", seg="2026")[["date", "value", "series", "seg"]]
    chart_title(f"Top-10 filings in Jul–Sep 2026 were {abs(h['q_change_pct']):.0f}% below a year earlier",
                "Monthly certified positions of the ten consultancies. Orange dots: Ridge forecast made in Sep 2025 from normal years.")
    show_chart(ts_chart(pd.concat([long, sf], ignore_index=True), forecast_title="Ridge forecast (total)", height=300))

    s = d["scen"].rename(columns={"FY2025 actual": "fy25"})
    order = s.sort_values("fy25", ascending=False).Company.tolist()
    y = alt.Y("Company:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=220, labelColor=TEXT, labelFontSize=12))
    xq = dict(title="FY2026 positions", axis=alt.Axis(format=",.0f"))
    pts = s.melt(id_vars=["Company", "fy25"], value_vars=["persists", "recovers"], var_name="k", value_name="v")
    pts["scenario"] = pts.k.map({"persists": "If the drop persists", "recovers": "If hiring recovers"})
    dumbbell = alt.layer(
        alt.Chart(s).mark_rule(color="#cfd5db", strokeWidth=3).encode(y=y, x=alt.X("persists:Q", **xq), x2="recovers:Q"),
        alt.Chart(s).mark_tick(color=TEXT, thickness=2, size=18).encode(
            y=y, x=alt.X("fy25:Q", **xq), tooltip=[alt.Tooltip("Company:N"), alt.Tooltip("fy25:Q", title="FY2025 actual", format=",.0f")]),
        alt.Chart(pts).mark_circle(size=120, opacity=1, stroke="white", strokeWidth=2).encode(
            y=y, x=alt.X("v:Q", **xq),
            color=alt.Color("scenario:N", scale=alt.Scale(domain=["If hiring recovers", "If the drop persists"], range=[BLUE, ORANGE]), legend=alt.Legend(title=None)),
            tooltip=[alt.Tooltip("Company:N"), alt.Tooltip("scenario:N", title="Scenario"), alt.Tooltip("v:Q", title="FY2026 positions", format=",.0f")]))
    chart_title(f"FY2026 is a range: {fmt(h['persists_total'])} to {fmt(h['recovers_total'])} positions for the ten, against {fmt(h['fy2025_total'])} in FY2025",
                "Per company: the two scenarios (dots) and the FY2025 actual (black tick).")
    show_chart(style(dumbbell, 330))

    st.subheader("What the project found")
    lo, hi = D.churn_auc_range(d)
    chk = D.call_check(d)
    a, b = st.columns(2)
    card(a, "Normal years are forecastable",
         f"Next-month error (sMAPE) falls from {h['naive_smape']:.1f}% for the naive baseline to {h['best_smape']:.1f}% for {h['best_model']}.")
    card(b, "2026 breaks the history",
         f"The ten consultancies filed {fmt(h['q_2026'])} positions in Jul–Sep 2026 against {fmt(h['q_2025'])} a year earlier; "
         f"a model trained on normal years expected {fmt(h['ridge_q_forecast'])}.")
    a, b = st.columns(2)
    card(a, "Stack trends are hard to call",
         f"Of {chk['n_firm']} firm FY2026 stack calls, {chk['n_match']} match the Jul–Sep 2026 quarter. History alone does not know about the 2025 policy change.")
    card(b, "Client cut-backs can be ranked",
         f"The churn-proxy model reaches AUC {lo:.2f} to {hi:.2f} across test years (0.5 = no skill). It is a proxy: a client whose positions fall to half or less.")
    footer()


def page_company(d):
    header("Target A · next required labour count", "Company forecast",
           "Monthly certified positions for one consultancy, the next-month forecast over the three test years, "
           "and the Ridge forecast for Jul–Sep 2026 with its 80% range fitted on normal years.")
    comp = st.selectbox("Consultancy", D.companies(d))
    c1, c2 = st.columns([3, 2])
    with c1:
        model = st.radio("Next-month forecast shown for the test years", D.NEXT_MONTH_MODELS, horizontal=True)
    with c2:
        span = st.radio("Time range", ["Test years and 2026 (Oct 2022 on)", "Full history (Oct 2019 on)"], horizontal=True)

    hist = D.history_for(d, comp)
    if span.startswith("Test"):
        hist = hist[hist.date >= pd.Timestamp("2022-10-01")]
    pred = D.test_predictions(d, comp, model); st_fc = D.stress_for(d, comp)
    long = pd.concat([
        hist.assign(value=hist.positions, series="Actual", seg=hist.role.map({"window": "hist", "stress_2026": "2026"}))[["date", "value", "series", "seg"]],
        pred.assign(value=pred.yhat, series="Forecast", seg="test")[["date", "value", "series", "seg"]],
        st_fc.assign(value=st_fc.yhat, series="Forecast", seg="2026")[["date", "value", "series", "seg"]]], ignore_index=True)

    sc = d["stress_company"].set_index("Company").loc[comp]
    scen = d["scen"].set_index("Company").loc[comp]
    m1, m2, m3 = st.columns(3)
    m1.metric("Jul–Sep 2026 positions", fmt(sc["Jul-Sep 2026"]), f"{sc['change vs 2025 %']:.0f}% vs Jul–Sep 2025", delta_color="normal")
    m2.metric("FY2025 actual", fmt(scen["FY2025 actual"]))
    m3.metric("FY2026 range", f"{fmt(scen.persists)} – {fmt(scen.recovers)}", "drop persists → hiring recovers", delta_color="off")

    chart_title(f"{comp}: monthly positions, forecasts and the 2026 drop",
                f"Dashed: {model} next-month forecast (test years) and Ridge forecast for Jul–Sep 2026. Shaded orange: Ridge 80% range.")
    show_chart(ts_chart(long, band=st_fc[["date", "lo", "hi"]], forecast_title=f"{model} forecast" if len(pred) else "Forecast"))

    st.subheader("Yearly planning")
    st.caption("Forecast made each September for the next fiscal year (sum of 12 monthly forecasts), compared with the actual year.")
    y = D.yearly_for(d, comp).rename(columns={"test_fy": "Fiscal year", "model": "Model", "y": "Actual", "yhat": "Forecast", "error_%": "Error %"})
    show_table(y.style.format({"Actual": "{:,.0f}", "Forecast": "{:,.0f}", "Error %": "{:+.1f}%", "Fiscal year": "FY{}"}))

    with st.expander("How reliable is this company?"):
        tab = D.next_month_errors(d, comp).rename(columns={"model": "Model"})
        show_table(tab.style.format({"MAE (positions)": "{:,.0f}", "sMAPE %": "{:.1f}%"}))
        hard = D.hardest_companies(d)
        st.caption(f"Next-month errors over the three test years. Across all ten, {' and '.join(hard)} have the highest Ridge error "
                   "(they file in bursts, so their monthly series are lumpy).")
    footer()


def page_stacks(d):
    header("Target B · field demand", "Stack calls",
           "Each IT stack is called <b>Rising</b>, <b>Stable</b> or <b>Declining</b> by comparing the forecast of the next 12 months "
           "with the last 12 months (threshold ±10%). Two routes make the call, forecast-then-label and a direct classifier; "
           "when they disagree the call is <b>Uncertain</b>.")
    calls = d["calls"]
    chk = D.call_check(d)
    m1, m2, m3 = st.columns(3)
    m1.metric("Stacks called", f"{len(calls)}")
    m2.metric("Firm calls (routes agree)", f"{chk['n_firm']}")
    m3.metric("Firm calls matching Jul–Sep 2026", f"{chk['n_match']} of {chk['n_firm']}")

    tbl = calls.rename(columns={"stack": "Stack", "A": "Route a: forecast", "B": "Route b: classifier", "call": "FY2026 call",
                                "actual_JulSep_2026_vs_2025": "Jul–Sep 2026 vs 2025", "actual_quarter_label": "Label of that quarter"})
    cols = ["Stack", "FY2026 call", "Route a: forecast", "Route b: classifier", "Jul–Sep 2026 vs 2025", "Label of that quarter"]
    sty = tbl[cols].style.format({"Jul–Sep 2026 vs 2025": "{:+.0%}"})
    sty = sty.map(call_cells, subset=["FY2026 call", "Route a: forecast", "Route b: classifier", "Label of that quarter"])
    chart_title("FY2026 calls and the partial check on Jul–Sep 2026")
    show_table(sty)
    if chk["missed"]:
        miss = "; ".join(f"{s} was called {c} but the quarter was {lab} ({v:+.0%})" for s, c, lab, v in chk["missed"])
        st.warning(f"Partial check: {chk['n_match']} of {chk['n_firm']} firm calls match what Jul–Sep 2026 showed. Missed: {miss}. "
                   "One quarter is not a year, and history alone does not know about the 2025 policy change.")
    else:
        st.info(f"Partial check: all {chk['n_firm']} firm calls match what Jul–Sep 2026 showed (one quarter only, so indicative).")

    q = calls[["stack", "call", "actual_JulSep_2026_vs_2025"]].rename(columns={"actual_JulSep_2026_vs_2025": "chg"})
    q["direction"] = q.chg.map(lambda v: "Up" if v >= 0 else "Down")
    q["label"] = q.chg.map(lambda v: f"{v:+.0%}")
    ys = alt.Y("stack:N", sort=alt.EncodingSortField("chg", order="descending"), title=None,
               axis=alt.Axis(ticks=False, domain=False, labelColor=TEXT, labelFontSize=12))
    xs = alt.X("chg:Q", title="Change in positions, Jul–Sep 2026 vs Jul–Sep 2025", axis=alt.Axis(format="%"))
    tip = [alt.Tooltip("stack:N", title="Stack"), alt.Tooltip("chg:Q", title="Change", format="+.0%"), alt.Tooltip("call:N", title="FY2026 call")]
    bars = alt.Chart(q).mark_bar(cornerRadiusEnd=4, size=16).encode(
        y=ys, x=xs, tooltip=tip,
        color=alt.Color("direction:N", scale=alt.Scale(domain=["Up", "Down"], range=[BLUE, RED]), legend=None))
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color=TEXT2, strokeWidth=1).encode(x="x:Q")
    lab_up = alt.Chart(q[q.chg >= 0]).mark_text(align="left", dx=5, fontSize=11, color=TEXT).encode(y=ys, x="chg:Q", text="label:N")
    lab_dn = alt.Chart(q[q.chg < 0]).mark_text(align="right", dx=-5, fontSize=11, color=TEXT).encode(y=ys, x="chg:Q", text="label:N")
    chart_title("What the market did in the one 2026 quarter we have", "Whole IT market, positions by stack. Hover a bar for its FY2026 call.")
    show_chart(style(alt.layer(bars, zero, lab_up, lab_dn), 300))

    ex = d["exposure"].melt(id_vars="Company", var_name="call", value_name="share")
    ex["ord"] = ex.call.map({c: i for i, c in enumerate(CALLS)})
    order = d["exposure"].assign(r=lambda t: t.Declining + t.Uncertain).sort_values("r", ascending=False).Company.tolist()
    expo = alt.Chart(ex).mark_bar(stroke="white", strokeWidth=2, size=18).encode(
        y=alt.Y("Company:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=220, labelColor=TEXT, labelFontSize=12)),
        x=alt.X("share:Q", stack=True, title="Share of trailing-12-month positions", scale=alt.Scale(domain=[0, 1]), axis=alt.Axis(format="%")),
        color=alt.Color("call:N", scale=alt.Scale(domain=CALLS, range=[CALL_COLOR[c] for c in CALLS]), legend=alt.Legend(title=None)),
        order=alt.Order("ord:Q"),
        tooltip=[alt.Tooltip("Company:N"), alt.Tooltip("call:N", title="Market call"), alt.Tooltip("share:Q", title="Share", format=".0%")])
    chart_title("How exposed is each consultancy?", "Share of each company's positions sitting in stacks with each FY2026 call; most exposed first.")
    show_chart(style(expo, 340))

    st.subheader("Suggested action")
    st.caption("A rule applied to the market call, not a validated prediction.")
    rules = d["rules"].rename(columns={"market_call": "Market call", "action": "Action", "what_it_means": "What it means"})
    show_table(rules.style.map(call_cells, subset=["Market call"]))

    with st.expander(f"How good are the calls? ({3 * len(calls)} test labels)"):
        sb = d["scores_b"].rename(columns={"model": "Model", "n": "Labels", "accuracy": "Accuracy", "macro_F1": "Macro-F1",
                                           "Declining_precision": "Declining precision", "Declining_recall": "Declining recall"})
        show_table(sb.style.format({c: "{:.2f}" for c in ["Accuracy", "Macro-F1", "Declining precision", "Declining recall"]}, na_rep="–"))
        st.caption(f"Only {len(calls)} stacks × 3 test years. Differences of a few points in macro-F1 are noise, and the ranking changes with the threshold (±5%, ±15%).")
    footer()


def page_clients(d):
    header("Churn proxy · sponsoring employers", "Client risk",
           "A client (sponsoring employer) is <b>at risk</b> if its positions next year fall to <b>half or less</b>, including zero. "
           "The data has no contracts, so this is a proxy, and a company that changes its legal name also looks like churn. "
           "Scores are for FY2025 and predict FY2026, which is not finished and cannot be checked yet.")
    cs = d["churn_scores"]
    last = cs.label_year.max()
    lr = cs[(cs.model == "Logistic regression") & (cs.label_year == last)].iloc[0]
    m1, m2, m3 = st.columns(3)
    m1.metric(f"AUC, label year {last}", f"{lr.AUC:.2f}", "0.50 = no skill", delta_color="off")
    m2.metric("Precision in the top 10%", f"{lr.precision_top10pct:.0%}", f"base rate {lr.base_rate:.0%}", delta_color="off")
    m3.metric("Clients scored (10+ positions)", fmt(lr.n_clients))

    r = d["risk"]
    st.subheader("Highest-risk clients, FY2025")
    c1, c2 = st.columns(2)
    minpos = c1.slider("Smallest client to show (positions in FY2025)", 10, 100, 10, step=5)
    n = c2.slider("How many clients", 5, 50, 20, step=5)
    tbl = r[r.pos >= minpos].sort_values("risk", ascending=False).head(n)
    tbl = tbl.rename(columns={"Client Key": "Client", "pos": "Positions FY2025", "growth_log": "Log change vs FY2024", "risk": "Risk score"})
    show_table(tbl, column_config={
        "Risk score": st.column_config.ProgressColumn("Risk score", min_value=0.0, max_value=1.0, format="%.2f"),
        "Positions FY2025": st.column_config.NumberColumn("Positions FY2025", format="%d"),
        "Log change vs FY2024": st.column_config.NumberColumn("Log change vs FY2024", format="%.2f")})
    st.caption("The highest scores are mostly small, one-off filers. The list holds the 200 highest scores among clients with 10 or more positions.")

    st.subheader("The ten consultancies")
    t = d["risk_top10"].sort_values("pos", ascending=False).rename(
        columns={"Client Key": "Client", "pos": "Positions FY2025", "growth_log": "Log change vs FY2024", "risk": "Risk score"})
    show_table(t, column_config={
        "Risk score": st.column_config.ProgressColumn("Risk score", min_value=0.0, max_value=1.0, format="%.2f"),
        "Positions FY2025": st.column_config.NumberColumn("Positions FY2025", format="%d"),
        "Log change vs FY2024": st.column_config.NumberColumn("Log change vs FY2024", format="%.2f")})

    models = list(dict.fromkeys(["Logistic regression", "Random forest"] + list(cs.model.unique())))[:4]
    pal = [BLUE, ORANGE, "#00b894", YELLOW]
    ch = cs[cs.model.isin(models)]
    yr = alt.X("label_year:O", title="Label year", axis=alt.Axis(labelAngle=0))
    auc = alt.layer(
        alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(color=TEXT2, strokeDash=[4, 4]).encode(y=alt.Y("y:Q", title="AUC")),
        alt.Chart(ch).mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=70, filled=True, stroke="white", strokeWidth=2)).encode(
            x=yr, y=alt.Y("AUC:Q", title="AUC", scale=alt.Scale(domain=[0.3, 0.85]), axis=alt.Axis(format=".2f")),
            color=alt.Color("model:N", scale=alt.Scale(domain=models, range=pal[:len(models)]), legend=alt.Legend(title=None, columns=2)),
            tooltip=[alt.Tooltip("model:N", title="Model"), alt.Tooltip("label_year:O", title="Label year"), alt.Tooltip("AUC:Q", format=".2f"),
                     alt.Tooltip("precision_top10pct:Q", title="Precision, top 10%", format=".0%"), alt.Tooltip("base_rate:Q", title="Base rate", format=".0%")]))
    chart_title("How well does the ranking work? (walk-forward)", "AUC per label year; the dashed line is no skill (0.5). Hover for precision in the top 10%.")
    show_chart(style(auc, 280))
    footer()


def page_help(d):
    header("Method", "How to read this", "Definitions, validation and limits behind every number in this dashboard.")
    t1, t2, t3, t4 = st.tabs(["Data and targets", "Validation and models", "Limits", "Model scores"])
    with t1:
        st.markdown("""
**Data.** US Department of Labor H-1B LCA disclosure files, October 2019 to September 2025 complete, plus July to September 2026.
October 2025 to June 2026 is missing and is never filled with zeros.

**Position.** One certified H-1B worker position on a labour condition application. It is a proxy for hiring demand, not headcount.

**Target A.** Next month and next fiscal year (October to September) positions for the top-10 IT consultancies.

**Target B.** Rising / Stable / Declining for each IT stack across the whole IT market.
""")
    with t2:
        st.markdown("""
**Validation.** Walk-forward: train on FY2020–22 and test FY2023, then add a year and repeat. No shuffling.
Company selection and tuning use training years only.

**Models.** Naive baselines, Ridge, Lasso, Gradient Boosting, ETS, SARIMA and an average of four. Parent-company revenue was tested and did not help.
""")
    with t3:
        st.markdown("""
- Three test years and 27 Target B labels: indicative only.
- 2026 is a policy-shift quarter; normal-year models over-forecast it, and their 80% ranges are too narrow.
- Stack and level come from keyword rules; most positions have generic titles.
- Churn is a proxy; name changes count as churn.
- The hire / hold / reskill table is a rule, not a tested prediction.
""")
    with t4:
        c1, c2 = st.columns(2)
        for col, key, name in ((c1, "sum1", "Next month"), (c2, "sum12", "Yearly planning")):
            with col:
                chart_title(name)
                show_table(d[key].rename(columns={"model": "Model"}).style.format(precision=2, thousands=","))
    footer()


def main():
    st.set_page_config(page_title="Workforce demand forecasting", layout="wide", initial_sidebar_state="expanded")
    st.markdown(CSS, unsafe_allow_html=True)
    d = D.load()
    st.sidebar.markdown('<div class="brand">Workforce Demand &amp;<br>Churn Forecasting</div>'
                        '<div class="brand-sub">IT consultancies · US H-1B LCA data</div>', unsafe_allow_html=True)
    page = st.sidebar.radio("Navigate", PAGES, label_visibility="collapsed")
    st.sidebar.divider()
    st.sidebar.caption("**Coverage** Oct 2019 – Sep 2025, plus Jul – Sep 2026\n\n"
                       "**Test years** FY2023 – FY2025 (walk-forward)\n\n"
                       "Reads saved results from `results/`; nothing is re-trained.")
    {"Overview": page_overview, "Company forecast": page_company, "Stack calls (Target B)": page_stacks,
     "Client risk (churn proxy)": page_clients, "How to read this": page_help}[page](d)


main()
