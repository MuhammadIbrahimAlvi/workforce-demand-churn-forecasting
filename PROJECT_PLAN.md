# Workforce Demand and Client Churn Forecasting for Consultancies
### R&D semester project: implementation plan

Owner: Muhammad Ahmed | Status: data prepared, modelling not started | Last updated: 29 Nov 2026 (v3: IT-only scope, field demand from whole market, labour count for top 10 IT companies)

**GitHub repository name:** `workforce-demand-churn-forecasting`

---

## 1. Goal

Help IT consultancies avoid bulk hiring by forecasting **which IT fields will be in demand** and **how many people they will need next**.

**Scope (confirmed 29 Nov 2026): IT only.**
- **IT roles:** only IT occupations are kept (the combiner's tech filter: SOC 15-xxxx computer occupations and 11-3021 computer and information systems managers). Non-tech roles are excluded.
- **IT companies:** the company-level work uses the top 10 IT consultancies (below), not product companies such as Amazon, Google or Microsoft.

**Two levels, one pipeline:**

| Level | Question | Data used | Target |
|---|---|---|---|
| **Market level (all employers)** | Which IT fields (stacks) are rising or declining? | All IT job records of **all** H-1B employers (about 59,000 companies), grouped by stack and month | **Target B:** Rising / Stable / Declining per stack (classification, derived from a stack forecast) |
| **Company level (top 10 IT companies)** | How many people will each company need next? | Monthly Resource Count of the 10 companies, per stack group | **Target A:** next-period Resource Count per company (regression) |

Both targets are produced by the same pipeline (same features, same walk-forward folds, same dashboard) and are shown side by side. Check: the stack mix of the 10 companies' forecast should not contradict the market-level stack trend; where it does, flag it.

**Top 10 IT consultancies** (ranked on FY2020 to FY2022 positions only, related names merged; product companies and non-IT consultancies excluded):

| # | Company | Positions FY2020-22 |
|---|---|---|
| 1 | Infosys | 174,697 |
| 2 | Cognizant | 45,955 |
| 3 | Tata Consultancy Services | 28,411 |
| 4 | Wipro | 24,262 |
| 5 | HCL America | 18,924 |
| 6 | Mastech Digital | 17,218 |
| 7 | Capgemini America | 10,201 |
| 8 | Accenture | 9,633 |
| 9 | Compunnel Software | 5,322 |
| 10 | Tech Mahindra | 4,337 |

Left out on purpose: ServiceNow, Uber, Palo Alto (product companies) and Deloitte Consulting (management consulting, not IT services). Reserve names: Larsen & Toubro Infotech (4,175), Mphasis (3,950). **Note:** Compunnel is private, so its revenue is not public; if revenue is required for all 10, replace it with Larsen & Toubro Infotech.

**Built on top of A and B:**

3. **Client retention proxy** (does a company keep or lose demand next year).
4. **Hire / hold / reskill** guidance, a rule on top of A, B and the retention proxy, not a trained model.
5. **Stakeholder dashboard** (Phase 8) that shows all of the above for non-technical readers.

Target data layout (long format, one row per client x period x level x stack):
`Client | Yearly Revenue | Year | Designation Level | Stack | Resource Count`

---

## 1b. Submission requirements (from Sir Waqas)

**Team lead**
- [ ] Create the GitHub repository (`workforce-demand-churn-forecasting`).
- [ ] Put the **methodology, process and results** in `README.md`. Sir will treat the README as the project report, so it must be written like one.
- [ ] Upload the **code and the dataset with all references**.

**Every team member, including the lead**
- [ ] Write a short document about **your own contribution**. File name = **your roll number** (e.g. `<ROLL_NUMBER>.md` or `.docx`, whichever sir asks for).
- [ ] In it: your **understanding and learning** (brief), and the **challenges you faced** while executing.
- [ ] Include the **GitHub repo link**.
- [ ] It is **not** a project report. No separate report is needed from each member.

**README rule (living document):** the README is updated **as the work happens**, not at the end. After every phase, add a dated entry to the *Process log* and *Challenges log* sections (what we did, why, what happened, what we changed). This is the evidence of methodology and progress.

**README outline**
1. Title, one-paragraph summary, team members (names and roll numbers), and a **Key results at a glance** box at the top (3 to 5 headline numbers, 2 charts, one line on the main limitation, link to the dashboard)
2. Problem statement and objectives
3. Data: source (DOL OFLC LCA disclosure data), what each file is, coverage table, data dictionary
4. Methodology: combine and clean steps, classification of level and stack, feature engineering (lag features), models, walk-forward validation, 2026 stress test
5. **Process log** (dated entries, newest last)
6. **Results**: fold table, plots, stack trends, stress-test findings
7. **Challenges and how we handled them** (dated)
8. Limitations (no revenue, no real churn, proxy labels, H-1B only)
9. How to reproduce (commands, Python/Java versions)
10. References and links
11. Future work

**Challenges already worth recording in the README** (we have met these):
- The first dataset (Kaggle LinkedIn postings) did not match the needed format, so we moved to DOL H-1B data.
- The DOL site could not be downloaded programmatically, so files were downloaded by hand, quarter by quarter.
- Wrong assumption that the Q4 file is cumulative: each quarterly file holds only its own quarter.
- Files with about 500,000 blank formatted rows; one column name differs between years (`H-1B_DEPENDENT`, `H1B_DEPENDENT`, `H_1B_DEPENDENT`).
- Two truncated downloads (FY2020 Q3, FY2022 Q2).
- Overlapping files (the FY2023 Q2 file also holds Q1 cases), removed by case number.
- No revenue and no real churn data in the source.
- Policy break in 2025/2026 (the $100,000 H-1B fee on new petitions), which regularization cannot fix.

**Data on GitHub (size rules)**
- GitHub rejects any file over **100 MB**. The raw quarterly `.xlsx` files (80 to 290 MB each, about 1.5 GB total) **must not** be committed. Add `data/raw/` to `.gitignore` and describe in `data/README.md` how to download them (DOL OFLC performance data page, file names, quarters).
- Commit the **combined outputs** (`h1b_output/`, all files are under 25 MB) and the Java combiner, so anyone can reproduce the raw-to-combined step.
- If sir wants the raw files too, attach them as a **GitHub Release** asset or use Git LFS, or share a Drive link inside `data/README.md`.

---

## 2. Data we have

**Source:** US DOL OFLC LCA disclosure data (H-1B), fiscal years FY2020 to FY2026. A fiscal year runs Oct to Sep (FY2024 = Oct 2023 to Sep 2024).

**Folders on the Mac (`/Users/mialvi/Downloads/archive/`):**

| Folder | Contents |
|---|---|
| `_combiner/` | `H1BCombiner.java`, `README_H1B.md`, `tests/` |
| `h1b_output/` | combined outputs (below) |
| `h1b_data/` | raw quarterly xlsx files (keep originals here) |

**Main outputs in `h1b_output/`:**

| File | Use |
|---|---|
| `workforce_demand_FY2020-2022.csv`, `workforce_demand_FY2023-2026.csv` (also `workforce_demand.csv.gz`) | yearly: client x year x level x stack |
| `workforce_demand_monthly.csv.gz` | monthly: client x month x level x stack. **Main modelling input.** |
| `workforce_demand_h1b_dependent.csv`, `workforce_demand_it_consulting.csv` | consultancy subsets |
| `client_year_summary.csv` | one row per client per year |
| `combine_report.txt` | full trace for the advisor |
| `title_stack_audit.csv`, `classification_sample.csv` | stack/level classification review |

**Resource Count** = certified H-1B worker positions requested on LCAs.

**Coverage status (must be fixed before final results):**

| Fiscal year | Months | Status |
|---|---|---|
| FY2020 | 9 / 12 | `FY2020_Q3` file damaged, re-download |
| FY2021 | 12 / 12 | OK |
| FY2022 | 9 / 12 | `FY2022_Q2` file damaged, re-download |
| FY2023 to FY2025 | 12 / 12 | OK |
| FY2026 | 3 / 12 | Jul to Sep 2026 only. Use as a stress test, never as a full year |

**Known data limits (state these to the advisor):**
- Yearly Revenue is empty (`NA`); DOL data has none.
- Resource Count is H-1B hiring requests in the US, not total headcount.
- Real client churn is not observable; a drop or stop in filings is only a proxy.
- Stack comes from job titles and SOC codes; ~60% of positions fall in "Software-Other". Level is a proxy (title keywords, then DOL wage level).
- Total positions Jul to Sep 2026 are flat vs 2025 (108,532 vs 108,443), but several top employers dropped sharply (Infosys 5,037 to 715, Amazon.com Services 8,394 to 2,952, Wipro 1,152 to 313). Cause not proven.

---

## 3. Plan by phase

> After **each** phase: commit the code, then add a dated entry to the README Process log (and to the Challenges log if something went wrong).

### Phase 0: Complete the data
- [ ] Re-download `FY2020_Q3` and `FY2022_Q2` as single `.xlsx` files (not zipped).
- [ ] Put all quarterly files in `archive/h1b_data/`.
- [ ] Re-run: `java -Xmx8g H1BCombiner.java <archive>/h1b_data <archive>/h1b_output`
- [ ] Check `combine_report.txt` COVERAGE CHECK: FY2020 to FY2025 must each show 12 of 12 months.

### Phase 1: Prepare the modelling dataset
- [ ] Merge related employer names (e.g. Amazon.com Services LLC + Amazon Web Services, Inc.; US/India entities of one group).
- [ ] **Top 10 IT consultancies** are fixed in section 1 (chosen on FY2020 to FY2022 only) and stay the same in every fold. Picking from all years would leak future knowledge.
- [ ] Keep only IT roles (tech filter) for both levels.
- [ ] Build two monthly panels: **(1) market level:** stack x month, all IT employers (for Target B); **(2) company level:** company x stack-group x month for the top 10, plus a company-total series (for Target A). Fill months with no filings with 0.
- [ ] Group stacks too small to forecast (BE, FE, FullStack, Mobile are each under 1% of positions) into one `Dev-other` group, or drop them. Decide in section 7.
- [ ] Build features per row: lag 1, lag 3, lag 12; rolling 3-month mean; month of year; company; share of Senior/Mid/Junior/Architect; share by stack.
- [ ] Add a flag feature `post_sep_2025` (policy period). It can't be learned from 3 months; it is a warning marker only.

### Phase 2: Baselines (the bar to beat)
- [ ] Naive: next period = last period.
- [ ] Seasonal naive: same month last year.
- [ ] 3-month moving average.

### Phase 3: Models
- [ ] **Ridge** regression on lag features (main model). Lasso as a variant for feature selection.
- [ ] **ETS / SARIMA** per company (classical benchmark for trend and seasonality).
- [ ] **Gradient Boosting** on lag features (non-linear check). Random Forest optional.
- Tune with the walk-forward folds only. No shuffled k-fold (it leaks future data).

### Phase 4: Walk-forward (expanding window) validation

| Fold | Train on | Predict |
|---|---|---|
| 1 | FY2020 to FY2022 | FY2023 |
| 2 | FY2020 to FY2023 | FY2024 |
| 3 | FY2020 to FY2024 | FY2025 |

- [ ] Predict monthly, then sum to yearly per company.
- [ ] Report **MAE** and **sMAPE** per company, per fold, per model, against the baselines.
- [ ] One summary table: model x fold x error. If simple models win, say so. That is a valid result.
- [ ] Also report the Target B metrics (Phase 6) in the same folds.

### Phase 5: 2026 stress test (policy shift)
- [ ] Train on FY2020 to FY2025, predict **Jul to Sep 2026** per top company.
- [ ] Compare with the same three months of 2025 as baseline (seasonality).
- [ ] Keep 2026 completely out of Phase 4.
- [ ] Expect over-prediction for companies that dropped. The size of that error is a finding: models trained on history can't see a rule change coming.
- [ ] Add prediction intervals and two scenarios: "drop persists" and "hiring recovers".
- Note on regularization: L1/L2 reduce overfitting with little data; they do not correct for a policy break. Use them for the first reason only.

### Phase 6: Joint targets: Resource Count (A) and declining stacks (B), modelled together
**Idea:** one pipeline produces both outputs. Output B comes from market-level stack forecasts, Output A from the top-10 company forecasts, and a check flags any company whose stack mix goes against the market trend.
- [ ] **Output A (regression, company level):** forecast Resource Count per top-10 company and stack group per month; add up to the company total. Check that the parts add up to the total.
- [ ] **Output B (classification, market level):** forecast each stack's monthly Resource Count across **all IT employers**, then label it **Rising / Stable / Declining** by comparing the forecast for the next 12 months with the actual trailing 12 months. Start with Declining below -10% and Rising above +10%; fix the thresholds on the training period and test +/-5% and +/-15% to show the result is not fragile.
- [ ] **Two routes, compared:** (a) label derived from the Output A forecast; (b) a direct classifier (logistic regression / Random Forest) on the same lag features. Report both. Where they disagree, flag the stack in the dashboard as "uncertain".
- [ ] **Optional joint model** (only if time allows): one model with two outputs, e.g. multi-output gradient boosting or a small neural net with a count head and a class head. Keep it only if it beats the two separate routes.
- [ ] **Evaluate A and B in the same walk-forward folds.** A: MAE, sMAPE. B: macro-F1, precision and recall of the *Declining* class, confusion matrix. Baseline for B: "trend stays the same as last year".
- [ ] **Watch class balance:** if few stacks decline, use macro-F1 (not accuracy) and say how many examples each class has.
- [ ] **Churn proxy:** label a client "at risk" when next-year positions drop sharply or reach zero; logistic regression or Random Forest; check class balance.
- [ ] **Hire / hold / reskill rule:** rising stack and retained client = hire; flat = hold; declining stack = reskill. Present as a rule, not a prediction.

### Phase 7: Revenue (optional upgrade)
- [ ] Fill `revenue_lookup_template.csv` for the top consultancies from public annual reports, re-run the combiner, and test revenue as a feature.

### Phase 8: Stakeholder dashboard (visuals for non-technical readers)
**Audience:** consultancy leadership, HR and resource managers. They want decisions, not model details.

**Tool options (pick one in section 7):**
| Option | What it is | Pros | Cons |
|---|---|---|---|
| **A. Streamlit app (recommended)** | Python app in the repo (`dashboard/app.py`), run with `streamlit run` | Same language as the models, lives in the GitHub repo, interactive filters, easy for sir to run | Needs Python installed to demo |
| **B. Static HTML dashboard** | One self-contained page (built with Claude), opened in a browser or shared by link | No install, easy to present, works offline | Less flexible for live filtering of big data |
| **C. Power BI / Tableau** | BI tool on the output CSVs | Familiar to business users | Not reproducible from the repo, licensing |

**Pages to build:**
1. **Overview:** headline KPIs (total positions, year-on-year change, number of rising and declining stacks), data coverage and a one-line caveat.
2. **Company forecast:** actual vs predicted Resource Count per company with a prediction interval; pick a company from a dropdown.
3. **Stack trends:** heatmap or small multiples of Rising / Stable / Declining per stack, with the forecast change in %.
4. **Hire / hold / reskill table:** one row per company and stack with the recommended action and a confidence flag.
5. **Client risk:** clients ranked by churn-proxy risk.
6. **Model quality:** accuracy table vs baseline for each fold, and the 2026 stress-test result.
7. **Data and limits:** coverage chart, definition of Resource Count, and the proxy warnings.

**Dashboard rules:** every chart has a plain-English title that states the takeaway; units and period on every axis; partial years and the 2026 policy break clearly marked; colour-blind-safe palette; no dual axes; the same company or stack always keeps the same colour; a "how to read this" note on each page; show uncertainty (intervals), never a single number alone.
- [ ] Choose the tool (A recommended).
- [ ] Build pages 1 to 7 from the saved results files (not by re-running models).
- [ ] Add screenshots of 2 to 3 pages to the README and link the dashboard.
- [ ] Test it with one non-technical reader: can they say what to do for one company in under a minute?

### Phase 9: GitHub repo, README and submission
- [ ] Create the repo `workforce-demand-churn-forecasting` (public or as sir requires) and invite team members.
- [ ] Add `.gitignore` (excluding `data/raw/`), `requirements.txt`, `references.md`.
- [ ] Upload code (`combiner/`, `src/`, `notebooks/`, `dashboard/`, `tests/`) and the combined data (`data/processed/`) with `data/README.md` (sources, download steps, file dictionary).
- [ ] Final README pass using the outline in section 1b: methodology, process log, results (fold table, plots, stack trends, 2026 stress test), challenges, limitations, reproduction steps, references.
- [ ] Each team member writes their contribution document (file named by roll number, with the repo link) and submits it as sir asks.
- [ ] Final check: README renders correctly on GitHub, links work, no files over 100 MB, reproduction steps tested from a clean clone.

---

## 4. Evaluation rules
- Only walk-forward validation; test years always later than train years.
- Metrics: MAE, sMAPE (RMSE optional). Always report next to the naive baseline.
- Complete years only for yearly results: FY2020 to FY2025 after Phase 0. FY2026 only in the stress test.
- Report results per company, not just the average.
- Classification (Target B): macro-F1, precision and recall of the Declining class, confusion matrix, compared with the "same trend as last year" baseline.
- Every result table shows the baseline next to the model and states the number of test points behind it.

## 4b. Good practices to follow (and show in the README)

**EDA (extends `notebooks/00_eda.ipynb`)**
- [ ] Data dictionary: every column, unit, and how it was derived (levels, stacks).
- [ ] Coverage heatmap (company x month) to show gaps clearly.
- [ ] Investigate the two odd swings (Nov 2020 dip, Apr 2022 spike) and write down the answer.
- [ ] Seasonal decomposition (STL) of the total and of 2 to 3 top companies: trend, season, remainder.
- [ ] Autocorrelation plots (ACF/PACF) to justify the lag choices (1, 3, 12).
- [ ] Stationarity check (ADF test) on the main series, and what we did about it.
- [ ] Concentration view (Pareto/Lorenz curve of positions per client) to justify "top 10 only".
- [ ] Outlier and anomaly review before any cleaning; record what was removed and why.
- [ ] Class balance table for Target B and the churn label.

**Data and leakage**
- [ ] Time-based splits only; no shuffling; the top-10 list and any scaling or thresholds are computed from the training window only.
- [ ] A leakage checklist in the README (what each feature uses, and that it is known at prediction time).
- [ ] Keep raw data untouched; every cleaned file is produced by code (the combiner) so it can be re-created.
- [ ] Record file checksums or row counts of the input files in the report so the data version is traceable.

**Training and validation**
- [ ] Fixed random seeds; scikit-learn Pipelines so preprocessing is part of the model.
- [ ] Baselines first (naive, seasonal naive, moving average), then models in order of complexity.
- [ ] Tune hyper-parameters **inside** each training window (nested walk-forward), never on the test year.
- [ ] Feature ablation: show what each group of features adds (lags only, + season, + mix, + policy flag).
- [ ] Residual analysis: errors by company, by stack, by month; are they random or biased?
- [ ] Prediction intervals (quantile or conformal) and report their coverage.
- [ ] Interpretability: Ridge/Lasso coefficients, permutation importance (SHAP optional) for tree models.
- [ ] Compare models fairly: same folds, same metrics, same data; optional Diebold-Mariano test for forecast accuracy.
- [ ] Save every run's settings and metrics to a results table (CSV) so the README can quote it.

**Reporting and highlighting**
- [ ] README "Key results at a glance" box at the top; the fold table and 2 to 3 key charts directly under it.
- [ ] Each chart: takeaway title, units, period, baseline shown, partial years marked.
- [ ] A "What worked / what did not" section; negative results are reported, not hidden.
- [ ] Model card (`docs/model_card.md`): purpose, data, metrics, intended use, known limits, who should not rely on it.
- [ ] Ethics and data note: public, employer-level data; no individuals; H-1B requests are not headcount.
- [ ] Limitations repeated next to the results they affect, not only at the end.

**Reproducibility and code quality**
- [ ] `requirements.txt` with pinned versions; one command to run each notebook in order.
- [ ] Reusable code in `src/`, notebooks only for exploration and figures.
- [ ] Small tests for data prep (we already have synthetic-data tests for the combiner); add tests for lag features and the label thresholds.
- [ ] A `config` file for top-10 list, thresholds, fold years and seeds.

**Team and GitHub**
- [ ] Task board (GitHub Projects or a table in the README) with an owner per task, so each member's contribution document is easy to write.
- [ ] Commit per phase with clear messages; one branch per member; merge through a pull request that another member reviews.
- [ ] Dated Process log and Challenges log in the README, updated after every phase.

---

## 5. Repository layout (GitHub)
```
workforce-demand-churn-forecasting/
  README.md                  project report: methodology, process log, results, challenges
  references.md              papers, data sources, links
  requirements.txt           pandas, scikit-learn, statsmodels, matplotlib
  .gitignore                 excludes data/raw/
  config.yaml                top-10 list, thresholds, fold years, seeds
  src/                       reusable code: panel building, features, models, metrics
  tests/                     tests for data prep, lag features, label thresholds
  data/
    README.md                sources, download steps, file dictionary, coverage table
    processed/               combined csv files from the combiner (under 25 MB each)
    raw/                     NOT committed (DOL quarterly xlsx files)
  combiner/                  H1BCombiner.java, tests/, README_H1B.md
  notebooks/
    00_eda.ipynb             exploratory data analysis (done)
    01_build_panel.ipynb     merge names, top 10, monthly panel, features
    02_baselines.ipynb
    03_models_walkforward.ipynb
    04_stress_test_2026.ipynb
    05_joint_targets_count_and_stack_trend.ipynb
  dashboard/                 stakeholder dashboard (Streamlit app or static HTML) + screenshots
  results/                   figures, metrics tables, EDA_FINDINGS.md, model results
  docs/model_card.md         purpose, data, metrics, limits
  docs/contributions/        optional copies of each member's <ROLL_NUMBER> document
```

## 6. Risks
| Risk | Handling |
|---|---|
| Only ~6 yearly points per company | Train on monthly data (72 points), sum to yearly |
| Policy break in 2025/2026 | Stress test, intervals, scenarios, flag feature |
| Damaged/missing input files | Phase 0 re-downloads; combiner now lists skipped files |
| Entity-name splits (subsidiaries) | Manual merge for the top 10 |
| Small stacks too sparse to forecast (BE, FE, FullStack, Mobile under 1% each) | Group into `Dev-other` or drop; say so in the README |
| Few declining examples, so Target B is imbalanced | Use macro-F1 and per-class recall; report class counts |
| Count forecast and stack label disagree | Derive B from A and compare with a direct classifier; flag disagreements |
| Proxy labels (churn, level, stack) | State clearly in the README |
| Raw files too large for GitHub (100 MB limit) | Do not commit raw; document download steps; use Release/LFS/Drive if needed |
| README written only at the end | Update the README log after every phase |

## 7. Decisions
**Decided (29 Nov 2026):**
- Scope is IT only: IT roles, and IT consultancies for the company level.
- Field (stack) demand comes from the whole market; labour count comes from the top 10 IT companies listed in section 1.
- Prediction grain: market = stack x month; company = company x stack group x month.

**Still open:**
1. **Revenue:** skip for now, or source it in Phase 7? (Compunnel is private; swap for Larsen & Toubro Infotech if revenue is needed.)
2. **Earlier years:** add FY2018 to FY2019 for a longer history if the models need it.
3. **Small stacks:** group BE / FE / FullStack / Mobile into `Dev-other`, or leave them out?
4. **Declining threshold:** start at -10% / +10%? Sir may have a view.
5. **Dashboard tool:** Streamlit (recommended), static HTML, or Power BI?
6. **Proposal gaps** (survival analysis, MASE/WAPE/AUC/C-index, deep models, layoffs data): which to add? See the chat notes.
