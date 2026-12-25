-- 04_explain_analyze.sql : index proof for query 14 (rolling form)
-- 1. Replace 7 with a real team_id from dim_team.
-- 2. Run the whole file in psql / DBeaver and paste both "Execution Time" values in your report.
-- NOTE: fact_match has only ~10k rows, so PostgreSQL may still choose a sequential scan
-- and the gain can be small. That is a legitimate finding; report it honestly. A materialized
-- view (see bottom) is the stronger fix when you need form for ALL teams.

DROP INDEX IF EXISTS ix_match_home_kickoff;
DROP INDEX IF EXISTS ix_match_away_kickoff;

-- BEFORE
EXPLAIN ANALYZE
SELECT team_id, match_id, kickoff_utc,
       SUM(points) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
                         ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last5
FROM fact_team_match
WHERE team_id = 7;

CREATE INDEX ix_match_home_kickoff ON fact_match (home_team_id, kickoff_utc);
CREATE INDEX ix_match_away_kickoff ON fact_match (away_team_id, kickoff_utc);
ANALYZE fact_match;

-- AFTER
EXPLAIN ANALYZE
SELECT team_id, match_id, kickoff_utc,
       SUM(points) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
                         ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last5
FROM fact_team_match
WHERE team_id = 7;

-- Optional: materialized view alternative
-- CREATE MATERIALIZED VIEW mv_team_form AS
-- SELECT team_id, match_id, kickoff_utc,
--        SUM(points) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
--                          ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last5
-- FROM fact_team_match;
