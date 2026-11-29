# workforce-demand-churn-forecasting

**Workforce Demand and Client Churn Forecasting for Consultancies** (R&D semester project)

This README is the project report. It is updated as the work progresses: methodology, process, results and challenges.

> **Status:** data collection, cleaning, EDA and the modelling panels are done. Phases 1-4 (modelling panels, baselines, learned models and walk-forward validation) are done; the 2026 stress test, Target B and the dashboard (Phases 5-9 in `PROJECT_PLAN.md`) have not started. Sections marked *(to be filled)* are completed as results arrive.

---

## 1. Problem and goal
IT consultancies hire ahead of demand and are hurt when demand drops (over-hiring, bench cost, layoffs). We forecast:

| Level | Question | Data | Target |
|---|---|---|---|
| **Whole IT market** | Which IT fields (stacks) are rising, stable or declining? | All IT employers | **B:** Rising / Stable / Declining (classification) |
| **Top 10 IT consultancies** | How many people will each need next? | Top 10 IT consultancies | **A:** next Resource Count (regression) |

Scope is IT only. Full plan, phases and decisions: [`PROJECT_PLAN.md`](PROJECT_PLAN.md).

## 2. Data
- **Source:** US Department of Labor, H-1B Labor Condition Application (LCA) disclosure data, FY2020 - FY2026 (fiscal year = Oct to Sep). https://www.dol.gov/agencies/eta/foreign-labor/performance
- **Why this source:** the Kaggle LinkedIn postings dataset was tried first and was not suitable (no company-level, time-consistent counts). The attempt is kept in `data/processed/kaggle_linkedin_attempt/`.
- **Target table format:** `Client | Yearly Revenue | Year | Resource Count | Designation Level | Stack`. Yearly Revenue is `NA` (not in DOL data).
- **Final modelling table:** `data/processed/h1b/workforce_demand_monthly.csv.gz`, one row per **client x month x level x stack**: 860,229 rows, 62,314 employers, 6 levels, 13 stacks.
- **Coverage:** FY2020 to FY2025 are complete (12 of 12 months each; two damaged downloads were replaced on 29 Nov 2026). FY2026 has Jul-Sep only and is used as a policy-shift stress test.
- **Raw files** (about 2.5 GB) are not in the repo (GitHub 100 MB file limit). Download links and steps: `combiner/README_H1B.md`.

## 3. Methodology

### 3.1 Cleaning and structuring (`combiner/H1BCombiner.java`)
A Java 11 program reads the 25 raw quarterly Excel files as a stream and writes the clean tables. Every drop is logged in `data/processed/h1b/combine_report.txt`.

| Step | Technique | Effect |
|---|---|---|
| Empty rows | Ignore rows that only hold cell formatting | 5,085,782 rows ignored |
| Duplicates | Remove by `CASE_NUMBER` (quarterly files overlap) | 485,455 removed |
| Status | Keep `CERTIFIED` only | 244,424 withdrawn / denied removed |
| Visa class | Keep `H-1B` only (drop E-3, H-1B1) | 70,196 removed |
| Result | Certified H-1B records | 2,808,699 kept |
| Dates | Month from decision date; fiscal year Oct-Sep | |
| Employer names | Case, punctuation, legal suffixes (INC, LLC, LTD) and trailing US/USA removed | merges spellings |
| Positions | Blank or 0 worker positions counted as 1 | |
| Designation level | Job-title keyword, else DOL prevailing-wage level (I Junior, II Mid, III/IV Senior), else `Unspecified` | 6 levels |
| Stack | Title regex rules, else SOC occupation code, else generic title with IT SOC code | 13 stacks + Non-Tech |
| Tech filter | Non-tech roles removed | 856,884 records excluded |
| Wage | Converted to annual USD using the wage unit | position-weighted average per row |
| Structure | Aggregated to client x month x level x stack: Resource Count, LCA Filings, New Employment Positions | time series per client |

A synthetic-data test (`combiner/tests/`) checks the combiner against an independent verifier.

