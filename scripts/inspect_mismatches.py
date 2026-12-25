"""Look at examples of matches where goal rows do not match the final score (Q12 root cause)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd
from sqlalchemy import text

from src.db import get_engine

pd.set_option("display.width", 200)
engine = get_engine()


def run(sql, **params):
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


print("=== A. Mismatches from 2012 on, by type ===")
print(run("""
    WITH gc AS (SELECT match_id, COUNT(*) AS n,
                       COUNT(*) - COUNT(DISTINCT (minute, scorer_id)) AS duplicate_rows,
                       COUNT(*) FILTER (WHERE is_own_goal) AS own_goals
                FROM fact_goal GROUP BY match_id)
    SELECT CASE WHEN COALESCE(gc.n,0) = 0 THEN 'no goal rows'
                WHEN gc.n < m.home_goals_ft + m.away_goals_ft THEN 'fewer rows than goals'
                ELSE 'more rows than goals' END AS type,
           COUNT(*) AS matches,
           COUNT(*) FILTER (WHERE gc.duplicate_rows > 0) AS with_duplicate_goal_rows,
           COUNT(*) FILTER (WHERE gc.own_goals > 0) AS with_own_goals
    FROM fact_match m LEFT JOIN gc USING (match_id)
    WHERE m.is_finished AND m.home_goals_ft IS NOT NULL AND m.season_start_year >= 2012
      AND COALESCE(gc.n,0) <> m.home_goals_ft + m.away_goals_ft
    GROUP BY 1 ORDER BY 2 DESC""").to_string(index=False))

print("\n=== B. Six example matches with MORE goal rows than goals (2012 on) ===")
ids = run("""
    SELECT m.match_id FROM fact_match m JOIN (SELECT match_id, COUNT(*) n FROM fact_goal GROUP BY 1) g USING (match_id)
    WHERE m.season_start_year >= 2012 AND g.n > m.home_goals_ft + m.away_goals_ft
    ORDER BY m.kickoff_utc DESC LIMIT 6""").match_id.tolist()
for mid in ids:
    head = run("""SELECT m.season_start_year AS season, m.matchday, th.team_name AS home, ta.team_name AS away,
                  m.home_goals_ft || '-' || m.away_goals_ft AS final_score
                  FROM fact_match m JOIN dim_team th ON th.team_id = m.home_team_id
                  JOIN dim_team ta ON ta.team_id = m.away_team_id WHERE m.match_id = :m""", m=mid)
    print("\n" + head.to_string(index=False))
    print(run("""SELECT minute, scorer_name, score_home_after AS home_after, score_away_after AS away_after,
                 is_penalty, is_own_goal, is_overtime FROM fact_goal WHERE match_id = :m
                 ORDER BY score_home_after + score_away_after, goal_id""", m=mid).to_string(index=False))

print("\n=== C. Six example matches where the last goal score differs from the final score ===")
ids = run("""
    SELECT m.match_id FROM fact_match m JOIN LATERAL (
       SELECT score_home_after h, score_away_after a FROM fact_goal g WHERE g.match_id = m.match_id
       ORDER BY (score_home_after + score_away_after) DESC, goal_id DESC LIMIT 1) lg ON TRUE
    WHERE m.is_finished AND (lg.h <> m.home_goals_ft OR lg.a <> m.away_goals_ft)
    ORDER BY m.kickoff_utc DESC LIMIT 6""").match_id.tolist()
for mid in ids:
    head = run("""SELECT m.season_start_year AS season, m.matchday, th.team_name AS home, ta.team_name AS away,
                  m.home_goals_ft || '-' || m.away_goals_ft AS final_score
                  FROM fact_match m JOIN dim_team th ON th.team_id = m.home_team_id
                  JOIN dim_team ta ON ta.team_id = m.away_team_id WHERE m.match_id = :m""", m=mid)
    print("\n" + head.to_string(index=False))
    print(run("""SELECT minute, scorer_name, score_home_after AS home_after, score_away_after AS away_after,
                 is_own_goal FROM fact_goal WHERE match_id = :m
                 ORDER BY score_home_after + score_away_after, goal_id""", m=mid).to_string(index=False))