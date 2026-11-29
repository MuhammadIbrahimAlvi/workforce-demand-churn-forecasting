# EDA findings

Feature-by-feature profile of the raw data (meaning, missing values, cleaning rule): `results/raw_feature_profile.csv`.

Notebook: `notebooks/00_eda.ipynb` | Figures: `results/eda/` | Data: `data/processed/h1b/` (DOL H-1B LCA data, FY2020 to FY2026, FY = Oct to Sep)

## 1. What the data looks like
- Monthly file: **860,229 rows**, **62,314 clients**, 6 designation levels, 13 stacks, Oct 2019 to Sep 2026. No missing values.
- Row grain: client x month x level x stack. Typical row is tiny: median 1 position, 75th percentile 2, maximum 15,232.
- **Coverage gaps (real, not zeros):** Oct 2025 to Jun 2026 is not in the data; FY2026 has only Jul-Sep. Complete fiscal years: **FY2020 to FY2025** (all 12 of 12 months, after the two damaged input files were replaced on 29 Nov 2026). Note: the other figures in this file were written before that rebuild and still need refreshing from `notebooks/00_eda.ipynb`.

## 2. Findings
| # | Finding | Evidence | What it means for modelling |
|---|---|---|---|
| 1 | Demand is **highly seasonal**, but the peak month moves | Mar-Jun holds about 42% of a year's positions on average; the busiest month was Apr in FY2021 (Oct almost as high), Jan in FY2023, May in FY2024 and Jun in FY2025 | Use month-of-year and lag-12 features; expect seasonality to be only partly stable |
| 2 | Demand is **concentrated** | Top 10 clients = 26-40% of positions per year; median client has 2 positions; 68-72% of clients have fewer than 5 positions in a year | Modelling the whole population is noisy; modelling the top companies is sensible |
| 3 | **Stack mix is shifting** | Data-AI share 4.5% (FY2020) to 11.0% (FY2025) and 14.1% in Jul-Sep 2026; IT-Analyst 11.2% to 2.7%; Data-Eng 2.9% to 5.0% | Gives a real "rising / declining stack" signal for the secondary target |
| 4 | **Generic titles dominate** | Software-Other is 59-70% of positions every year | Stack-level forecasts for FE / BE / Mobile are weak (each under 1% of positions); focus on company totals and the larger stacks |
| 5 | **Level mix is moving toward junior** | Senior share 43.6% (FY2020) to 34.7% (FY2025); Junior 4.8% to 10.4%. FY2020 and FY2022 are partial years | Report mix, not totals, for partial years |
| 6 | **New vs continued** | New-employment share of positions: 25.6%, 34.8%, 34.3%, 39.6%, 29.5%, 27.0% (FY2020 to FY2025) | New hiring is the part most exposed to the 2025 fee policy; useful as a feature |
| 7 | Wage tracks level | Position-weighted average: Junior 92k, Mid 106k, Senior 132k, Architect 119k, Management 142k (USD) | Architect below Senior shows that level is a title/wage proxy, not true seniority; state this in the README |
| 8 | **Company names are split** | Amazon appears under at least 6 client keys (Amazon.com Services 285k positions, Amazon Web Services 85k, Amazon Development Center 47k, ...) | Merge related names before choosing the top 10 |
| 9 | Top consultancies file **every month** | Top 10 IT/consulting candidates have no filings in only 5-6.7% of months (Oct 2020 to Sep 2025), and the 5% is exactly the missing Jan-Mar 2022 gap | Clean monthly series, good for forecasting once the missing quarters are re-downloaded |

## 3. Candidate top 10 IT consultancies (ranked on FY2020-FY2022 only, to avoid leakage)
Name variants merged by prefix (notebook section 11). A plain ranking is dominated by product companies, so the list is hand-picked from IT consultancies.

| Rank | Company | Positions FY2020-22 |
|---|---|---|
| 1 | Infosys | 174,697 |
| 2 | Cognizant | 45,955 |
| 3 | Tata Consultancy Services | 28,411 |
| 4 | Wipro | 24,262 |
| 5 | HCL America | 18,924 |
| 6 | Mastech Digital | 17,218 |
| 7 | Capgemini America | 10,201 |
| 8 | Accenture | 9,633 |
| 9 | Compunnel Software (private: no public revenue) | 5,322 |
| 10 | Tech Mahindra | 4,337 |

Reserves: Larsen & Toubro Infotech 4,175; Mphasis 3,950. Excluded: Amazon, Qualcomm, Oracle, Apple, Microsoft, ServiceNow, Uber (product companies) and Deloitte Consulting (management consulting).

## 4. Anomalies investigated
- **Apr 2022 spike (100,599 positions):** Infosys alone filed 39,894 (39.7%); in the other Aprils it filed between about 800 and 13,400. Big filers submit in bursts, so company series will be lumpy.
- **Nov 2020 low (15,946 positions, after 78,256 in Oct 2020):** the largest client holds only 6.4% and the top 5 hold 19.5%, so this is a broad drop, not a company event. Cause not confirmed; treat as a data-timing effect.
- **Dirty employer names:** only 2 clear form-text or placeholder names were found (3 positions in total). Short real names such as HP, CA and 3M are legitimate.

## 5. Items to check before modelling
- Re-download FY2020 Q3 and FY2022 Q2, then re-run the combiner and the notebook.
- FY2026 (Jul-Sep only) is for the stress test, not for yearly comparisons.
