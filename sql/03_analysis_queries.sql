-- 03_analysis_queries.sql : the 18 SQL tasks. Run after the pipeline has loaded data.
-- Views used: fact_team_match, v_final_table, v_season_completeness (see 01_schema.sql).

-- ===== Q1. Final table of every season (from fact_match only) + champions =====
-- Full tables:
SELECT f.league_shortcut, f.season_start_year, f.position, t.team_name,
       f.played, f.points, f.goals_for, f.goals_against, f.goal_diff
FROM v_final_table f JOIN dim_team t USING (team_id)
ORDER BY f.league_shortcut, f.season_start_year, f.position;
-- Champions:
SELECT f.league_shortcut, f.season_start_year, t.team_name AS champion, f.points, f.goal_diff
FROM v_final_table f JOIN dim_team t USING (team_id)
WHERE f.position = 1
ORDER BY f.league_shortcut, f.season_start_year;

-- ===== Q2. Home win / draw / away win % per season; lowest home win rate =====
SELECT league_shortcut, season_start_year, COUNT(*) AS matches,
       ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1)  AS home_win_pct,
       ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1)  AS draw_pct,
       ROUND(100.0 * AVG((home_goals_ft < away_goals_ft)::int), 1)  AS away_win_pct
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year
ORDER BY league_shortcut, season_start_year;
-- Season with the lowest home win rate (per league):
SELECT DISTINCT ON (league_shortcut) league_shortcut, season_start_year,
       ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1) AS home_win_pct
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year
ORDER BY league_shortcut, home_win_pct ASC;

-- ===== Q3. Home win rate: 2020/21 (attendance 0 or NULL) vs the seasons before and after =====
-- As defined in the project manual: whole seasons, no extra date assumptions.
SELECT CASE
         WHEN season_start_year = 2019 THEN '2019/20 (before)'
         WHEN season_start_year = 2020 THEN '2020/21 attendance 0 or NULL'
         WHEN season_start_year = 2021 THEN '2021/22 (after)'
       END AS period,
       COUNT(*) AS matches,
       ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1) AS home_win_pct,
       ROUND(AVG(home_goals_ft - away_goals_ft)::numeric, 2)        AS avg_home_goal_margin
FROM fact_match
WHERE league_shortcut = 'bl1' AND is_finished AND home_goals_ft IS NOT NULL
  AND (season_start_year IN (2019, 2021)
       OR (season_start_year = 2020 AND COALESCE(attendance, 0) = 0))
GROUP BY 1
ORDER BY MIN(season_start_year);
-- Optional: matches of 2020/21 that did have spectators, for context
-- (same query with: season_start_year = 2020 AND COALESCE(attendance, 0) > 0)

-- ===== Q4a. Goals per match per season =====
SELECT league_shortcut, season_start_year,
       ROUND(AVG(home_goals_ft + away_goals_ft), 2) AS goals_per_match
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year ORDER BY 1, 2;
-- ===== Q4b. Goals by 15-minute bucket =====
SELECT CASE WHEN minute IS NULL THEN 'unknown'
            WHEN minute <= 15 THEN '01-15'  WHEN minute <= 30 THEN '16-30'
            WHEN minute <= 45 THEN '31-45'  WHEN minute <= 60 THEN '46-60'
            WHEN minute <= 75 THEN '61-75'  WHEN minute <= 90 THEN '76-90'
            ELSE '90+' END AS minute_bucket,
       COUNT(*) AS goals
FROM fact_goal
GROUP BY 1 ORDER BY 1;

-- ===== Q5. Halftime leader: probability of winning, and the matches that turned =====
WITH ht AS (
  SELECT *,
    CASE WHEN home_goals_ht > away_goals_ht THEN 'H' WHEN home_goals_ht < away_goals_ht THEN 'A' ELSE 'D' END AS ht_res,
    CASE WHEN home_goals_ft > away_goals_ft THEN 'H' WHEN home_goals_ft < away_goals_ft THEN 'A' ELSE 'D' END AS ft_res
  FROM fact_match
  WHERE is_finished AND home_goals_ht IS NOT NULL AND away_goals_ht IS NOT NULL
    AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL)
