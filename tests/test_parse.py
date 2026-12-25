"""Parser and cleaning tests (no database needed)."""
from datetime import timezone

from src.transform.parse import (extract_scores, parse_goals, parse_match, parse_season,
                                 parse_ts)


def make_match(**over):
    base = {
        "matchID": 1, "matchDateTimeUTC": "2024-08-23T18:30:00Z",
        "matchIsFinished": True, "lastUpdateDateTime": "2024-08-24T20:36:32.57",
        "group": {"groupOrderID": 1},
        "team1": {"teamId": 10, "teamName": "A", "shortName": "A", "teamIconUrl": "u"},
        "team2": {"teamId": 20, "teamName": "B", "shortName": None, "teamIconUrl": None},
        "matchResults": [
            {"resultName": "Endergebnis", "resultTypeID": 2, "pointsTeam1": 2, "pointsTeam2": 1},
            {"resultName": "Halbzeit", "resultTypeID": 1, "pointsTeam1": 1, "pointsTeam2": 0}],
        "goals": [], "location": {"locationID": 5, "locationCity": "X", "locationStadium": "S"},
        "numberOfViewers": 50000,
    }
    base.update(over)
    return base


def test_final_and_halftime_scores_are_read_by_result_type():
    assert extract_scores(make_match()["matchResults"]) == (1, 0, 2, 1)


def test_missing_halftime_keeps_full_time():
    results = [r for r in make_match()["matchResults"] if r["resultTypeID"] == 2]
    assert extract_scores(results) == (None, None, 2, 1)


def test_negative_placeholder_scores_become_none():
    results = [{"resultName": "Endergebnis", "resultTypeID": 2,
                "pointsTeam1": -1, "pointsTeam2": -1}]
    assert extract_scores(results) == (None, None, None, None)


def test_unfinished_match_without_results_is_kept():
    row = parse_match(make_match(matchIsFinished=False, matchResults=[]), "bl1", 2024)
    assert row is not None and row["home_goals_ft"] is None and row["is_finished"] is False


def test_timestamps_are_utc_and_local_fallback_converts():
    assert parse_ts("2024-08-23T18:30:00Z").tzinfo is not None
    local = parse_ts("2024-08-23T20:30:00", local_fallback=True)   # CEST = UTC+2
    assert local.astimezone(timezone.utc).hour == 18


def test_missing_location_and_attendance_do_not_drop_match():
    row = parse_match(make_match(location=None, numberOfViewers=None), "bl1", 2024)
    assert row["venue_id"] is None and row["attendance"] is None


def test_match_without_teams_is_skipped():
    assert parse_match(make_match(team1=None), "bl1", 2024) is None


def test_goal_flags_and_unknown_scorer():
    goals = parse_goals(make_match(goals=[
        {"goalID": 9, "scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 12,
         "goalGetterID": 0, "goalGetterName": "", "isPenalty": True,
         "isOwnGoal": False, "isOvertime": None}]))
    assert goals[0]["scorer_id"] is None and goals[0]["is_penalty"] is True
    assert goals[0]["is_overtime"] is False


def test_parse_season_collects_dimensions_and_counts_skipped():
    out = parse_season([make_match(), make_match(matchID=2, team2=None)], "bl1", 2024)
    assert len(out["matches"]) == 1 and out["skipped"] == 1
    assert set(out["teams"]) == {10, 20} and 5 in out["venues"]


def test_real_openligadb_match_2024_gladbach_leverkusen():
    """Structure copied from the real API output (bl1/2024, matchID 72214)."""
    match = {
        "matchID": 72214, "matchDateTime": "2024-08-23T20:30:00",
        "matchDateTimeUTC": "2024-08-23T18:30:00Z", "leagueName": "1. Fußball-Bundesliga 2024/2025",
        "group": {"groupName": "1. Spieltag", "groupOrderID": 1, "groupID": 45117},
        "team1": {"teamId": 87, "teamName": "Borussia Mönchengladbach", "shortName": "Gladbach",
                  "teamIconUrl": "https://i.imgur.com/KSIk0Eu.png"},
        "team2": {"teamId": 6, "teamName": "Bayer 04 Leverkusen", "shortName": "Leverkusen",
                  "teamIconUrl": "x"},
        "lastUpdateDateTime": "2024-08-24T11:29:10.647", "matchIsFinished": True,
        "matchResults": [
            {"resultName": "Halbzeitergebnis", "pointsTeam1": 0, "pointsTeam2": 2, "resultTypeID": 1},
            {"resultName": "Endergebnis", "pointsTeam1": 2, "pointsTeam2": 3, "resultTypeID": 2}],
        "goals": [{"goalID": 116414, "scoreTeam1": 2, "scoreTeam2": 3, "matchMinute": 90,
                   "goalGetterID": 18494, "goalGetterName": " F. Wirtz", "isPenalty": True,
                   "isOwnGoal": False, "isOvertime": True, "comment": "+11"}],
        "location": {"locationID": 32, "locationCity": "Mönchengladbach",
                     "locationStadium": "Borussia Park"},
        "numberOfViewers": None}
    row = parse_match(match, "bl1", 2024)
    assert (row["home_goals_ht"], row["away_goals_ht"], row["home_goals_ft"], row["away_goals_ft"]) == (0, 2, 2, 3)
    assert row["attendance"] is None and row["venue_id"] == 32 and row["matchday"] == 1
    assert parse_goals(match)[0]["scorer_name"] == "F. Wirtz"
    # results listed in the opposite order (as in bl1/2020) must give the same answer
    match["matchResults"].reverse()
    assert parse_match(match, "bl1", 2024)["home_goals_ft"] == 2


def test_placeholder_goal_rows_with_0_0_score_are_not_loaded():
    goals = parse_goals(make_match(goals=[
        {"goalID": 1, "scoreTeam1": 0, "scoreTeam2": 0, "matchMinute": None,
         "goalGetterID": None, "goalGetterName": None},
        {"goalID": 2, "scoreTeam1": 1, "scoreTeam2": 0, "matchMinute": 37,
         "goalGetterID": 5, "goalGetterName": "A. Player"}]))
    assert [g["goal_id"] for g in goals] == [2]
    out = parse_season([make_match(goals=[{"goalID": 1, "scoreTeam1": 0, "scoreTeam2": 0}])], "bl1", 2024)
    assert out["placeholder_goals_dropped"] == 1 and out["goals"] == []
