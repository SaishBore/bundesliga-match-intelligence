"""Extract: call OpenLigaDB politely and cache every response in data/raw/."""
import json
import time

import requests

from src.config import (BASE_URL, LEAGUES, MATCHES_PER_SEASON, RAW_DIR, SEASONS)


def get_json(path, retries=5, wait=5):
    """GET one endpoint. Retries on errors, always sleeps 1 s after the call."""
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(f"{BASE_URL}/{path}", timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as error:
            print(f"  attempt {attempt}/{retries} failed for {path}: {error}")
            if attempt == retries:
                raise
            time.sleep(wait * attempt)
        finally:
            time.sleep(1)  # API etiquette: 1 second between calls


def match_file(league, season):
    return RAW_DIR / f"{league}_{season}.json"


def table_file(league, season):
    return RAW_DIR / f"table_{league}_{season}.json"


def season_is_complete(matches):
    """A season is complete only with exactly 306 matches, all finished."""
    return (len(matches) == MATCHES_PER_SEASON
            and all(m.get("matchIsFinished") for m in matches))


def extract(mode="incremental", refresh=False, seasons=None):
    """Fetch missing raw files.

    full         : fetch only files that do not exist yet (rebuilds from raw otherwise)
    incremental  : additionally re-fetch seasons that are not complete yet
    refresh=True : re-fetch everything (32 + 32 calls)
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    seasons = seasons or SEASONS
    calls, failures, incomplete = 0, [], []
    for league in LEAGUES:
        for season in seasons:
            target = match_file(league, season)
            need = refresh or not target.exists()
            if not need and mode == "incremental":
                need = not season_is_complete(json.loads(target.read_text("utf-8")))
            if need:
                try:
                    data = get_json(f"getmatchdata/{league}/{season}")
                    calls += 1
                    target.write_text(json.dumps(data), encoding="utf-8")
                    # the official table must be refreshed whenever matches change
                    tbl = get_json(f"getbltable/{league}/{season}")
                    calls += 1
                    table_file(league, season).write_text(json.dumps(tbl), encoding="utf-8")
                except Exception as error:  # noqa: BLE001
                    failures.append(f"{league}_{season}: {error}")
                    continue
            elif not table_file(league, season).exists():
                try:
                    tbl = get_json(f"getbltable/{league}/{season}")
                    calls += 1
                    table_file(league, season).write_text(json.dumps(tbl), encoding="utf-8")
                except Exception as error:  # noqa: BLE001
                    failures.append(f"table {league}_{season}: {error}")
            if target.exists():
                data = json.loads(target.read_text("utf-8"))
                if not season_is_complete(data):
                    incomplete.append((league, season, len(data)))
    if incomplete:
        print("INCOMPLETE SEASONS (reported, not hidden):")
        for league, season, n in incomplete:
            print(f"  {league} {season}: {n} matches")
    if failures:
        raise RuntimeError("Fetch failures: " + "; ".join(failures))
    return {"rows_extracted": calls, "incomplete": incomplete}