SELECT COUNT(*) FILTER (WHERE ht_res <> 'D')                                  AS halftime_leader_matches,
       COUNT(*) FILTER (WHERE ht_res <> 'D' AND ht_res = ft_res)              AS leader_won,
       ROUND(100.0 * COUNT(*) FILTER (WHERE ht_res <> 'D' AND ht_res = ft_res)
             / NULLIF(COUNT(*) FILTER (WHERE ht_res <> 'D'), 0), 1)           AS p_win_when_leading_pct,
       COUNT(*) FILTER (WHERE ht_res <> 'D' AND ft_res <> 'D' AND ht_res <> ft_res) AS team_behind_at_ht_won
FROM ht;
-- The matches where the team behind at halftime won:
SELECT m.season_start_year, m.matchday, th.team_name AS home, ta.team_name AS away,
       m.home_goals_ht || '-' || m.away_goals_ht AS halftime,
       m.home_goals_ft || '-' || m.away_goals_ft AS fulltime
FROM fact_match m
JOIN dim_team th ON th.team_id = m.home_team_id
JOIN dim_team ta ON ta.team_id = m.away_team_id
WHERE m.is_finished AND m.home_goals_ht IS NOT NULL AND m.home_goals_ft IS NOT NULL
  AND ((m.home_goals_ht < m.away_goals_ht AND m.home_goals_ft > m.away_goals_ft)
    OR (m.home_goals_ht > m.away_goals_ht AND m.home_goals_ft < m.away_goals_ft))
ORDER BY m.kickoff_utc;

-- ===== Q6. Biggest comebacks: winner trailed by 2+ goals at some point =====
WITH winners AS (
  SELECT match_id, season_start_year, matchday, home_team_id, away_team_id,
         home_goals_ft, away_goals_ft,
         CASE WHEN home_goals_ft > away_goals_ft THEN 'H' ELSE 'A' END AS winner
  FROM fact_match
  WHERE is_finished AND home_goals_ft IS NOT NULL AND home_goals_ft <> away_goals_ft),
deficit AS (
  SELECT w.match_id, MAX(CASE WHEN w.winner = 'H' THEN g.score_away_after - g.score_home_after
                              ELSE g.score_home_after - g.score_away_after END) AS max_deficit
  FROM winners w JOIN fact_goal g USING (match_id)
  GROUP BY w.match_id)
SELECT w.season_start_year, w.matchday, th.team_name AS home, ta.team_name AS away,
       w.home_goals_ft || '-' || w.away_goals_ft AS final_score, d.max_deficit
FROM deficit d
JOIN winners w USING (match_id)
JOIN dim_team th ON th.team_id = w.home_team_id
JOIN dim_team ta ON ta.team_id = w.away_team_id
WHERE d.max_deficit >= 2
ORDER BY d.max_deficit DESC, w.season_start_year;

-- ===== Q7. Late drama: goals after minute 85 that changed the match result =====
WITH g AS (
  SELECT fg.*,
         LAG(score_home_after, 1, 0::smallint) OVER w AS prev_home,
         LAG(score_away_after, 1, 0::smallint) OVER w AS prev_away
  FROM fact_goal fg
  WINDOW w AS (PARTITION BY match_id ORDER BY (score_home_after + score_away_after)))
SELECT m.season_start_year, m.matchday, th.team_name AS home, ta.team_name AS away,
       g.minute, g.prev_home || '-' || g.prev_away AS before_goal,
       g.score_home_after || '-' || g.score_away_after AS after_goal
FROM g
JOIN fact_match m USING (match_id)
JOIN dim_team th ON th.team_id = m.home_team_id
JOIN dim_team ta ON ta.team_id = m.away_team_id
WHERE g.minute > 85
  AND SIGN(g.prev_home - g.prev_away) <> SIGN(g.score_home_after - g.score_away_after)
ORDER BY m.kickoff_utc;

-- ===== Q8. Top 10 scorers per season (own goals excluded) + penalty share =====
WITH s AS (
  SELECT m.league_shortcut, m.season_start_year, g.scorer_id,
         MAX(g.scorer_name) AS scorer_name,
         COUNT(*) AS goals, COUNT(*) FILTER (WHERE g.is_penalty) AS penalties
  FROM fact_goal g JOIN fact_match m USING (match_id)
  WHERE NOT g.is_own_goal AND g.scorer_id IS NOT NULL
  GROUP BY m.league_shortcut, m.season_start_year, g.scorer_id),
r AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY league_shortcut, season_start_year
                               ORDER BY goals DESC, scorer_name) AS rn
  FROM s)
