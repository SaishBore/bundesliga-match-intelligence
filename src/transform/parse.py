"""Transform: flatten OpenLigaDB match JSON into table-shaped dicts.

IMPORTANT: the result-type ids below are what OpenLigaDB normally uses
(resultTypeID 1 = Halbzeit, 2 = Endergebnis). Verify them on your own data with
explore_api.py before trusting the numbers (the project brief asks for this).
"""
import pandas as pd

from src.config import LEAGUES

HALFTIME_TYPE_ID = 1
FINAL_TYPE_ID = 2


def _trunc(value, size):
    return None if value is None else str(value)[:size]


def parse_ts(value, local_fallback=False):
    """Parse an API timestamp to an aware UTC datetime. Naive values are UTC
    unless local_fallback=True (then they are Europe/Berlin local time)."""
    if not value:
        return None
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Europe/Berlin") if local_fallback else ts.tz_localize("UTC")
    return ts.tz_convert("UTC").to_pydatetime()


def _classify_result(result):
    type_id = result.get("resultTypeID")
    name = (result.get("resultName") or "").strip().lower()
    if type_id == FINAL_TYPE_ID or name == "endergebnis":
        return "ft"
    if type_id == HALFTIME_TYPE_ID or name.startswith("halbzeit"):
        return "ht"
    return None


def _score(a, b):
    """Return (a, b) only when both are valid non-negative ints."""
    if a is None or b is None or a < 0 or b < 0:
        return None, None
    return int(a), int(b)


def extract_scores(match_results):
    """Return (ht_home, ht_away, ft_home, ft_away); None where missing."""
    found = {"ht": (None, None), "ft": (None, None)}
    for result in match_results or []:
        kind = _classify_result(result)
        if kind:
            found[kind] = _score(result.get("pointsTeam1"), result.get("pointsTeam2"))
    return (*found["ht"], *found["ft"])


def parse_match(match, league, season):
    """Flatten one match into a fact_match row. Returns None if unusable."""
    kickoff = parse_ts(match.get("matchDateTimeUTC")) or parse_ts(
        match.get("matchDateTime"), local_fallback=True)
    group = match.get("group") or {}
    team1, team2 = match.get("team1") or {}, match.get("team2") or {}
    if kickoff is None or not team1.get("teamId") or not team2.get("teamId") \
            or group.get("groupOrderID") is None:
        return None
    ht_h, ht_a, ft_h, ft_a = extract_scores(match.get("matchResults"))
    location = match.get("location") or {}
    viewers = match.get("numberOfViewers")
    return {
        "match_id": match["matchID"],
        "league_shortcut": league,
        "season_start_year": season,
        "matchday": group["groupOrderID"],
        "kickoff_utc": kickoff,
        "home_team_id": team1["teamId"],
        "away_team_id": team2["teamId"],
        "home_goals_ht": ht_h, "away_goals_ht": ht_a,
        "home_goals_ft": ft_h, "away_goals_ft": ft_a,
        "is_finished": bool(match.get("matchIsFinished")),
        "attendance": viewers if viewers is not None and viewers >= 0 else None,
        "venue_id": location.get("locationID"),
        "last_update_utc": parse_ts(match.get("lastUpdateDateTime")),
    }


def parse_goals(match):
    """Flatten the goals of one match into fact_goal rows."""
    rows = []
    for goal in match.get("goals") or []:
        if goal.get("goalID") is None:
            continue
        home_after, away_after = goal.get("scoreTeam1") or 0, goal.get("scoreTeam2") or 0
        if home_after == 0 and away_after == 0:
            # A goal cannot leave the score at 0-0: this is a placeholder or duplicate row
            # (Q12 root cause). Raw files keep it; it is not loaded into fact_goal.
            continue
        scorer_id = goal.get("goalGetterID") or None  # 0 means unknown
        rows.append({
            "goal_id": goal["goalID"],
            "match_id": match["matchID"],
            "minute": goal.get("matchMinute"),
            "scorer_id": scorer_id,
            "scorer_name": _trunc((goal.get("goalGetterName") or "").strip() or None, 100),
            "score_home_after": home_after,
            "score_away_after": away_after,
            "is_penalty": bool(goal.get("isPenalty")),
            "is_own_goal": bool(goal.get("isOwnGoal")),
            "is_overtime": bool(goal.get("isOvertime")),
        })
    return rows


def parse_season(matches, league, season):
    """Parse one raw league-season file into dicts of rows per table."""
    out = {"league": None, "teams": {}, "venues": {}, "matches": [], "goals": [],
           "skipped": 0, "placeholder_goals_dropped": 0}
    league_name = LEAGUES[league]["name"]
    for match in matches:
        row = parse_match(match, league, season)
        if row is None:
            out["skipped"] += 1
            continue
        league_name = match.get("leagueName") or league_name
        out["matches"].append(row)
        goal_rows = parse_goals(match)
        out["placeholder_goals_dropped"] += len(match.get("goals") or []) - len(goal_rows)
        out["goals"].extend(goal_rows)
        for key in ("team1", "team2"):
            team = match[key]
            out["teams"][team["teamId"]] = {
                "team_id": team["teamId"],
                "team_name": _trunc(team.get("teamName"), 100) or "unknown",
                "short_name": _trunc(team.get("shortName"), 50),
                "icon_url": _trunc(team.get("teamIconUrl"), 300),
            }
        loc = match.get("location")
        if loc and loc.get("locationID") is not None:
            out["venues"][loc["locationID"]] = {
                "venue_id": loc["locationID"],
                "city": _trunc(loc.get("locationCity"), 100),
                "stadium": _trunc(loc.get("locationStadium"), 150),
            }
    out["league"] = {"league_shortcut": league, "league_name": _trunc(league_name, 100),
                     "tier": LEAGUES[league]["tier"]}
    return out