### 3.2 Missing data
- **No missing values** in the final table.
- **Missing months** (Apr-Jun 2020, Jan-Mar 2022, Oct 2025 - Jun 2026) are shown as gaps, never as zeros. Incomplete windows are excluded from training and scoring rather than filled with invented numbers.
- A client with no row in a month means no filing: a real zero, filled only inside complete windows when the panel is built.
- Wage statistics use only rows with 20,000 - 600,000 USD per year.
- Outliers (largest row 15,232 positions) are real bulk filings and are kept.

### 3.3 Exploratory data analysis (`notebooks/00_eda.ipynb`)
The notebook has 13 numbered sections in two parts, each with a question, a chart or table, and a "what we see" note.
- **Part A, understand and clean:** the data and its grain; every raw feature profiled (meaning, missing values, what we observed, cleaning decision; full table in `results/raw_feature_profile.csv`); the cleaning pipeline with exact counts; missing data, outliers and dirty names; the final table's data dictionary.
- **Part B, explore:** demand over time, seasonality, concentration, level and stack mix, new vs continued and wages, which companies to model (training years only, to avoid leakage), anomalies and quality checks, and a summary of what each finding means for modelling.

Conventions: features are understood before cleaning, and each cleaning rule points back to the feature behind it; one colour theme (blue = demand, grey = missing or out of scope, ordered levels on a blue ramp, one fixed colour per stack); every chart title states the finding. Written findings: [`results/EDA_FINDINGS.md`](results/EDA_FINDINGS.md); charts: `results/eda/`.

### 3.4 Modelling plan *(not started)*
- **Validation:** walk-forward (expanding window). Train FY2020-2022, predict 2023; add 2023, predict 2024; and so on. Never k-fold, because it would use the future to predict the past.
- **Features:** lag 1, 3 and 12, rolling mean, month of year, level and stack mix, `post_sep_2025` policy flag.
- **Baselines:** naive, seasonal naive, moving average.
- **Models:** Ridge / Lasso, ETS / SARIMA, Gradient Boosting; Target B by forecast-derived label and a direct classifier.
- **Metrics:** MAE, sMAPE, prediction intervals (A); macro-F1, per-class precision and recall, confusion matrix (B).
- **2026 policy shift:** the 2025 H-1B fee proclamation is a distribution shift. Regularisation does not fix it, so we use a flag feature, intervals and a separate stress test.

## 4. Key results at a glance
EDA (see `results/EDA_FINDINGS.md`):
- Demand is strongly seasonal; the peak month moves between years (Apr FY2021, Jan FY2023, May FY2024, Jun FY2025).
- Top 10 clients (any employer) hold 26-41% of positions each year; the median client files 2 positions.
- Data-AI share grew from 4.3% (FY2020) to 11.0% (FY2025); IT-Analyst fell from 10.7% to 2.7%.
- Junior share rose from 6.1% to 10.4%; Senior fell from 40.7% to 34.7%.
- Top consultancies file nearly every month, so their series are clean enough to forecast, but big filers submit in bursts (Infosys alone is 40% of Apr 2022), so series are lumpy.

Modelling panels (Phase 1, `notebooks/01_build_panel.ipynb`):
- The 10 target consultancies filed 17.9% of all IT positions in FY2020, 22.8% in FY2021 and 9.6% in FY2025, so Target A describes these consultancies, not the whole market.
- Company series are lumpy (variation relative to the mean: Compunnel 0.2, Infosys 1.5, HCL America 2.8); about 38% of company-by-stack rows are zero, so Target A is judged on company totals.
- Gap months (Oct 2025 to Jun 2026) are left out, never filled with zeros; 8 integrity and leakage tests pass (`tests/test_panels.py`).

Baselines (Phase 2, `notebooks/02_baselines.ipynb`, walk-forward test years FY2023 to FY2025, one-step-ahead):
- Naive (last month) is the best baseline on average: sMAPE 36.3%, MAE about 271 positions, 49% of months within 25%. Seasonal naive: 38.1% / 408. 3-month average: 41.8% / 295.
- No single baseline wins everywhere: seasonal naive is best for 6 of the 10 companies, naive for 4; seasonal naive fails on burst filers (Infosys misses by about 2,750 positions a month).
- Learned models had to beat the best baseline per company (`results/phase2/baseline_to_beat.csv`).

