"""Generate fake OpenLigaDB-shaped raw files for an offline end-to-end test.

    RAW_DIR=/tmp/synth FIRST_SEASON=2010 LAST_SEASON=2013 python tests/make_synthetic_raw.py

The structure mirrors what the parser expects; it is NOT real data. It deliberately
contains: missing halftime scores, missing attendance, 0-0 games, and one fake points
deduction in the official table (to exercise table_validation).
"""
import json
import os
import random
from pathlib import Path

import numpy as np

OUT = Path(os.getenv("RAW_DIR", "/tmp/synth_raw"))
FIRST, LAST = int(os.getenv("FIRST_SEASON", 2010)), int(os.getenv("LAST_SEASON", 2013))
rng, rnd = np.random.default_rng(7), random.Random(7)
match_id = goal_id = 0


def round_robin(teams):
    teams = list(teams)
    n = len(teams)
    rounds = []
    for r in range(n - 1):
        pairs = [(teams[i], teams[n - 1 - i]) for i in range(n // 2)]
        rounds.append(pairs if r % 2 == 0 else [(b, a) for a, b in pairs])
        teams = [teams[0]] + [teams[-1]] + teams[1:-1]
    return rounds + [[(b, a) for a, b in rd] for rd in rounds]


def team_obj(t):
    return {"teamId": t, "teamName": f"Team {t}", "shortName": f"T{t}",
            "teamIconUrl": f"http://x/{t}.png"}


def make_match(season, md, home, away, tier):
    global match_id, goal_id
    match_id += 1
    strength = lambda t: -t / 8
    lam_h = 1.5 * np.exp(0.25 * (strength(home) - strength(away)))
    lam_a = 1.1 * np.exp(-0.25 * (strength(home) - strength(away)))
    hg, ag = int(rng.poisson(lam_h)), int(rng.poisson(lam_a))
    events = sorted([(rnd.randint(1, 90), "h") for _ in range(hg)] +
                    [(rnd.randint(1, 90), "a") for _ in range(ag)])
    goals, sh, sa, ht_h, ht_a = [], 0, 0, 0, 0
    for minute, side in events:
        goal_id += 1
        sh, sa = sh + (side == "h"), sa + (side == "a")
        if minute <= 45:
            ht_h, ht_a = sh, sa
        goals.append({"goalID": goal_id, "scoreTeam1": sh, "scoreTeam2": sa,
                      "matchMinute": minute, "goalGetterID": (home if side == "h" else away) * 100 + rnd.randint(1, 5),
                      "goalGetterName": "Player", "isPenalty": rnd.random() < 0.1,
                      "isOwnGoal": rnd.random() < 0.03, "isOvertime": minute > 90})
    results = [{"resultName": "Endergebnis", "resultTypeID": 2, "pointsTeam1": hg, "pointsTeam2": ag}]
    if rnd.random() > 0.05:     # ~5% of matches miss the halftime result
        results.append({"resultName": "Halbzeit", "resultTypeID": 1, "pointsTeam1": ht_h, "pointsTeam2": ht_a})
    day = 7 * (md - 1)
    return {
        "matchID": match_id, "matchDateTimeUTC": f"{season}-08-{1 + day % 28:02d}T13:30:00Z"
        if False else (np.datetime64(f"{season}-08-05T13:30") + np.timedelta64(day, "D")).astype(str) + "Z",
        "matchIsFinished": True, "lastUpdateDateTime": f"{season + 1}-01-01T10:00:00.57",
        "group": {"groupOrderID": md}, "team1": team_obj(home), "team2": team_obj(away),
        "matchResults": results, "goals": goals,
        "location": {"locationID": home, "locationCity": f"City {home}", "locationStadium": f"Stadion {home}"},
        "numberOfViewers": None if rnd.random() < 0.1 else rnd.randint(10000, 60000),
        "leagueName": "1. Fussball-Bundesliga" if tier == 1 else "2. Fussball-Bundesliga"}, (hg, ag)


OUT.mkdir(parents=True, exist_ok=True)
for i, season in enumerate(range(FIRST, LAST + 1)):
    bl1 = list(range(1, 16)) + [16 + 3 * i, 17 + 3 * i, 18 + 3 * i]
    bl2 = [t for t in range(16, 37 + 3 * i) if t not in bl1][:18]
    for league, teams, tier in (("bl1", bl1, 1), ("bl2", bl2, 2)):
        pts = {t: 0 for t in teams}
        gf = {t: 0 for t in teams}
        ga = {t: 0 for t in teams}
        matches = []
        for md, pairs in enumerate(round_robin(teams), start=1):
            for home, away in pairs:
                m, (hg, ag) = make_match(season, md, home, away, tier)
                matches.append(m)
                pts[home] += 3 if hg > ag else 1 if hg == ag else 0
                pts[away] += 3 if ag > hg else 1 if hg == ag else 0
                gf[home] += hg; ga[home] += ag; gf[away] += ag; ga[away] += hg
        (OUT / f"{league}_{season}.json").write_text(json.dumps(matches))
        table = [{"teamInfoId": t, "teamName": f"Team {t}", "points": pts[t], "goals": gf[t],
                  "opponentGoals": ga[t], "matches": 34, "goalDiff": gf[t] - ga[t]} for t in teams]
        if league == "bl2" and season == FIRST + 1:
            table[0]["points"] += 3      # fake "points deduction" -> official > computed
        (OUT / f"table_{league}_{season}.json").write_text(json.dumps(table))
print("synthetic files written to", OUT, "matches:", match_id)
