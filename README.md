# Bundesliga Match Intelligence

Elo ratings, season simulations and the truth about home advantage, built on the free
[OpenLigaDB](https://api.openligadb.de/) API (1. and 2. Bundesliga, seasons 2010/11 to 2025/26).

Pipeline: OpenLigaDB -> raw JSON files -> PostgreSQL -> Elo model and Monte Carlo simulation -> Streamlit dashboard.

## Results at a glance (real data)

| | |
|---|---|
| Matches loaded | 9,792 (32 league-seasons x 306 matches, all finished) |
| Official table check | 558 of 576 team-seasons match exactly; the other 18 are one all-zero table from the API (bl2 2010/11), documented in `documented_exception` |
| Elo model, test seasons 2019-2025 (2,142 matches) | Brier score 0.594 vs 0.650 for the naive baseline (8.7% better); better in all 7 test seasons |
| Fitted parameters (seasons <= 2018 only) | K = 15, home bonus = 70 rating points, draw width = 0.6 |
| Data-quality rules | 19 rules; all ERROR rules pass; 2 documented WARN findings (goal data) |
| Tests | 21 pytest tests |
| Index proof (EXPLAIN ANALYZE) | 3.25 ms -> 1.42 ms for the rolling-form query |

See `docs/` for the full report, ER diagram and data dictionary.

## Quick start (Windows PowerShell; on Mac/Linux use `source .venv/bin/activate` and `cp`)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env          # then put your own PostgreSQL URL in .env
python -m src.pipeline --mode full   # downloads 64 files on the first run (about 2 minutes), then loads and models
streamlit run app/streamlit_app.py
python -m pytest -q
```

Database: start PostgreSQL with `docker compose up -d`, or use a local PostgreSQL install and set
`DATABASE_URL` in `.env`. Create an empty database called `capstone` first if you use a local install.

Pipeline options:

| Command | Effect |
|---|---|
| `python -m src.pipeline --mode full` | Fetch missing raw files, reload everything, refit the model |
| `python -m src.pipeline --mode incremental` | Re-fetch only incomplete seasons, load only new or changed matches |
| `... --no-api` | Never call the API; rebuild purely from `data/raw/` |
| `... --refresh-raw` | Re-download all 64 files |

## What the pipeline does (in order)

schema -> extract -> load -> table validation -> core data-quality rules (a failed ERROR rule stops here and the
marts are not refreshed) -> Elo fit and backtest -> simulations -> mart rules. Every step is logged to `etl_run_log`
(3 retries with backoff, plain Python runner); every rule result is stored in `dq_results`. Loads are idempotent
(`INSERT ... ON CONFLICT`); running the pipeline twice creates no duplicates.

## Model design

- **Elo:** one rating pool across both leagues. First season everyone starts at 1500; a team seen later for the first
  time starts at its league's current average. Goal-difference multiplier 1 / 1.5 / (11+gd)/8.
- **Parameters** K, home bonus and draw width are grid-searched on seasons <= 2018 only (Brier score); 2010/11 is
  burn-in. Test seasons (2019+) are never used for fitting.
- **Probabilities:** ordered logit on (rating difference + home bonus). Baseline = training home/draw/away rates.
- **Simulation:** 10,000 vectorised NumPy runs with Poisson goals (means from a Poisson regression on the Elo
  difference). Ratings are fixed within a simulation. "Relegation" = bottom 3.
- **No leakage:** `tests/test_elo.py` proves that `rating_before` does not change when current or future results change.

## Data findings worth knowing

- bl2 2010/11: the API's official table is all zeros (documented, not a real deduction).
- Goal rows do not match the final score for 282 matches (2.9%) after cleaning: mostly goals never entered in 2010/11.
  Goal rows with a running score of 0-0 (95 rows) are placeholders and are not loaded; raw files are unchanged.
- 35 matches have a last goal score that contradicts the final score (WARN rule).
- Attendance is NULL or 0 for most seasons, so "attendance 0 or NULL" cannot isolate empty stadiums (see Q3).
- The same stadium appears under several spellings and venue ids.

## Repository layout

```
src/extract     API calls with retries and raw-file cache
src/transform   JSON flattening and cleaning
src/load        upserts, table validation
src/quality     19 data-quality rules
src/model       Elo, fit and backtest, simulation
src/pipeline.py one-command run
sql/            01_schema.sql, 02_indexes.sql, 03_analysis_queries.sql (all 18 tasks), 04_explain_analyze.sql
app/            Streamlit dashboard (7 pages, reads SQL only)
scripts/        helper scripts: API exploration, query runner, exception documentation, EXPLAIN proof, diagnostics
tests/          pytest suite
docs/           report, ER diagram, data dictionary
data/raw/       raw API responses (git-ignored, recreated by the pipeline)
```

## Helper scripts

| Script | Purpose |
|---|---|
| `scripts/explore_api.py` | Print sample API responses by hand |
| `scripts/run_queries.py` | Run all 18 SQL tasks and save results to `docs/query_results.txt` |
| `scripts/document_exceptions.py` | Record the explanation for the all-zero official table |
| `scripts/explain_proof.py` | EXPLAIN ANALYZE before and after the index |
| `scripts/show_results.py`, `inspect_mismatches.py`, `quantify_cause.py` | Diagnostics for points and goal-data issues |

## Limitations

The model is evaluated on matches only; season-level simulation probabilities are not backtested. The Elo favourite
wins about half of all matches and the model almost never predicts draws. See the report for details.