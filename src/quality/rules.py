"""Data-quality rules. Each rule is a SQL query that returns the number of
violating rows. 0 = pass. ERROR rules in stage 'core' block the mart load."""
from dataclasses import dataclass

from sqlalchemy import text

from src.config import FIRST_SEASON, LAST_SEASON


@dataclass
class Rule:
    name: str
    table: str
    severity: str   # ERROR or WARN
    stage: str      # core (before marts) or mart (after marts)
    sql: str


FT_OK = "is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL"

RULES = [
    Rule("fully_finished_season_has_306_matches", "fact_match", "ERROR", "core", """
        SELECT COUNT(*) FROM (
          SELECT 1 FROM fact_match GROUP BY league_shortcut, season_start_year
          HAVING COUNT(*) = COUNT(*) FILTER (WHERE is_finished) AND COUNT(*) <> 306) x"""),
    Rule("expected_seasons_present_and_complete", "fact_match", "WARN", "core", f"""
        SELECT COUNT(*) FROM (
          SELECT l.league_shortcut, s.season FROM dim_league l
          CROSS JOIN generate_series({FIRST_SEASON}, {LAST_SEASON}) AS s(season)) e
        LEFT JOIN v_season_completeness c
          ON c.league_shortcut = e.league_shortcut AND c.season_start_year = e.season
        WHERE c.is_complete IS DISTINCT FROM TRUE"""),
    Rule("complete_season_every_team_plays_34", "fact_match", "ERROR", "core", """
        SELECT COUNT(*) FROM (
          SELECT c.league_shortcut, c.season_start_year, t.team_id
          FROM v_season_completeness c
          JOIN (SELECT league_shortcut, season_start_year, home_team_id AS team_id FROM fact_match
                UNION ALL
                SELECT league_shortcut, season_start_year, away_team_id FROM fact_match) t
            ON t.league_shortcut = c.league_shortcut AND t.season_start_year = c.season_start_year
          WHERE c.is_complete
          GROUP BY c.league_shortcut, c.season_start_year, t.team_id
          HAVING COUNT(*) <> 34) x"""),
    Rule("home_team_differs_from_away_team", "fact_match", "ERROR", "core",
         "SELECT COUNT(*) FROM fact_match WHERE home_team_id = away_team_id"),
    Rule("no_negative_scores", "fact_match", "ERROR", "core", """
        SELECT COUNT(*) FROM fact_match WHERE home_goals_ft < 0 OR away_goals_ft < 0
           OR home_goals_ht < 0 OR away_goals_ht < 0"""),
    Rule("kickoff_inside_season_window", "fact_match", "ERROR", "core", """
        SELECT COUNT(*) FROM fact_match
        WHERE kickoff_utc < make_timestamptz(season_start_year, 7, 1, 0, 0, 0, 'UTC')
           OR kickoff_utc > make_timestamptz(season_start_year + 1, 7, 31, 23, 59, 59, 'UTC')"""),
    Rule("matchday_between_1_and_34", "fact_match", "ERROR", "core",
         "SELECT COUNT(*) FROM fact_match WHERE matchday NOT BETWEEN 1 AND 34"),
    Rule("goal_rows_reference_existing_match", "fact_goal", "ERROR", "core", """
        SELECT COUNT(*) FROM fact_goal g LEFT JOIN fact_match m USING (match_id)
        WHERE m.match_id IS NULL"""),
    Rule("finished_match_has_full_time_score", "fact_match", "WARN", "core", """
        SELECT COUNT(*) FROM fact_match
        WHERE is_finished AND (home_goals_ft IS NULL OR away_goals_ft IS NULL)"""),
    Rule("halftime_score_not_above_full_time", "fact_match", "WARN", "core", """
        SELECT COUNT(*) FROM fact_match
        WHERE home_goals_ht > home_goals_ft OR away_goals_ht > away_goals_ft"""),
    Rule("goal_rows_equal_full_time_total", "fact_goal", "WARN", "core", f"""
        SELECT COUNT(*) FROM fact_match m
        LEFT JOIN (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY match_id) g USING (match_id)
        WHERE {FT_OK} AND COALESCE(g.n, 0) <> m.home_goals_ft + m.away_goals_ft"""),
    Rule("last_goal_score_equals_full_time_score", "fact_goal", "WARN", "core", f"""
        SELECT COUNT(*) FROM fact_match m
        JOIN LATERAL (SELECT score_home_after, score_away_after FROM fact_goal g
                      WHERE g.match_id = m.match_id
                      ORDER BY (score_home_after + score_away_after) DESC, goal_id DESC LIMIT 1) lg ON TRUE
        WHERE {FT_OK}
          AND (lg.score_home_after <> m.home_goals_ft OR lg.score_away_after <> m.away_goals_ft)"""),
    Rule("attendance_not_negative", "fact_match", "WARN", "core",
         "SELECT COUNT(*) FROM fact_match WHERE attendance < 0"),
    Rule("points_diff_zero_except_documented", "table_validation", "WARN", "core", """
        SELECT COUNT(*) FROM table_validation v
        LEFT JOIN documented_exception d USING (league_shortcut, season_start_year, team_id)
        WHERE v.points_diff <> 0 AND d.team_id IS NULL"""),
    # ---- mart rules (run after Elo and simulations) ----
    Rule("elo_between_1000_and_2200", "elo_rating", "ERROR", "mart", """
        SELECT COUNT(*) FROM elo_rating
        WHERE rating_before IS NULL OR rating_after IS NULL
           OR rating_before NOT BETWEEN 1000 AND 2200
           OR rating_after  NOT BETWEEN 1000 AND 2200"""),
    Rule("elo_has_two_rows_per_scored_match", "elo_rating", "ERROR", "mart", f"""
        SELECT ABS((SELECT COUNT(*) FROM elo_rating)
                 - 2 * (SELECT COUNT(*) FROM fact_match WHERE {FT_OK}))"""),
    Rule("sim_p_title_sums_to_one", "sim_results", "ERROR", "mart", """
        SELECT COUNT(*) FROM (
          SELECT 1 FROM sim_results GROUP BY league_shortcut, season_start_year, as_of_matchday
          HAVING ABS(SUM(p_title) - 1) > 0.001) x"""),
    Rule("sim_p_top4_sums_to_four", "sim_results", "ERROR", "mart", """
        SELECT COUNT(*) FROM (
          SELECT 1 FROM sim_results GROUP BY league_shortcut, season_start_year, as_of_matchday
          HAVING ABS(SUM(p_top4) - LEAST(4, COUNT(*))) > 0.001) x"""),
    Rule("sim_p_relegation_sums_to_three", "sim_results", "ERROR", "mart", """
        SELECT COUNT(*) FROM (
          SELECT 1 FROM sim_results GROUP BY league_shortcut, season_start_year, as_of_matchday
          HAVING ABS(SUM(p_relegation) - LEAST(3, COUNT(*))) > 0.001) x"""),
]


def run_rules(engine, stage, run_id):
    """Run all rules of a stage, store results, return the failed ERROR rule names."""
    failed_errors = []
    for rule in (r for r in RULES if r.stage == stage):
        try:
            with engine.connect() as conn:
                failed_rows = int(conn.execute(text(rule.sql)).scalar() or 0)
        except Exception as error:  # noqa: BLE001 - a broken rule counts as failed
            print(f"  rule {rule.name} crashed: {error}")
            failed_rows = 1
        passed = failed_rows == 0
        with engine.begin() as conn:
            conn.execute(text("""
                INSERT INTO dq_results (run_id, rule_name, table_name, severity, passed, failed_rows)
                VALUES (:r, :n, :t, :s, :p, :f)"""),
                {"r": run_id, "n": rule.name, "t": rule.table, "s": rule.severity,
                 "p": passed, "f": failed_rows})
        flag = "PASS" if passed else f"FAIL({rule.severity}, {failed_rows} rows)"
        print(f"  {rule.name:<48} {flag}")
        if not passed and rule.severity == "ERROR":
            failed_errors.append(rule.name)
    return failed_errors
