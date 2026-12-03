# TESTING

Test plan and test report for **Workforce Demand and Client Churn Forecasting**.
It says what is tested, how to run it, which project rule each test protects, and what is **not** tested yet.
Owner: SQA. Keep it current: when a test is added, changed or removed, update sections 3, 4 and 7.

---

## 1. Scope

| Area | Covered by | Automated? |
|---|---|---|
| Data cleaning (Java combiner) | `combiner/tests/` synthetic-data test | Yes, but run by hand (not in `pytest`) |
| Modelling panels and features (Phase 1) | `tests/test_panels.py` | Yes |
| Baselines and metrics (Phase 2) | `tests/test_evaluate.py` | Yes |
| Learned models, walk-forward validation (Phases 3-4) | `tests/test_models.py` | Yes |
| 2026 stress test (Phase 5) | `tests/test_stress.py` | Yes |
| Target B, company-by-stack split, churn proxy (Phase 6) | `tests/test_phase6.py` | Yes |
| Revenue features (Phase 7) | `tests/test_revenue.py` | Yes |
| Dashboard (Phase 8) | `tests/test_dashboard.py` + manual checklist (section 6) | Partly |
| Notebooks (`notebooks/*.ipynb`) | Nobody | **No** (see section 8) |

Out of scope: the accuracy of the DOL source data itself, and the results of the models. The tests check that the method is correct (no leakage, right windows, right sums), not that the forecasts are good.

## 2. How to run

**Prerequisites**
- Python 3.11+ and `pip install -r requirements.txt`
- The data and results committed in the repo: `data/processed/h1b/workforce_demand_monthly.csv.gz`, `data/processed/panels/*.csv`, `results/phase3`, `results/phase5`, `results/phase6`. The raw DOL files are **not** needed.

**Python suite** (from the project root, about 3 minutes)
```bash
python -m pytest tests -q
```
Expected result: `43 passed, 1 xfailed` (the xfail is explained in section 5). Some statsmodels `ConvergenceWarning` / `EstimationWarning` lines are normal; they are warnings, not failures.

One file only, or one test:
```bash
python -m pytest tests/test_models.py -q
python -m pytest tests/test_panels.py::test_gap_months_are_absent_not_zero -q
```

**Java combiner test** (synthetic data, about 1 minute; needs Java 11+)
```bash
python -I combiner/tests/gen_test_lca.py <tmp>/testdata <tmp>/expected.json
java -Xmx2g combiner/H1BCombiner.java <tmp>/testdata <tmp>/out
python -I combiner/tests/verify_test_lca.py <tmp>/out <tmp>/expected.json
```
Expected: every line `PASS`, last line `ALL PASS`. The expected values are hand-labelled, not produced by the Java rules, so this is an independent check.

**Order matters when results are rebuilt.** Tests in Phases 5, 6 and 8 read saved files. After changing a model, re-run in this order before testing:
`python -m src.panels` → `python -m src.run_models` → notebook 03 → `python -m src.run_stress` → notebook 04 → `python -m src.run_phase6`.

## 3. Test inventory (44 tests)

### `tests/test_panels.py` (Phase 1, 9 tests)
| Test | Checks |
|---|---|
| `test_market_total_matches_raw` | Market total per month equals the raw table sum |
| `test_stack_groups_add_up_to_total` | Stack groups add up to the market total |
| `test_company_stacks_add_up_to_company_total` | Company-by-stack cells add up to the company total |
| `test_gap_months_are_absent_not_zero` | Oct 2025 - Jun 2026 are missing rows, not zeros; 75 observed months |
| `test_lag_and_rolling_are_calendar_based` | Lags and rolling means use calendar months |
| `test_stress_rows_do_not_bridge_the_gap` | 2026 rows do not use gap months; policy flag set from Oct 2025 |
| `test_no_leakage_features_ignore_current_month` | Doubling a month changes its target but none of its own features |
| `test_top10_ranking_uses_training_years_only` | Top-10 order and reserves use FY2020-22 only |
| `test_no_candidate_outside_the_top10_ranks_above_the_tenth` | CGI / Zensar rank below the 10th company (**xfail**, section 5) |

### `tests/test_evaluate.py` (Phase 2, 5 tests)
| Test | Checks |
|---|---|
| `test_metrics_hand_values` | MAE, WAPE, sMAPE, MASE scale against hand-computed values |
| `test_baselines_use_only_earlier_months` | Naive, seasonal naive and 3-month average use earlier months only |
| `test_folds_test_years_follow_training_years_and_are_complete` | Each test year follows its training years and has 12 months |
| `test_no_stress_or_gap_months_in_scoring` | Scoring uses Oct 2022 - Sep 2025 only |
| `test_scores_complete_for_every_company_fold_model` | 10 companies x 3 folds x 3 baselines, no missing scores |

