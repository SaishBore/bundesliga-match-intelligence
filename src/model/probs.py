"""Probability maths shared by training, the simulator and the app."""
import numpy as np

SCALE = 400 / np.log(10)       # Elo points per logistic unit (~173.7)
OUTCOMES = ["home", "draw", "away"]


def wdl_probs(diff, theta):
    """Ordered-logit win/draw/loss from rating difference (home bonus included).

    P(home) = sigmoid(x - theta), P(away) = sigmoid(-x - theta), P(draw) = rest.
    theta >= 0 is the draw width. Returns an array of shape (n, 3).
    """
    x = np.asarray(diff, dtype=float) / SCALE
    p_home = 1 / (1 + np.exp(-(x - theta)))
    p_away = 1 / (1 + np.exp(-(-x - theta)))
    return np.column_stack([p_home, 1 - p_home - p_away, p_away])


def outcome_index(home_goals, away_goals):
    """0 = home win, 1 = draw, 2 = away win."""
    home_goals, away_goals = np.asarray(home_goals), np.asarray(away_goals)
    return np.where(home_goals > away_goals, 0, np.where(home_goals == away_goals, 1, 2))


def brier_multiclass(probs, outcome_idx):
    """Mean over matches of sum_k (p_k - y_k)^2. Lower is better, 0..2."""
    onehot = np.eye(3)[outcome_idx]
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def log_loss(probs, outcome_idx):
    p = np.clip(probs[np.arange(len(outcome_idx)), outcome_idx], 1e-12, 1)
    return float(-np.mean(np.log(p)))


def fit_poisson_goals(rating_diff, home_goals, away_goals, iterations=30):
    """Poisson regression (IRLS) for goals.

    log(lambda_home) = a_home + b * x,  log(lambda_away) = a_away - b * x,
    with x = rating difference (without home bonus) / 400.
    """
    x = np.asarray(rating_diff, dtype=float) / 400
    n = len(x)
    design = np.zeros((2 * n, 3))
    design[:n, 0], design[n:, 1] = 1, 1
    design[:n, 2], design[n:, 2] = x, -x
    y = np.concatenate([home_goals, away_goals]).astype(float)
    beta = np.array([np.log(max(y.mean(), 0.1))] * 2 + [0.0])
    for _ in range(iterations):
        eta = design @ beta
        mu = np.exp(eta)
        z = eta + (y - mu) / mu
        wx = design * mu[:, None]
        beta = np.linalg.solve(design.T @ wx, wx.T @ z)
    return {"a_home": float(beta[0]), "a_away": float(beta[1]), "b_goal": float(beta[2])}


def goal_means(rating_diff, params):
    """Expected goals (home, away) from the rating difference without home bonus."""
    x = np.asarray(rating_diff, dtype=float) / 400
    return (np.exp(params["a_home"] + params["b_goal"] * x),
            np.exp(params["a_away"] - params["b_goal"] * x))


def scoreline_matrix(lambda_home, lambda_away, max_goals=7):
    """Independent-Poisson probability of each scoreline (rows home, cols away)."""
    from math import factorial
    k = np.arange(max_goals + 1)
    fact = np.array([factorial(int(i)) for i in k], dtype=float)
    ph = np.exp(-lambda_home) * lambda_home ** k / fact
    pa = np.exp(-lambda_away) * lambda_away ** k / fact
    return np.outer(ph, pa)
