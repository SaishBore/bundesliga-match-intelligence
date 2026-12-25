"""Print the three things to investigate after the first pipeline run."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from sqlalchemy import text

from src.db import get_engine

pd.set_option("display.width", 200)
pd.set_option("display.max_rows", 200)
engine = get_engine()


def show(title, sql):
    print(f"\n=== {title} ===")
    with engine.connect() as conn:
        print(pd.read_sql(text(sql), conn).to_string(index=False))


show("1. Points exceptions (official vs rebuilt table)", """
    SELECT v.league_shortcut AS league, v.season_start_year AS season, t.team_name,
           v.official_points, v.computed_points, v.points_diff
    FROM table_validation v JOIN dim_team t USING (team_id)
    WHERE v.points_diff <> 0 ORDER BY 1, 2, 3""")

show("2. Goal rows vs full-time score, per league and season (mismatching matches)", """
    WITH gc AS (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY match_id)
    SELECT m.league_shortcut AS league, m.season_start_year AS season,
           COUNT(*) FILTER (WHERE COALESCE(gc.n,0) <> m.home_goals_ft + m.away_goals_ft) AS mismatching,
           COUNT(*) FILTER (WHERE COALESCE(gc.n,0) = 0 AND m.home_goals_ft + m.away_goals_ft > 0) AS no_goal_rows,
           COUNT(*) FILTER (WHERE COALESCE(gc.n,0) > 0 AND COALESCE(gc.n,0) < m.home_goals_ft + m.away_goals_ft) AS fewer_rows,
           COUNT(*) FILTER (WHERE COALESCE(gc.n,0) > m.home_goals_ft + m.away_goals_ft) AS more_rows,
           COUNT(*) AS matches
    FROM fact_match m LEFT JOIN gc USING (match_id)
    WHERE m.is_finished AND m.home_goals_ft IS NOT NULL
    GROUP BY 1, 2 ORDER BY 1, 2""")

show("3. Missing attendance (NULL or 0) per season, bl1", """
    SELECT season_start_year AS season, COUNT(*) AS matches,
           COUNT(*) FILTER (WHERE attendance IS NULL) AS null_attendance,
           COUNT(*) FILTER (WHERE attendance = 0) AS zero_attendance,
           ROUND(100.0 * COUNT(*) FILTER (WHERE COALESCE(attendance,0) = 0) / COUNT(*), 1) AS pct_missing_or_zero
    FROM fact_match WHERE league_shortcut = 'bl1'
    GROUP BY 1 ORDER BY 1""")
