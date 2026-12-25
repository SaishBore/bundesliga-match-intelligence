"""Elo tests, including the no-leakage proof."""
import numpy as np
import pandas as pd

from src.model.elo import expected_score, goal_multiplier, run_elo
from src.model.probs import wdl_probs


def toy_matches(n=60, seed=1):
    rng = np.random.default_rng(seed)
    teams = [1, 2, 3, 4, 5, 6]
    rows = []
    for i in range(n):
        h, a = rng.choice(teams, 2, replace=False)
        rows.append({"match_id": i + 1, "league_shortcut": "bl1", "season_start_year": 2010,
                     "kickoff_utc": pd.Timestamp("2010-08-01", tz="UTC") + pd.Timedelta(days=i),
                     "home_team_id": int(h), "away_team_id": int(a),
                     "home_goals_ft": int(rng.poisson(1.6)), "away_goals_ft": int(rng.poisson(1.2))})
    return pd.DataFrame(rows)


def test_goal_multiplier_grows_with_margin():
    assert goal_multiplier(1) == 1.0 and goal_multiplier(-2) == 1.5
    assert goal_multiplier(4) > goal_multiplier(3) > goal_multiplier(2)


def test_equal_ratings_without_bonus_expect_half():
    assert abs(expected_score(0) - 0.5) < 1e-12


def test_elo_is_zero_sum():
    elo = run_elo(toy_matches(), k=20, home_bonus=60)
    assert abs((elo.rating_after - elo.rating_before).sum()) < 1e-6


def test_first_rating_is_1500():
    elo = run_elo(toy_matches(), k=20, home_bonus=60)
    first = elo.sort_values("kickoff_utc").iloc[0]
    assert first.rating_before == 1500.0


def test_no_leakage_rating_before_ignores_current_and_future_results():
    """rating_before of match i must not change if match i and everything after change."""
    matches = toy_matches()
    full = run_elo(matches, 20, 60)
    cut = 30
    altered = matches.copy()
    altered.loc[cut:, ["home_goals_ft", "away_goals_ft"]] = [9, 0]   # rewrite the future
    changed = run_elo(altered, 20, 60)
    key = ["match_id", "team_id"]
    a = full[full.match_id <= cut].set_index(key).rating_before.sort_index()
    b = changed[changed.match_id <= cut].set_index(key).rating_before.sort_index()
    # matches 1..cut (index < cut) are identical; match cut+1 onwards may differ only after
    first_changed = matches.match_id.iloc[cut]
    a = a[a.index.get_level_values(0) <= first_changed]
    b = b[b.index.get_level_values(0) <= first_changed]
    assert np.allclose(a.to_numpy(), b.to_numpy())


def test_no_leakage_truncating_the_future_does_not_change_the_past():
    matches = toy_matches()
    full = run_elo(matches, 20, 60).set_index(["match_id", "team_id"]).rating_before
    part = run_elo(matches.iloc[:25], 20, 60).set_index(["match_id", "team_id"]).rating_before
    assert np.allclose(full.loc[part.index].to_numpy(), part.to_numpy())


def test_probabilities_sum_to_one_and_are_valid():
    p = wdl_probs(np.array([-300, 0, 150, 400]), theta=0.4)
    assert np.allclose(p.sum(axis=1), 1) and (p >= 0).all()
    assert p[2, 0] > p[2, 2]   # home favourite is more likely to win than lose
