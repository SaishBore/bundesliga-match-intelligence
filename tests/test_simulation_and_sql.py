"""Simulation checks and one SQL result verified against a hand-calculated value."""
import sqlite3

import numpy as np

from src.load.loader import COMPUTED_POINTS_SQL
from src.model.simulate import simulate_core


def test_simulation_probabilities_are_consistent():
    n = 6
    home = np.array([0, 1, 2, 3, 4, 5, 0, 2])
    away = np.array([1, 2, 3, 4, 5, 0, 3, 5])
    sim = simulate_core(np.zeros(n), np.zeros(n), np.zeros(n), home, away,
                        np.full(8, 1.5), np.full(8, 1.1), n_sims=4000, seed=3, n_top=2, n_rel=1)
    assert abs(sim["p_title"].sum() - 1) < 1e-9
    assert abs(sim["p_top4"].sum() - 2) < 1e-9
    assert abs(sim["p_relegation"].sum() - 1) < 1e-9


def test_finished_season_has_no_uncertainty():
    sim = simulate_core(np.array([9.0, 6.0, 3.0]), np.array([5.0, 3, 1]), np.array([1.0, 3, 5]),
                        np.array([], dtype=int), np.array([], dtype=int),
                        np.array([]), np.array([]), n_sims=100, n_top=1, n_rel=1)
    assert sim["p_title"].tolist() == [1.0, 0.0, 0.0]
    assert sim["p_relegation"].tolist() == [0.0, 0.0, 1.0]


def test_computed_points_sql_matches_hand_calculation():
    """A 2-1 B, B 1-1 C, C 3-0 A, plus one unfinished match that must be ignored.
    Hand calculation: A = 3, B = 1, C = 1 + 3 = 4."""
    con = sqlite3.connect(":memory:")
    con.execute("""CREATE TABLE fact_match (league_shortcut TEXT, season_start_year INT,
        home_team_id INT, away_team_id INT, home_goals_ft INT, away_goals_ft INT,
        is_finished BOOLEAN)""")
    con.executemany("INSERT INTO fact_match VALUES ('bl1', 2024, ?, ?, ?, ?, ?)", [
        (1, 2, 2, 1, 1), (2, 3, 1, 1, 1), (3, 1, 3, 0, 1), (1, 3, None, None, 0)])
    result = {row[2]: row[3] for row in con.execute(COMPUTED_POINTS_SQL)}
    assert result == {1: 3, 2: 1, 3: 4}