### `tests/test_models.py` (Phases 3-4, 5 tests)
| Test | Checks |
|---|---|
| `test_features_use_only_months_up_to_origin` | Features ignore every month after the forecast origin |
| `test_training_targets_end_before_the_test_year` | Training targets stop before the test year, for horizons 1, 6, 12 |
| `test_baselines_agree_with_phase2` | Phase 3 baselines equal the Phase 2 baselines |
| `test_changing_a_test_month_never_changes_its_own_forecast` | 12-step forecasts use nothing from the test year; a month never sees itself |
| `test_full_run_is_complete_and_nothing_fell_back` | Every model x task present, no fallbacks, ensemble = log-mean, yearly = sum of months |

### `tests/test_stress.py` (Phase 5, 5 tests)
| Test | Checks |
|---|---|
| `test_training_stops_in_september_2025_and_months_are_right` | Training ends Sep 2025; Jul-Sep 2026 are horizons 10-12 |
| `test_forecasts_do_not_depend_on_2026_actuals` | Changing the 2026 actuals changes scoring but no forecast |
| `test_seasonal_naive_is_july_to_september_2025` | Seasonal naive uses Jul-Sep 2025 |
| `test_intervals_are_ordered_and_scores_complete` | low <= forecast <= high; scores for every company and model |
| `test_scenarios_order_and_full_year_has_twelve_months` | "Drop persists" <= "hiring recovers"; full year has 12 months |

### `tests/test_phase6.py` (Phase 6, 7 tests)
| Test | Checks |
|---|---|
| `test_label_thresholds` | Rising / Stable / Declining cut-offs at +-10% (and +-5%, +-15%) |
| `test_labels_are_next_year_over_trailing_year` | 27 labels; growth = next 12 months / trailing 12 months; Software-Other excluded |
| `test_direct_classifier_training_is_purged_and_ignores_the_future` | Classifier training rows end before the test origin (purge) |
| `test_features_at_origin_ignore_later_months` | Target B features ignore months after the origin |
| `test_company_stack_cells_add_up_to_company_total` | Top-down split keeps the company total; shares add to 1 |
| `test_churn_features_use_only_the_current_and_past_years` | Changing next year changes only the churn label, not the features |
| `test_precision_at_top_is_computed_on_the_highest_scores` | Top-10% precision / recall on a hand example |

### `tests/test_revenue.py` (Phase 7, 4 tests)
| Test | Checks |
|---|---|
| `test_revenue_is_used_only_after_it_is_reported` | Revenue is used only 3 months after its fiscal year ends |
| `test_changing_future_revenue_does_not_change_earlier_features` | Future revenue never changes earlier features |
| `test_companies_with_a_public_series_are_tested_and_others_are_left_out` | Compunnel and TCS are left out; Infosys and Wipro are in |
| `test_every_revenue_row_has_a_source` | Every revenue figure has a source and is positive |

### `tests/test_dashboard.py` (Phase 8, 9 tests)
| Test | Checks |
|---|---|
| `test_headline_matches_saved_results` | Overview numbers equal the saved results (12,894 / 5,730 / 52,250) |
| `test_every_company_has_history_forecasts_and_a_scenario` | Each company: 72 + 3 months of history, 36 next-month and 3 stress forecasts |
| `test_calls_cover_nine_stacks_with_valid_labels` | 9 stack calls with valid labels; exposure shares add to 1 |
| `test_each_page_runs_without_error` (x5) | Every page opens without an exception |
| `test_company_page_works_for_every_company_and_model` | Every company and every model option renders |

## 4. Traceability: project rule → test

The project rules come from `.agent.md` and `PROGRESS.md`. Each one should be enforced by at least one test.

| # | Project rule | Enforced by | Status |
|---|---|---|---|
| R1 | Walk-forward validation, never shuffled; test years follow training years | `test_folds_test_years_follow_training_years_and_are_complete`, `test_training_targets_end_before_the_test_year` | Covered |
| R2 | No leakage: features use only past months | `test_no_leakage_features_ignore_current_month`, `test_features_use_only_months_up_to_origin`, `test_changing_a_test_month_never_changes_its_own_forecast`, `test_features_at_origin_ignore_later_months` | Covered |
| R3 | No label leakage in the direct Target B classifier (purge) | `test_direct_classifier_training_is_purged_and_ignores_the_future` | Covered |
| R4 | Company selection uses training years (FY2020-22) only | `test_top10_ranking_uses_training_years_only`, `test_no_candidate_outside_the_top10_ranks_above_the_tenth` | Partly: xfail, section 5 |
| R5 | Gaps are gaps, not zeros | `test_gap_months_are_absent_not_zero`, `test_stress_rows_do_not_bridge_the_gap` | Covered |
| R6 | FY2026 is a separate stress test, never in yearly results | `test_no_stress_or_gap_months_in_scoring`, `test_training_stops_in_september_2025_and_months_are_right`, `test_forecasts_do_not_depend_on_2026_actuals` | Covered |
| R7 | Fiscal year = Oct to Sep | `test_folds_test_years_follow_training_years_and_are_complete`, `test_labels_are_next_year_over_trailing_year` | Covered |
| R8 | Aggregates add up (stacks to total, cells to company) | `test_stack_groups_add_up_to_total`, `test_company_stacks_add_up_to_company_total`, `test_company_stack_cells_add_up_to_company_total` | Covered |
| R9 | No silent model fallbacks | `test_full_run_is_complete_and_nothing_fell_back`; runtime asserts in `run_all`, `run_stress`, `run_phase6` | Covered |
| R10 | External data (revenue) used only once it was public | `test_revenue_is_used_only_after_it_is_reported`, `test_changing_future_revenue_does_not_change_earlier_features` | Covered |
| R11 | Churn features known at the end of the year; label is next year | `test_churn_features_use_only_the_current_and_past_years` | Covered |
| R12 | Cleaning rules (dedupe, certified only, H-1B only, tech filter, name merge) | Java synthetic test (`verify_test_lca.py`) | Covered, manual run |
| R13 | Dashboard shows the saved results, not new numbers | `test_headline_matches_saved_results` | Covered |
| R14 | Results are reproducible from code | Nobody | **Gap** (section 8) |

