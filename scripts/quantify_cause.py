"""Q12 root cause: how many goal-row mismatches are explained by placeholder rows?

Placeholder row = a goal row with NO minute and NO scorer (the pattern seen in the examples),
or a row whose running score is 0-0 (a goal cannot leave the score at 0-0).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from sqlalchemy import text

from src.db import get_engine

pd.set_option("display.width", 200)
SQL = """
WITH gc AS (
  SELECT match_id,
         COUNT(*) AS n_all,
         COUNT(*) FILTER (WHERE NOT (minute IS NULL AND scorer_id IS NULL)) AS n_without_blank_rows,
         COUNT(*) FILTER (WHERE NOT (score_home_after = 0 AND score_away_after = 0)) AS n_without_zero_rows,
         COUNT(*) FILTER (WHERE NOT (minute IS NULL AND scorer_id IS NULL)
                            AND NOT (score_home_after = 0 AND score_away_after = 0)) AS n_without_both
  FROM fact_goal GROUP BY match_id),
m AS (
  SELECT m.match_id, m.season_start_year, m.home_goals_ft + m.away_goals_ft AS total,
         COALESCE(gc.n_all, 0) AS n_all, COALESCE(gc.n_without_blank_rows, 0) AS n_blank,
         COALESCE(gc.n_without_zero_rows, 0) AS n_zero, COALESCE(gc.n_without_both, 0) AS n_both
  FROM fact_match m LEFT JOIN gc USING (match_id)
  WHERE m.is_finished AND m.home_goals_ft IS NOT NULL AND m.away_goals_ft IS NOT NULL)
SELECT CASE WHEN season_start_year <= 2011 THEN '2010-2011' ELSE '2012 onward' END AS period,
       COUNT(*) AS all_matches,
       COUNT(*) FILTER (WHERE n_all <> total) AS mismatching,
       COUNT(*) FILTER (WHERE n_all <> total AND n_blank = total) AS fixed_by_dropping_blank_rows,
       COUNT(*) FILTER (WHERE n_all <> total AND n_zero = total) AS fixed_by_dropping_0_0_rows,
       COUNT(*) FILTER (WHERE n_all <> total AND n_both = total) AS fixed_by_dropping_either,
       COUNT(*) FILTER (WHERE n_all <> total AND n_all = 0) AS no_goal_rows_at_all,
       COUNT(*) FILTER (WHERE n_all <> total AND n_all > 0 AND n_all < total) AS fewer_rows_than_goals,
       COUNT(*) FILTER (WHERE n_all <> total AND n_all > total) AS more_rows_than_goals,
       COUNT(*) FILTER (WHERE n_all <> total AND n_blank <> total AND n_zero <> total
                          AND n_both <> total AND n_all > total) AS extra_rows_not_explained
FROM m GROUP BY 1 ORDER BY 1 DESC"""

with get_engine().connect() as conn:
    print(pd.read_sql(text(SQL), conn).T.to_string(header=False))