SELECT league_shortcut, season_start_year, rn AS rank, scorer_name, goals, penalties,
       ROUND(100.0 * penalties / goals, 1) AS penalty_share_pct
FROM r WHERE rn <= 10
ORDER BY league_shortcut, season_start_year, rn;

-- ===== Q9. Average attendance per stadium; attendance vs home points =====
SELECT v.stadium, v.city, COUNT(*) AS matches, ROUND(AVG(m.attendance)) AS avg_attendance
FROM fact_match m JOIN dim_venue v USING (venue_id)
WHERE m.attendance > 0
GROUP BY v.stadium, v.city
ORDER BY avg_attendance DESC;
-- Correlation, raw and relative to each stadium's own average (removes stadium size effect):
WITH hp AS (
  SELECT m.match_id, m.venue_id, m.attendance,
         CASE WHEN home_goals_ft > away_goals_ft THEN 3 WHEN home_goals_ft = away_goals_ft THEN 1 ELSE 0 END AS home_points
  FROM fact_match m
  WHERE m.is_finished AND m.home_goals_ft IS NOT NULL AND m.attendance > 0 AND m.venue_id IS NOT NULL),
rel AS (SELECT *, attendance / AVG(attendance) OVER (PARTITION BY venue_id) AS rel_attendance FROM hp)
SELECT COUNT(*) AS matches,
       ROUND(CORR(attendance, home_points)::numeric, 3)     AS corr_raw,
       ROUND(CORR(rel_attendance, home_points)::numeric, 3) AS corr_relative_to_stadium
FROM rel;

-- ===== Q10. Matchday with the most goals in history =====
SELECT league_shortcut, season_start_year, matchday,
       SUM(home_goals_ft + away_goals_ft) AS total_goals, COUNT(*) AS matches
FROM fact_match
WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
GROUP BY league_shortcut, season_start_year, matchday
ORDER BY total_goals DESC
LIMIT 1;

-- ===== Q11. Every team-season where computed points differ from the official table =====
-- Explain each row (deduction, missing match, wrong data) and insert it into documented_exception.
SELECT v.league_shortcut, v.season_start_year, t.team_name,
       v.official_points, v.computed_points, v.points_diff,
       d.reason AS documented_reason
FROM table_validation v
JOIN dim_team t USING (team_id)
LEFT JOIN documented_exception d USING (league_shortcut, season_start_year, team_id)
WHERE v.points_diff <> 0
ORDER BY v.league_shortcut, v.season_start_year;

-- ===== Q12. Goal rows per match vs full-time total =====
WITH gc AS (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY match_id)
SELECT COUNT(*) AS finished_matches,
       COUNT(*) FILTER (WHERE COALESCE(gc.n, 0) <> m.home_goals_ft + m.away_goals_ft) AS mismatching,
       ROUND(100.0 * COUNT(*) FILTER (WHERE COALESCE(gc.n, 0) <> m.home_goals_ft + m.away_goals_ft)
             / COUNT(*), 2) AS pct_mismatching
FROM fact_match m LEFT JOIN gc USING (match_id)
WHERE m.is_finished AND m.home_goals_ft IS NOT NULL AND m.away_goals_ft IS NOT NULL;
-- Where do mismatches concentrate? (use this to find the main cause)
WITH gc AS (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY match_id)
SELECT m.league_shortcut, m.season_start_year,
       COUNT(*) FILTER (WHERE COALESCE(gc.n, 0) <> m.home_goals_ft + m.away_goals_ft) AS mismatching,
       COUNT(*) FILTER (WHERE COALESCE(gc.n, 0) = 0 AND m.home_goals_ft + m.away_goals_ft > 0) AS no_goal_rows_at_all,
       COUNT(*) AS matches
FROM fact_match m LEFT JOIN gc USING (match_id)
WHERE m.is_finished AND m.home_goals_ft IS NOT NULL AND m.away_goals_ft IS NOT NULL
GROUP BY 1, 2 ORDER BY 1, 2;

-- ===== Q13. Longest unbeaten streak per team across seasons (gaps and islands) =====
-- Spans both leagues; add WHERE league_shortcut = 'bl1' in the first CTE for bl1 only.
WITH m AS (
  SELECT team_id, match_id, kickoff_utc, CASE WHEN points = 0 THEN 1 ELSE 0 END AS lost
  FROM fact_team_match),
