"""Explore the API by hand (Day 1-3 checkpoint). Writes api_sample_output.txt."""
import json
import time

import requests

BASE = "https://api.openligadb.de"


def get(path, retries=5, wait=5):
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(f"{BASE}/{path}", timeout=30)
            r.raise_for_status()
            return r.json()
        except requests.exceptions.RequestException as error:
            print(f"Attempt {attempt}/{retries} failed for {path}: {error}")
            if attempt == retries:
                raise
            time.sleep(wait * attempt)


out = []
matches = get("getmatchdata/bl1/2024")
out.append(f"bl1/2024 match count: {len(matches)}")
out.append("\n=== FIRST MATCH ===\n" + json.dumps(matches[0], indent=2, ensure_ascii=False))
with_goals = next((m for m in matches if m.get("goals")), None)
if with_goals:
    out.append("\n=== MATCH WITH GOALS ===\n" + json.dumps(with_goals, indent=2, ensure_ascii=False))
types = {(r["resultTypeID"], r["resultName"]) for m in matches for r in m.get("matchResults", [])}
out.append(f"\n=== RESULT TYPES SEEN (resultTypeID, resultName) ===\n{sorted(types)}")
old = get("getmatchdata/bl1/2020")
out.append(f"\nbl1/2020 match count: {len(old)}")
out.append("\n=== OFFICIAL TABLE (first 3 rows) ===\n"
           + json.dumps(get("getbltable/bl1/2024")[:3], indent=2, ensure_ascii=False))
open("api_sample_output.txt", "w", encoding="utf-8").write("\n".join(out))
print("Done. See api_sample_output.txt")
