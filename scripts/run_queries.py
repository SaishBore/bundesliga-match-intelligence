"""Run every query in sql/03_analysis_queries.sql and save the results to docs/query_results.txt."""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from sqlalchemy import text

from src.db import get_engine

MAX_ROWS = 30
pd.set_option("display.width", 220)
pd.set_option("display.max_columns", 30)

sql_text = (ROOT / "sql" / "03_analysis_queries.sql").read_text(encoding="utf-8")
engine = get_engine()
out, current_title, failures = [], "", 0

for block in re.split(r";[ \t]*\n", sql_text):
    titles = re.findall(r"^-- =====\s*(.+?)\s*=*\s*$", block, flags=re.M)
    if titles:
        current_title = titles[-1]
    code = "\n".join(l for l in block.splitlines() if not l.strip().startswith("--")).strip()
    if not code.upper().startswith(("SELECT", "WITH")):
        continue
    out.append(f"\n{'=' * 100}\n{current_title}\n{'=' * 100}")
    try:
        with engine.connect() as conn:
            df = pd.read_sql(text(code), conn)
        shown = df.head(MAX_ROWS)
        out.append(shown.to_string(index=False) if len(df) else "(no rows)")
        if len(df) > MAX_ROWS:
            out.append(f"... {len(df)} rows in total, first {MAX_ROWS} shown")
    except Exception as error:  # noqa: BLE001
        failures += 1
        out.append(f"ERROR: {str(error).splitlines()[0]}")

target = ROOT / "docs" / "query_results.txt"
target.write_text("\n".join(out), encoding="utf-8")
print(f"Saved {target}  ({failures} queries failed)")
