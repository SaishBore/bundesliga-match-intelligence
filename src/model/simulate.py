"""Monte Carlo season simulation (vectorised with NumPy, no Python loop over sims)."""
import argparse
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from sqlalchemy import text

from src.config import N_SIMS
from src.db import get_engine, upsert
from src.model.probs import goal_means


def simulate_core(base_pts, base_gf, base_ga, home_idx, away_idx, lam_home, lam_away,
                  n_sims=N_SIMS, seed=42, n_top=4, n_rel=3):
    """Simulate the remaining fixtures n_sims times.

    base_* : arrays (n_teams,) with points / goals for / against so far
    home_idx, away_idx, lam_* : arrays (n_fixtures,)
    Returns dict with p_title, p_top4, p_relegation, expected_points (n_teams,).
    Ranking: points, goal difference, goals scored, then a random tie-break.
    """
    rng = np.random.default_rng(seed)
    n_teams, n_fix = len(base_pts), len(home_idx)
    hg = rng.poisson(lam_home, size=(n_sims, n_fix))
    ag = rng.poisson(lam_away, size=(n_sims, n_fix))
    home_pts = np.where(hg > ag, 3, np.where(hg == ag, 1, 0))
    away_pts = np.where(ag > hg, 3, np.where(hg == ag, 1, 0))

    home_onehot = np.zeros((n_fix, n_teams))
    away_onehot = np.zeros((n_fix, n_teams))
    home_onehot[np.arange(n_fix), home_idx] = 1
    away_onehot[np.arange(n_fix), away_idx] = 1

    pts = base_pts + home_pts @ home_onehot + away_pts @ away_onehot
    gf = base_gf + hg @ home_onehot + ag @ away_onehot
    ga = base_ga + ag @ home_onehot + hg @ away_onehot
    score = pts * 1e6 + (gf - ga + 500) * 1e3 + gf + rng.random(pts.shape) * 0.5
    rank = np.argsort(np.argsort(-score, axis=1), axis=1)   # 0 = champion
    return {
        "expected_points": pts.mean(axis=0),
        "p_title": (rank == 0).mean(axis=0),
        "p_top4": (rank < n_top).mean(axis=0),
        "p_relegation": (rank >= n_teams - n_rel).mean(axis=0),
    }


def latest_finished_matchday(engine, league, season):
    with engine.connect() as conn:
        return conn.execute(text("""
            SELECT COALESCE(MAX(matchday), 0) FROM (
              SELECT matchday FROM fact_match
              WHERE league_shortcut = :l AND season_start_year = :s
              GROUP BY matchday HAVING BOOL_AND(is_finished)) x"""),
            {"l": league, "s": season}).scalar()


def simulate_season(engine, league, season, as_of, n_sims=N_SIMS, store=True, seed=42):
    """Simulate everything after matchday `as_of` of one season; store in sim_results."""
    with engine.connect() as conn:
        params = dict(conn.execute(text("SELECT param_name, value FROM model_params")).all())
        matches = pd.read_sql(text("""
            SELECT match_id, matchday, home_team_id, away_team_id, home_goals_ft,
                   away_goals_ft, is_finished FROM fact_match
            WHERE league_shortcut = :l AND season_start_year = :s"""),
            conn, params={"l": league, "s": season})
        ratings = pd.read_sql(text("""
            SELECT DISTINCT ON (e.team_id) e.team_id, e.rating_after AS rating
            FROM elo_rating e JOIN fact_match m USING (match_id)
            WHERE m.league_shortcut = :l AND m.season_start_year = :s AND m.matchday <= :md
            ORDER BY e.team_id, e.kickoff_utc DESC"""), conn,
            params={"l": league, "s": season, "md": as_of})
        start = pd.read_sql(text("""
            SELECT DISTINCT ON (e.team_id) e.team_id, e.rating_before AS rating
            FROM elo_rating e JOIN fact_match m USING (match_id)
            WHERE m.league_shortcut = :l AND m.season_start_year = :s
            ORDER BY e.team_id, e.kickoff_utc ASC"""), conn,
            params={"l": league, "s": season})
    if matches.empty or not params:
        raise RuntimeError("No matches or no fitted model parameters")

    teams = sorted(set(matches.home_team_id) | set(matches.away_team_id))
    idx = {t: i for i, t in enumerate(teams)}
    rating = {int(r.team_id): float(r.rating) for r in start.itertuples()}
    rating.update({int(r.team_id): float(r.rating) for r in ratings.itertuples()})

    scored = matches.home_goals_ft.notna() & matches.away_goals_ft.notna()
    played = matches[(matches.matchday <= as_of) & matches.is_finished & scored]
    remaining = matches.drop(played.index)

    base_pts, base_gf, base_ga = (np.zeros(len(teams)) for _ in range(3))
    for r in played.itertuples():
        h, a = idx[r.home_team_id], idx[r.away_team_id]
        base_gf[h] += r.home_goals_ft; base_ga[h] += r.away_goals_ft
        base_gf[a] += r.away_goals_ft; base_ga[a] += r.home_goals_ft
        if r.home_goals_ft > r.away_goals_ft:
            base_pts[h] += 3
        elif r.home_goals_ft < r.away_goals_ft:
            base_pts[a] += 3
        else:
            base_pts[h] += 1; base_pts[a] += 1

    home_idx = remaining.home_team_id.map(idx).to_numpy()
    away_idx = remaining.away_team_id.map(idx).to_numpy()
    diff = np.array([rating.get(int(h), 1500.0) - rating.get(int(a), 1500.0)
                     for h, a in zip(remaining.home_team_id, remaining.away_team_id)])
    lam_h, lam_a = goal_means(diff, params)
    sim = simulate_core(base_pts, base_gf, base_ga, home_idx, away_idx, lam_h, lam_a,
                        n_sims=n_sims, seed=seed)

    run_at = datetime.now(timezone.utc)
    records = [{
        "league_shortcut": league, "season_start_year": season, "as_of_matchday": as_of,
        "team_id": int(t), "expected_points": round(float(sim["expected_points"][i]), 1),
        "p_title": round(float(sim["p_title"][i]), 4),
        "p_top4": round(float(sim["p_top4"][i]), 4),
        "p_relegation": round(float(sim["p_relegation"][i]), 4),
        "n_sims": n_sims, "run_at": run_at} for t, i in idx.items()]
    if store:
        upsert(engine, "sim_results", records,
               ["league_shortcut", "season_start_year", "as_of_matchday", "team_id"])
    return pd.DataFrame(records)


def simulate_all_matchdays(engine, league, season, n_sims=N_SIMS):
    """Fill sim_results for every matchday 0..latest (feeds the Title Race chart)."""
    latest = latest_finished_matchday(engine, league, season)
    for md in range(0, latest + 1):
        simulate_season(engine, league, season, md, n_sims)
    return latest + 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Run season simulations")
    ap.add_argument("--league", default="bl1")
    ap.add_argument("--season", type=int, required=True)
    ap.add_argument("--matchday", type=int, help="as-of matchday (omit with --all)")
    ap.add_argument("--all", action="store_true", help="every matchday of the season")
    ap.add_argument("--sims", type=int, default=N_SIMS)
    args = ap.parse_args()
    eng = get_engine()
    if args.all:
        print("runs:", simulate_all_matchdays(eng, args.league, args.season, args.sims))
    else:
        print(simulate_season(eng, args.league, args.season, args.matchday, args.sims)
              .sort_values("p_title", ascending=False).head(10))
