"""Load: parse raw files and upsert into PostgreSQL (idempotent)."""
import json

from sqlalchemy import text

from src.config import LEAGUES, SEASONS
from src.db import upsert
from src.extract.fetch import match_file, table_file
from src.transform.parse import parse_season


def _changed(existing, row):
    """True if a parsed match is new, unfinished, or edited since last load."""
    old = existing.get(row["match_id"])
    if old is None or not row["is_finished"]:
        return True
    return old != (row["is_finished"], row["last_update_utc"])


def load_raw(engine, mode="incremental", seasons=None):
    """Parse every raw match file and upsert it. Returns row counts."""
    seasons = seasons or SEASONS
    leagues, teams, venues, matches, goals = {}, {}, {}, [], []
    skipped = dropped_goals = 0
    for league in LEAGUES:
        for season in seasons:  # ascending, so the latest team name wins
            path = match_file(league, season)
            if not path.exists():
                continue
            parsed = parse_season(json.loads(path.read_text("utf-8")), league, season)
            leagues[league] = parsed["league"]
            teams.update(parsed["teams"])
            venues.update(parsed["venues"])
            matches.extend(parsed["matches"])
            goals.extend(parsed["goals"])
            skipped += parsed["skipped"]
            dropped_goals += parsed["placeholder_goals_dropped"]
    parsed_total = len(matches)

    existing = {}
    if mode == "incremental":
        with engine.connect() as conn:
            rows = conn.execute(text(
                "SELECT match_id, is_finished, last_update_utc FROM fact_match")).all()
        existing = {r[0]: (r[1], r[2]) for r in rows}
        matches = [m for m in matches if _changed(existing, m)]
    keep_ids = {m["match_id"] for m in matches}
    goals = [g for g in goals if g["match_id"] in keep_ids]

    with engine.begin() as conn:  # one transaction: dims, matches, goals-as-a-set
        upsert(engine, "dim_league", list(leagues.values()), ["league_shortcut"], conn=conn)
        upsert(engine, "dim_team", list(teams.values()), ["team_id"], conn=conn)
        upsert(engine, "dim_venue", list(venues.values()), ["venue_id"], conn=conn)
        upsert(engine, "fact_match", matches, ["match_id"], conn=conn)
        if keep_ids:
            conn.execute(text("DELETE FROM fact_goal WHERE match_id = ANY(:ids)"),
                         {"ids": list(keep_ids)})
        upsert(engine, "fact_goal", goals, ["goal_id"], conn=conn)

    latest = max((m["last_update_utc"] for m in matches if m["last_update_utc"]),
                 default=None)
    if dropped_goals:
        print(f"NOTE: {dropped_goals} placeholder goal rows (running score 0-0) not loaded")
    if skipped:
        print(f"WARNING: {skipped} matches skipped (missing kickoff, teams or matchday)")
    return {"rows_extracted": parsed_total, "rows_loaded": len(matches),
            "watermark": latest.isoformat() if latest else None}


COMPUTED_POINTS_SQL = """
SELECT league_shortcut, season_start_year, team_id, SUM(points) AS computed_points
FROM (
    SELECT league_shortcut, season_start_year, home_team_id AS team_id,
           CASE WHEN home_goals_ft > away_goals_ft THEN 3
                WHEN home_goals_ft = away_goals_ft THEN 1 ELSE 0 END AS points
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
    UNION ALL
    SELECT league_shortcut, season_start_year, away_team_id,
           CASE WHEN away_goals_ft > home_goals_ft THEN 3
                WHEN away_goals_ft = home_goals_ft THEN 1 ELSE 0 END
    FROM fact_match
    WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
) t
GROUP BY league_shortcut, season_start_year, team_id
"""


def load_table_validation(engine, seasons=None):
    """Compare official API tables with points rebuilt from fact_match."""
    import pandas as pd
    seasons = seasons or SEASONS
    with engine.connect() as conn:
        computed = pd.read_sql(text(COMPUTED_POINTS_SQL), conn)
    lookup = {(r.league_shortcut, int(r.season_start_year), int(r.team_id)):
              int(r.computed_points) for r in computed.itertuples()}
    records, missing = [], 0
    for league in LEAGUES:
        for season in seasons:
            path = table_file(league, season)
            if not path.exists():
                continue
            for row in json.loads(path.read_text("utf-8")):
                team_id = row.get("teamInfoId")
                official = row.get("points")
                if team_id is None or official is None:
                    missing += 1
                    continue
                comp = lookup.get((league, season, team_id), 0)
                records.append({
                    "league_shortcut": league, "season_start_year": season,
                    "team_id": team_id, "official_points": official,
                    "computed_points": comp, "points_diff": comp - official})
    if missing:
        print(f"WARNING: {missing} official table rows had no teamInfoId/points")
    n = upsert(engine, "table_validation", records,
               ["league_shortcut", "season_start_year", "team_id"])
    return {"rows_loaded": n}
