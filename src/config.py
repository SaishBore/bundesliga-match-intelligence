"""Central configuration. Everything else imports from here."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://analyst:change_me@localhost:5432/capstone",
)
RAW_DIR = Path(os.getenv("RAW_DIR", ROOT / "data" / "raw"))
SQL_DIR = ROOT / "sql"

BASE_URL = "https://api.openligadb.de"
LEAGUES = {
    "bl1": {"name": "1. Bundesliga", "tier": 1},
    "bl2": {"name": "2. Bundesliga", "tier": 2},
}
# Env overrides exist only so tests / demos can run on a smaller window.
FIRST_SEASON = int(os.getenv("FIRST_SEASON", 2010))
LAST_SEASON = int(os.getenv("LAST_SEASON", 2025))
TRAIN_END_SEASON = int(os.getenv("TRAIN_END_SEASON", 2018))
SEASONS = list(range(FIRST_SEASON, LAST_SEASON + 1))

MATCHES_PER_SEASON = 306
MATCHES_PER_TEAM = 34
N_SIMS = 10_000
