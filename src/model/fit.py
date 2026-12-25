"""Fit Elo parameters on the TRAIN seasons only, then backtest on the TEST seasons.

Train: season_start_year <= TRAIN_END_SEASON (2010..2018). Test: later seasons.
Test seasons are never used for tuning. Ratings for test matches still come from a
single chronological pass, so they only contain information from before each kickoff.
Metrics are computed on bl1 matches only.
"""
import numpy as np
import pandas as pd

from src.config import FIRST_SEASON, TRAIN_END_SEASON
from src.db import upsert
from src.model.elo import elo_arrays, load_scored_matches, run_elo, sort_matches
from src.model.probs import (OUTCOMES, brier_multiclass, fit_poisson_goals, log_loss,
                             outcome_index, wdl_probs)

K_GRID = list(range(10, 65, 5))
HOME_BONUS_GRID = list(range(0, 125, 10))
THETA_GRID = np.round(np.arange(0.05, 1.0001, 0.05), 2)


def fit_parameters(matches, train_end=TRAIN_END_SEASON):
    """Grid-search K, home bonus and draw width theta on the training seasons."""
    train = sort_matches(matches[matches.season_start_year <= train_end])
    if train.empty:
        raise ValueError("No training matches found")
    cols = (train.home_team_id.to_numpy(), train.away_team_id.to_numpy(),
            train.home_goals_ft.to_numpy(), train.away_goals_ft.to_numpy(),
            train.league_shortcut.to_numpy(), train.season_start_year.to_numpy())
    # score bl1 matches, skipping the first season (rating burn-in)
    mask = ((train.league_shortcut == "bl1")
            & (train.season_start_year > FIRST_SEASON)).to_numpy()
    if not mask.any():
        mask = (train.league_shortcut == "bl1").to_numpy()
    y = outcome_index(cols[2][mask], cols[3][mask])

    best = (np.inf, None)
    for k in K_GRID:
        for hb in HOME_BONUS_GRID:
            rh, ra, _, _ = elo_arrays(*cols, k, hb)
            diff = (rh - ra)[mask] + hb
            for theta in THETA_GRID:
                score = brier_multiclass(wdl_probs(diff, theta), y)
                if score < best[0]:
                    best = (score, {"k": float(k), "home_bonus": float(hb),
                                    "theta": float(theta)})
    params = best[1]
    rh, ra, _, _ = elo_arrays(*cols, params["k"], params["home_bonus"])
    goals = fit_poisson_goals((rh - ra)[mask], cols[2][mask], cols[3][mask])
    params.update(goals)
    params["train_brier"] = float(best[0])
    params["train_end"] = float(train_end)
    return params


def _calibration(probs, y, buckets=10):
    rows = []
    edges = np.linspace(0, 1, buckets + 1)
    for j, outcome in enumerate(OUTCOMES):
        for lo, hi in zip(edges[:-1], edges[1:]):
            sel = (probs[:, j] >= lo) & ((probs[:, j] < hi) | (hi == 1.0))
            n = int(sel.sum())
            rows.append({
                "model_name": "elo", "outcome": outcome,
                "bucket_low": round(float(lo), 2), "bucket_high": round(float(hi), 2),
                "n": n,
                "mean_predicted": float(probs[sel, j].mean()) if n else None,
                "actual_freq": float((y[sel] == j).mean()) if n else None})
    return rows


def backtest(matches, params, train_end=TRAIN_END_SEASON):
    """Return (metric rows, calibration rows, elo_rating DataFrame)."""
    m = sort_matches(matches)
    elo = run_elo(m, params["k"], params["home_bonus"])
    n = len(m)
    diff = (elo.rating_before.to_numpy()[:n] - elo.rating_before.to_numpy()[n:]
            + params["home_bonus"])
    y_all = outcome_index(m.home_goals_ft.to_numpy(), m.away_goals_ft.to_numpy())
    is_bl1 = (m.league_shortcut == "bl1").to_numpy()
    season = m.season_start_year.to_numpy()
    train_mask = is_bl1 & (season <= train_end)
    base_rates = np.array([(y_all[train_mask] == j).mean() for j in range(3)])

    metrics = []

    def add(scope, mask):
        if not mask.any():
            return
        pe = wdl_probs(diff[mask], params["theta"])
        pb = np.tile(base_rates, (int(mask.sum()), 1))
        y = y_all[mask]
        brier_e, brier_b = brier_multiclass(pe, y), brier_multiclass(pb, y)
        values = {
            ("elo", "brier"): brier_e, ("baseline", "brier"): brier_b,
            ("elo", "log_loss"): log_loss(pe, y), ("baseline", "log_loss"): log_loss(pb, y),
            ("elo", "favourite_accuracy"): float((pe.argmax(axis=1) == y).mean()),
            ("baseline", "favourite_accuracy"): float((pb.argmax(axis=1) == y).mean()),
            ("elo", "brier_skill_vs_baseline"): 1 - brier_e / brier_b,
            ("elo", "n_matches"): float(mask.sum()),
        }
        for (model, metric), value in values.items():
            metrics.append({"model_name": model, "scope": scope,
                            "metric": metric, "value": float(value)})

    add("train", train_mask & (season > FIRST_SEASON))
    test_mask = is_bl1 & (season > train_end)
    add("test", test_mask)
    for s in sorted(set(season[test_mask])):
        add(f"season_{int(s)}", is_bl1 & (season == s))
    calibration = (_calibration(wdl_probs(diff[test_mask], params["theta"]), y_all[test_mask])
                   if test_mask.any() else [])
    return metrics, calibration, elo


def fit_and_store(engine, refit=True, train_end=TRAIN_END_SEASON):
    """Fit (or reuse) parameters, rebuild elo_rating, backtest, and store everything."""
    from sqlalchemy import text
    matches = load_scored_matches(engine)
    if matches.empty:
        raise RuntimeError("No scored matches in fact_match")
    params = None
    if not refit:
        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT param_name, value FROM model_params")).all())
        if {"k", "home_bonus", "theta", "a_home", "a_away", "b_goal"} <= set(rows):
            params = rows
    if params is None:
        params = fit_parameters(matches, train_end)
    metrics, calibration, elo = backtest(matches, params, train_end)

    elo_records = elo.assign(
        rating_before=elo.rating_before.round(2),
        rating_after=elo.rating_after.round(2)).to_dict("records")
    with engine.begin() as conn:
        conn.execute(text("TRUNCATE elo_rating"))
        upsert(engine, "elo_rating", elo_records, ["team_id", "match_id"], conn=conn)
        upsert(engine, "model_params",
               [{"param_name": k, "value": float(v)} for k, v in params.items()],
               ["param_name"], conn=conn)
        upsert(engine, "model_metrics", metrics, ["model_name", "scope", "metric"], conn=conn)
        upsert(engine, "model_calibration", calibration,
               ["model_name", "outcome", "bucket_low"], conn=conn)
    test = {r["metric"]: r["value"] for r in metrics
            if r["scope"] == "test" and r["model_name"] == "elo"}
    base = {r["metric"]: r["value"] for r in metrics
            if r["scope"] == "test" and r["model_name"] == "baseline"}
    print(f"  params: K={params['k']}, home_bonus={params['home_bonus']}, "
          f"theta={params['theta']}")
    print(f"  TEST Brier elo={test.get('brier')} baseline={base.get('brier')}")
    return {"rows_loaded": len(elo_records)}