isl AS (
  SELECT *, SUM(lost) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id) AS island
  FROM m),
streaks AS (
  SELECT team_id, island, COUNT(*) FILTER (WHERE lost = 0) AS unbeaten_matches,
         MIN(kickoff_utc) FILTER (WHERE lost = 0) AS streak_start,
         MAX(kickoff_utc) FILTER (WHERE lost = 0) AS streak_end
  FROM isl GROUP BY team_id, island),
best AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY team_id ORDER BY unbeaten_matches DESC, streak_start) AS rn
         FROM streaks)
SELECT t.team_name, b.unbeaten_matches, b.streak_start::date, b.streak_end::date
FROM best b JOIN dim_team t USING (team_id)
WHERE b.rn = 1
ORDER BY b.unbeaten_matches DESC, t.team_name;

-- ===== Q14. Rolling form: points in the last 5 matches per team =====
SELECT team_id, match_id, kickoff_utc, points,
       SUM(points) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
                         ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last5,
       COUNT(*)    OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
                         ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS matches_in_window
FROM fact_team_match
ORDER BY team_id, kickoff_utc;

-- ===== Q15. Promoted teams: first bl1 season points vs Elo before promotion =====
WITH bl1_teams AS (
  SELECT season_start_year, team_id, MIN(kickoff_utc) AS first_kickoff, SUM(points) AS bl1_points
  FROM fact_team_match WHERE league_shortcut = 'bl1' GROUP BY season_start_year, team_id),
bl2_prev AS (
  SELECT DISTINCT season_start_year + 1 AS next_season, team_id
  FROM fact_team_match WHERE league_shortcut = 'bl2'),
promoted AS (
  SELECT b.* FROM bl1_teams b
  JOIN bl2_prev p ON p.next_season = b.season_start_year AND p.team_id = b.team_id),
pre AS (
  SELECT DISTINCT ON (p.season_start_year, p.team_id)
         p.season_start_year, p.team_id, p.bl1_points, e.rating_after AS elo_before_promotion
  FROM promoted p
  JOIN elo_rating e ON e.team_id = p.team_id AND e.kickoff_utc < p.first_kickoff
  ORDER BY p.season_start_year, p.team_id, e.kickoff_utc DESC)
SELECT pre.season_start_year, t.team_name, pre.elo_before_promotion, pre.bl1_points
FROM pre JOIN dim_team t USING (team_id)
ORDER BY pre.season_start_year, pre.bl1_points DESC;
-- Does pre-promotion Elo predict first-season points?
-- (re-use the query above as a CTE called pre2, then:)
-- SELECT CORR(elo_before_promotion, bl1_points) FROM pre2;

-- ===== Q16. Top 10 highest Elo ratings ever reached, with date =====
SELECT t.team_name, e.rating_after AS elo, e.kickoff_utc::date AS reached_on
FROM elo_rating e JOIN dim_team t USING (team_id)
ORDER BY e.rating_after DESC
LIMIT 10;

-- ===== Q17. Test seasons: share of matches won by the Elo favourite =====
-- Favourite = higher rating after adding the fitted home bonus. Draws count as "favourite did not win".
WITH hb AS (SELECT value AS home_bonus FROM model_params WHERE param_name = 'home_bonus'),
ts AS (SELECT value AS train_end FROM model_params WHERE param_name = 'train_end'),
x AS (
  SELECT m.match_id, m.home_goals_ft, m.away_goals_ft,
         (eh.rating_before + hb.home_bonus) - ea.rating_before AS diff
  FROM fact_match m
  JOIN elo_rating eh ON eh.match_id = m.match_id AND eh.team_id = m.home_team_id
  JOIN elo_rating ea ON ea.match_id = m.match_id AND ea.team_id = m.away_team_id
  CROSS JOIN hb CROSS JOIN ts
  WHERE m.league_shortcut = 'bl1' AND m.season_start_year > ts.train_end
    AND m.is_finished AND m.home_goals_ft IS NOT NULL)
SELECT COUNT(*) AS test_matches,
       ROUND(100.0 * AVG(((diff > 0 AND home_goals_ft > away_goals_ft)
                       OR (diff < 0 AND away_goals_ft > home_goals_ft))::int), 1) AS favourite_won_pct,
       ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1) AS draw_pct
FROM x;

-- ===== Q18. EXPLAIN ANALYZE before/after an index: see 04_explain_analyze.sql =====