## 5. Known failures

| Test | Why it fails | When to remove the mark |
|---|---|---|
| `test_no_candidate_outside_the_top10_ranks_above_the_tenth` (xfail) | On FY2020-22 positions, CGI Technologies and Zensar Technologies rank above Compunnel Software and Tech Mahindra (see `config.yaml`, `to_confirm`). The top 10 are not strictly the 10 largest. | When the advisor decides: either swap them in, or write the exclusion rule into `config.yaml` and the README, then drop the `xfail` mark. |

## 6. Manual dashboard checklist

Automated tests prove the pages load; they cannot judge how the pages look. Run `streamlit run dashboard/app.py` from the project root and tick each line before a release or demo.

- [ ] Every page in the sidebar opens with no red error box
- [ ] Overview: four KPI cards show numbers; both charts render; the four finding cards read correctly
- [ ] Company forecast: try at least 3 companies, each of the 3 models, and both time ranges
- [ ] Hovering a month shows one tooltip with actual, forecast and (for 2026) the 80% range
- [ ] The grey "No data" band sits over Oct 2025 - Jun 2026 and its label does not cover any line
- [ ] Stack calls: the call colours match the legend; the warning text names the right stacks
- [ ] Client risk: both sliders change the table; the risk bars fill 0 to 1
- [ ] How to read this: all four tabs open
- [ ] No text overlaps or is cut off at a normal laptop width (about 1366 px)

## 7. Test run log

Add one line per run that matters (before a merge, a demo or the submission).

| Date | Branch / commit | Environment | Result | By |
|---|---|---|---|---|
| 2026-12-03 | `umair` / `5a990c5` | Python 3.13, pandas 3.1.2, Streamlit 1.68.0, Altair 6.3.0 | 43 passed, 1 xfailed, 9 warnings (statsmodels convergence), 2 m 42 s | UmairKhan9 |

## 8. Known gaps (not tested yet)

Ordered by risk. Each one is a candidate GitHub issue.

1. **No CI.** Tests run only when someone remembers. Add a GitHub Actions workflow that runs `pytest` on every push and pull request.
2. **Results not reproducible from `src/` alone (R14).** `summary_1step.csv`, `summary_12step.csv`, `by_company_ridge.csv` and `scenarios_table.csv` are written only by notebooks 03 and 04, and nothing checks that the saved results match a fresh run.
3. **Saved panels can go stale.** Phase 6 and the dashboard read `data/processed/panels/*.csv`; no test compares them with `panels.build_all()`.
4. **Notebooks are not executed** by any test.
5. **Unpinned versions.** `requirements.txt` sets only minimum versions; the suite was last run on pandas 3.1 and Streamlit 1.68.
6. **The Java combiner test is manual** and not part of `pytest`.
7. **Slow suite.** Four test files each rebuild the panels from the 860k-row table on import; a shared `conftest.py` fixture would build them once.
8. **Tests depend on the real data.** There is no small synthetic dataset for fast unit tests.
9. **Determinism is not tested.** Nothing checks that the same seed gives the same forecasts twice.
10. **No input-data schema checks** (columns, types, non-negative counts, month range).

## 9. Adding a test

- Put it in the file for its phase (section 3), with a name that says what must hold: `test_<thing>_<expected behaviour>`.
- For a leakage rule, use the **perturbation pattern** already used in the suite: change only future data, then assert the earlier output did not change (and that the changed data *is* used where it should be).
- A test must be able to fail. Check it by breaking the code on purpose once.
- Add the test to section 3, and to section 4 if it enforces a project rule.
- If a test is expected to fail for a known reason, mark it `@pytest.mark.xfail(reason=...)` and list it in section 5; never delete it.
