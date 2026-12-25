"""Elo rating model (leak-free by construction: rating_before is read BEFORE
the match result is used, and matches are processed in kickoff order)."""
import numpy as np
import pandas as pd
from sqlalchemy import text

from src.config import FIRST_SEASON

START_RATING = 1500.0
MATCH_COLS = ["match_id", "league_shortcut", "season_start_year", "kickoff_utc",
              "home_team_id", "away_team_id", "home_goals_ft", "away_goals_ft"]


def goal_multiplier(goal_diff):
    """Bigger wins move ratings more (World Football Elo convention)."""
    gd = abs(goal_diff)
    if gd <= 1:
        return 1.0
    if gd == 2:
        return 1.5
    return (11 + gd) / 8


def expected_score(diff):
    """Expected score for the home side given rating diff incl. home bonus."""
    return 1 / (1 + 10 ** (-diff / 400))


def elo_arrays(home, away, home_goals, away_goals, league, season, k, home_bonus,
               first_season=FIRST_SEASON, start=START_RATING):
    """Run Elo over matches that are ALREADY sorted in kickoff order.

    A team seen for the first time starts at 1500 in the first season, and at the
    current average of its league afterwards (this covers promotion from bl2).
    Returns four arrays: home/away rating before and after each match.
    """
    n = len(home)
    rh_b, ra_b, rh_a, ra_a = (np.empty(n) for _ in range(4))
    rating, team_league = {}, {}

    def initial(lg, sn):
        if sn == first_season:
            return start
        peers = [r for t, r in rating.items() if team_league[t] == lg]
        return sum(peers) / len(peers) if peers else start

    for i in range(n):
        h, a, lg = home[i], away[i], league[i]
        for team in (h, a):
            if team not in rating:
                rating[team] = initial(lg, season[i])
            team_league[team] = lg
        rh, ra = rating[h], rating[a]
        rh_b[i], ra_b[i] = rh, ra            # read BEFORE using the result
        gd = home_goals[i] - away_goals[i]
        score = 1.0 if gd > 0 else (0.5 if gd == 0 else 0.0)
        delta = k * goal_multiplier(gd) * (score - expected_score(rh - ra + home_bonus))
        rating[h], rating[a] = rh + delta, ra - delta
        rh_a[i], ra_a[i] = rating[h], rating[a]
    return rh_b, ra_b, rh_a, ra_a


def sort_matches(df):
    return df.sort_values(["kickoff_utc", "match_id"]).reset_index(drop=True)


def run_elo(matches, k, home_bonus, first_season=FIRST_SEASON):
    """Return the elo_rating table (two rows per match) for a matches DataFrame."""
    m = sort_matches(matches)
    rh_b, ra_b, rh_a, ra_a = elo_arrays(
        m.home_team_id.to_numpy(), m.away_team_id.to_numpy(),
        m.home_goals_ft.to_numpy(), m.away_goals_ft.to_numpy(),
        m.league_shortcut.to_numpy(), m.season_start_year.to_numpy(),
        k, home_bonus, first_season)
    common = {"match_id": m.match_id, "kickoff_utc": m.kickoff_utc, "k_factor": float(k)}
    home = pd.DataFrame({**common, "team_id": m.home_team_id, "is_home": True,
                         "rating_before": rh_b, "rating_after": rh_a})
    away = pd.DataFrame({**common, "team_id": m.away_team_id, "is_home": False,
                         "rating_before": ra_b, "rating_after": ra_a})
    return pd.concat([home, away], ignore_index=True)


def load_scored_matches(engine):
    """All finished matches with a full-time score, from both leagues."""
    with engine.connect() as conn:
        return pd.read_sql(text(f"""
            SELECT {', '.join(MATCH_COLS)} FROM fact_match
            WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL
            ORDER BY kickoff_utc, match_id"""), conn)
