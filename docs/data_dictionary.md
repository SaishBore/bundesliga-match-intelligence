# Data dictionary

Source: OpenLigaDB `getmatchdata/{league}/{season}` and `getbltable/{league}/{season}`.

| Table | Grain | Key columns / notes |
|---|---|---|
| dim_league | one row per league | `league_shortcut` (bl1/bl2), `tier` |
| dim_team | one row per club | keyed on API `teamId`; name = latest seen |
| dim_venue | one row per stadium | API `locationID`; may be missing for a match |
| fact_match | one row per match | `*_ht` = halftime (resultTypeID 1), `*_ft` = final (resultTypeID 2); NULL when volunteers did not enter it |
| fact_goal | one row per goal | `score_*_after` = running score; goals of a match are replaced as a set on each load |
| table_validation | league x season x team | `points_diff = computed - official` |
| documented_exception | league x season x team | your written explanation for each non-zero `points_diff` |
| elo_rating | team x match | `rating_before` is read before the match result is applied |
| model_params | one row per parameter | k, home_bonus, theta (draw width), a_home, a_away, b_goal, train_end |
| model_metrics | model x scope x metric | Brier, log loss, accuracy; scope = train / test / season_YYYY |
| model_calibration | model x outcome x bucket | predicted vs actual frequency on test seasons |
| sim_results | league x season x matchday x team | Monte Carlo output (10,000 sims) |
| etl_run_log / dq_results | per step / per rule per run | pipeline audit trail |

Views: `fact_team_match` (two rows per finished match), `v_final_table`, `v_season_completeness`.
