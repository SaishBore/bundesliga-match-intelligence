"""One-command pipeline:  python -m src.pipeline --mode full|incremental

Order: schema (unlogged, creates the log table) -> extract -> load -> table validation -> core DQ (ERROR stops here)
-> Elo + backtest -> simulations -> mart DQ.
Orchestration is a plain Python runner with retries (src/runlog.py), logged to etl_run_log.
"""
import argparse
import sys

from src.config import SQL_DIR
from src.db import get_engine, run_sql_file
from src.extract.fetch import extract
from src.load.loader import load_raw, load_table_validation
from src.model.fit import fit_and_store
from src.model.simulate import latest_finished_matchday, simulate_all_matchdays
from src.quality.rules import run_rules
from src.runlog import PipelineStop, run_step
from sqlalchemy import text


def build_parser():
    ap = argparse.ArgumentParser(description="Bundesliga Match Intelligence pipeline")
    ap.add_argument("--mode", choices=["full", "incremental"], default="incremental")
    ap.add_argument("--refresh-raw", action="store_true",
                    help="re-download every raw file (64 API calls)")
    ap.add_argument("--no-api", action="store_true",
                    help="never call the API; rebuild purely from data/raw")
    ap.add_argument("--sim-league", default="bl1")
    ap.add_argument("--sims", type=int, default=10_000)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    engine = get_engine()

    # The schema must exist before etl_run_log can be written to, so it runs first.
    run_sql_file(engine, SQL_DIR / "01_schema.sql")
    run_sql_file(engine, SQL_DIR / "02_indexes.sql")

    def do_extract(_run_id):
        if args.no_api:
            return {"rows_extracted": 0}
        return extract(args.mode, refresh=args.refresh_raw)

    def do_load(_run_id):
        return load_raw(engine, args.mode)

    def dq_core(run_id):
        failed = run_rules(engine, "core", run_id)
        if failed:
            raise PipelineStop("ERROR rules failed, marts NOT refreshed: " + ", ".join(failed))

    def do_validation(_run_id):
        return load_table_validation(engine)

    def do_elo(_run_id):
        with engine.connect() as conn:
            has_params = conn.execute(text("SELECT COUNT(*) FROM model_params")).scalar() > 0
        return fit_and_store(engine, refit=(args.mode == "full" or not has_params))

    def do_sim(_run_id):
        with engine.connect() as conn:
            season = conn.execute(text(
                "SELECT MAX(season_start_year) FROM fact_match WHERE league_shortcut = :l"),
                {"l": args.sim_league}).scalar()
        runs = simulate_all_matchdays(engine, args.sim_league, season, args.sims)
        print(f"  simulated {args.sim_league} {season}, latest matchday "
              f"{latest_finished_matchday(engine, args.sim_league, season)}")
        return {"rows_loaded": runs}

    def dq_mart(run_id):
        failed = run_rules(engine, "mart", run_id)
        if failed:
            raise PipelineStop("Mart ERROR rules failed: " + ", ".join(failed))

    steps = [("extract", do_extract), ("load", do_load),
             ("table_validation", do_validation), ("dq_core", dq_core),
             ("elo_and_backtest", do_elo), ("simulations", do_sim), ("dq_mart", dq_mart)]
    try:
        for name, func in steps:
            run_step(engine, name, func, retries=3, backoff=5)
    except PipelineStop:
        print("Pipeline stopped by a failed ERROR rule. See dq_results.")
        return 1
    except Exception as error:  # noqa: BLE001
        print(f"Pipeline failed: {error}")
        return 1
    print("Pipeline finished OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
