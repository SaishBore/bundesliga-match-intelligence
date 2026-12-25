"""Record documented explanations for points exceptions (table_validation.points_diff <> 0).

Only handles ONE well-defined cause: the API's official table is an all-zero placeholder
for a whole league-season (every team has official_points = 0). Anything else is left
untouched, so unexplained exceptions keep failing the WARN rule until you research them.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from src.db import get_engine

REASON = ("API getbltable returned an all-zero table (points, goals, matches = 0) for this "
          "league-season, so there is no usable official table. Computed points are rebuilt from "
          "fact_match, which has 306 finished matches for the season.")

SQL = """
INSERT INTO documented_exception (league_shortcut, season_start_year, team_id, reason)
SELECT v.league_shortcut, v.season_start_year, v.team_id, :reason
FROM table_validation v
WHERE v.points_diff <> 0
  AND (v.league_shortcut, v.season_start_year) IN (
        SELECT league_shortcut, season_start_year FROM table_validation
        GROUP BY league_shortcut, season_start_year HAVING MAX(official_points) = 0)
ON CONFLICT (league_shortcut, season_start_year, team_id) DO UPDATE SET reason = EXCLUDED.reason
"""

engine = get_engine()
with engine.begin() as conn:
    n = conn.execute(text(SQL), {"reason": REASON}).rowcount
    left = conn.execute(text("""
        SELECT COUNT(*) FROM table_validation v
        LEFT JOIN documented_exception d USING (league_shortcut, season_start_year, team_id)
        WHERE v.points_diff <> 0 AND d.team_id IS NULL""")).scalar()
print(f"Documented {n} exceptions. Still unexplained: {left}")
