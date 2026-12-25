"""Q18: EXPLAIN ANALYZE of the rolling-form query before and after adding indexes.

    python scripts/explain_proof.py            # uses team_id 40 (FC Bayern)
    python scripts/explain_proof.py --team-id 6
Prints the execution time (best of 5 runs) and the scan type before and after.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text

from src.db import get_engine

ap = argparse.ArgumentParser()
ap.add_argument("--team-id", type=int, default=40)
ap.add_argument("--runs", type=int, default=5)
args = ap.parse_args()

QUERY = f"""
SELECT team_id, match_id, kickoff_utc,
       SUM(points) OVER (PARTITION BY team_id ORDER BY kickoff_utc, match_id
                         ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last5
FROM fact_team_match WHERE team_id = {args.team_id}"""

engine = get_engine()


def measure(label):
    times, plan_text = [], ""
    with engine.connect() as conn:
        for _ in range(args.runs):
            rows = conn.execute(text("EXPLAIN ANALYZE " + QUERY)).scalars().all()
            plan_text = "\n".join(rows)
            times.append(float(re.search(r"Execution Time: ([\d.]+) ms", plan_text).group(1)))
    scans = sorted(set(re.findall(r"(Seq Scan|Index Scan|Index Only Scan|Bitmap Heap Scan|Bitmap Index Scan)", plan_text)))
    print(f"{label:<8} best execution time: {min(times):8.3f} ms   (all runs: {[round(t, 2) for t in times]})")
    print(f"{'':<8} scan types in plan: {', '.join(scans)}")
    return plan_text


with engine.begin() as conn:
    conn.execute(text("DROP INDEX IF EXISTS ix_match_home_kickoff"))
    conn.execute(text("DROP INDEX IF EXISTS ix_match_away_kickoff"))
    conn.execute(text("ANALYZE fact_match"))
before = measure("BEFORE")
with engine.begin() as conn:
    conn.execute(text("CREATE INDEX ix_match_home_kickoff ON fact_match (home_team_id, kickoff_utc)"))
    conn.execute(text("CREATE INDEX ix_match_away_kickoff ON fact_match (away_team_id, kickoff_utc)"))
    conn.execute(text("ANALYZE fact_match"))
after = measure("AFTER")
print("\nFull plan AFTER the index:\n" + after)
