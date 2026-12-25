-- 02_indexes.sql : idempotent
CREATE INDEX IF NOT EXISTS ix_match_league_season_md ON fact_match (league_shortcut, season_start_year, matchday);
CREATE INDEX IF NOT EXISTS ix_match_home_kickoff     ON fact_match (home_team_id, kickoff_utc);
CREATE INDEX IF NOT EXISTS ix_match_away_kickoff     ON fact_match (away_team_id, kickoff_utc);
CREATE INDEX IF NOT EXISTS ix_match_venue            ON fact_match (venue_id);
CREATE INDEX IF NOT EXISTS ix_goal_match             ON fact_goal (match_id);
CREATE INDEX IF NOT EXISTS ix_elo_team_kickoff       ON elo_rating (team_id, kickoff_utc);
CREATE INDEX IF NOT EXISTS ix_elo_match              ON elo_rating (match_id);
CREATE INDEX IF NOT EXISTS ix_dq_run                 ON dq_results (run_id);