Learned models (Phases 3-4, `notebooks/03_models_walkforward.ipynb`, same three folds, mean over 10 companies x 3 folds):
- **Next month:** sMAPE 36.3% for naive falls to 29.3% for the average of Ridge, Gradient Boosting, ETS and SARIMA, 30.2% for Lasso and 30.8% for Ridge (MAE about 271 to about 200 positions). Lasso and the average beat naive in 26 of 30 company-fold pairs (p < 0.001, paired test; indicative, as pairs are not fully independent).
- **Yearly planning (12 months ahead from September, summed to the fiscal year):** Ridge 34.4% and the average 33.7% against 45.8% (naive) and 38.1% (seasonal naive). Yearly company totals are off by 19% on average (median 12 to 16%); for the 10-company total Ridge is within 3% in FY2023 and FY2024 and 22% too low in FY2025.
- Simple linear models win: Gradient Boosting does not beat Ridge, and ETS and SARIMA do not beat naive clearly. Baselines still win for Compunnel, Mastech Digital, HCL America and Tech Mahindra (Ridge); Infosys stays the hardest (46 to 51% at best).

Model results: *(to be filled)*

## 5. Challenges and how we handled them
| Challenge | What happened | Fix |
|---|---|---|
| Kaggle LinkedIn data unusable | No consistent company-level counts over time | Switched to DOL H-1B data |
| Wrong assumption about Q4 files | We assumed Q4 holds the whole year; each file holds only its own quarter | Download all four quarters of every year; added a months-per-year coverage check |
| Overlapping and duplicate files | Some files repeat earlier cases | De-duplicate by case number |
| Huge files with blank rows | 50-290 MB files with ~500k formatted empty rows | Streaming reader, blank-row filter |
| Changing column names | The "H-1B dependent" column has 3 spellings | Alias table per field |
| Damaged downloads | FY2020 Q3 and FY2022 Q2 are truncated | Combiner skips and reports unreadable files; files to be re-downloaded |
| File size limits | GitHub allows 100 MB per file | Outputs split by year or gzipped; raw files excluded |
| Split company names | Amazon appears under 6+ keys | Merge names before choosing the top 10 |
| Product vs consulting companies | Ranking by size picks Amazon, Qualcomm, ServiceNow | Top 10 chosen from IT consultancies only |
| Policy shift in 2026 | New H-1B fee changes demand | Flag feature, intervals, separate stress test |
| Level is a proxy | Architect wage is below Senior | Report level as a title/wage proxy, not true seniority |

## 6. Repository layout
```
combiner/            Java combiner, how-to, synthetic tests
data/processed/h1b/  clean tables + combine_report.txt (audit trail)
data/processed/panels/ market_panel.csv, company_panel.csv (Phase 1)
config.yaml          settings for the whole pipeline (top 10, folds, features)
src/                 panels.py (panels), evaluate.py (baselines, metrics), models.py and run_models.py (learned models, walk-forward)
tests/               integrity and leakage tests
notebooks/           00_eda.ipynb, 01_build_panel.ipynb, 02_baselines.ipynb, 03_models_walkforward.ipynb
results/             EDA_FINDINGS.md, raw_feature_profile.csv, eda/, phase1/, phase2/ (baseline scores), phase3/ (model scores, charts)
PROJECT_PLAN.md      full plan, phases, decisions
requirements.txt     Python dependencies
```

## 7. How to reproduce
1. Download all quarterly files FY2020 - latest from the DOL link above (steps in `combiner/README_H1B.md`).
2. `java -Xmx8g combiner/H1BCombiner.java <raw_folder> <output_folder>` (about 5-6 minutes for 25 files).
3. `pip install -r requirements.txt`, then open `notebooks/00_eda.ipynb`.

## 8. Limitations
- Counts are H-1B certified worker positions, a proxy for hiring demand and not total hiring.
- Stack and level come from keyword rules; about 59-70% of positions have generic titles (`Software-Other`).
- FY2020 and FY2022 are incomplete until the two files are re-downloaded; FY2026 covers Jul-Sep only.
- Yearly revenue is not available from this source.

## 9. References
- US Department of Labor, Office of Foreign Labor Certification, LCA Programs disclosure data: https://www.dol.gov/agencies/eta/foreign-labor/performance
- Project plan: `PROJECT_PLAN.md`
