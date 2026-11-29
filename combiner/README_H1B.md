# H-1B (DOL LCA) combiner - how to run

## 1. Get the data (one-time, in your browser)
1. Open https://www.dol.gov/agencies/eta/foreign-labor/performance
2. Go to the **LCA Programs (H-1B, H-1B1, E-3)** section.
3. For each fiscal year you want (FY2020 - latest), download **all four quarterly disclosure files, Q1-Q4** (.xlsx).
   Each quarterly file holds ONLY that quarter's decisions (the Q4 file = Jul-Sep). Q4 alone gives 3 of 12 months, so annual totals would be wrong. Duplicates across files are removed automatically; the report's COVERAGE CHECK lists months found per fiscal year.
   Put the files in `archive/h1b_data/` and run: `java -Xmx6g H1BCombiner.java <archive>/h1b_data <archive>/h1b_output`.
   `Year` is the US fiscal year (Oct-Sep, FY2024 = Oct 2023-Sep 2024). Add `--year=calendar` for calendar years. Some DOL files overlap (e.g. the FY2023 Q2 file also holds Q1 cases); overlaps are removed by CASE_NUMBER.
4. Put the files in their own new folder, e.g. `archive/h1b_data/` (do not mix them with the Kaggle files).
   Legacy `.xls` files are not read - open them in Excel and save as `.xlsx` or `.csv`.

## 2. Run (Java 11+; check with `java -version`)
```
cd ~/Downloads/archive/_combiner
java -Xmx4g H1BCombiner.java ../h1b_data ../h1b_output
```
Optional flags: `--include-non-tech`, `--date=received`, `--revenue=file.csv`, `--all-visa-classes`, `--trace`, `--max-rows=1000` (quick test).

## 3. What you get in `h1b_output/`
| File | Purpose |
|---|---|
| `combine_report.txt` | Full audit trail for the advisor: files, column mapping, row counts, drops with reasons, rules, tables by year/stack/level, limitations |
| `workforce_demand.csv` | Target format, annual: Client, Yearly Revenue, Year, Level, Stack, Resource Count (+ filings, new vs continued, wage, flags) |
| `workforce_demand_monthly.csv` | Same, monthly - for time-series models |
| `client_year_summary.csv` | One row per client-year with `Level|Stack|Count` breakdown |
| `workforce_demand_it_consulting.csv` | Only IT/consulting (NAICS 5415/5416) or H-1B-dependent employers |
| `title_stack_audit.csv` | Every job title + SOC code with the stack it received - review/correct with the advisor |
| `classification_sample.csv` | Random sample of records with every decision |
| `revenue_lookup_template.csv` | Top 150 IT/consulting employers x years, revenue blank |

## 4. Adding revenue
Fill `revenue_lookup_template.csv` (columns: Client, Year, Yearly Revenue (USD); values like `29.1B`, `2000M` or plain numbers work), then re-run with
`--revenue=/path/to/that.csv`. Names are matched after normalisation (case, punctuation, INC/LLC/LTD...). Unmatched rows are listed in the report.

## 5. If the first run fails
The program prints the column names it matched for each file and, for files it cannot use, the first 60 header names. Send me that
section of the report and the aliases in the `FIELDS` table at the top of `H1BCombiner.java` can be adjusted in a minute.


## Large files
Files over 30 MB are delivered compressed or split: `workforce_demand.csv.gz` (full), `workforce_demand_FY2020-2022.csv` and `workforce_demand_FY2023-2026.csv` (same data split by year, open directly), `workforce_demand_monthly.csv.gz`. A damaged/truncated input file is skipped with a warning (see FILES THAT COULD NOT BE READ in combine_report.txt).
