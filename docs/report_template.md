# Bundesliga Match Intelligence: Report

1. **Workflow** (diagram: API -> raw -> PostgreSQL -> model -> app)
2. **Schema design** (ER diagram from docs/er_diagram.md, data dictionary)
3. **Data extraction results**: 64 files, season completeness table (from `v_season_completeness`), incomplete seasons and why
4. **Validation**: list of every points exception with its explanation; goal-row mismatch % and main cause (Q12)
5. **Key insights**: champions, home advantage trend, 2020/21 effect (Q3), halftime leaders, late drama, comebacks
6. **Model**: fitted K / home bonus / theta; Brier vs baseline on 2019+; calibration chart; Elo favourite accuracy (Q17)
7. **Where the model works and where it does not** (be specific: draws, promoted teams, early season, calibration gaps)
8. **Simulation**: title / relegation probabilities for a chosen season at 3 matchdays
9. **EXPLAIN ANALYZE evidence**: before and after timings
10. **Challenges** (API outages, missing values, volunteer data) and **screenshots** of etl_run_log and dq_results
