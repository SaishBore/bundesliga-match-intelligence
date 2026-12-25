"""Run log: every pipeline step writes one row to etl_run_log, with retries."""
import time

from sqlalchemy import text


class PipelineStop(Exception):
    """Raised on purpose to stop the pipeline (for example a failed ERROR rule).

    It is never retried.
    """


def run_step(engine, name, func, retries=3, backoff=5):
    """Run func(run_id) with logging and retries. Returns (run_id, result dict)."""
    with engine.begin() as conn:
        run_id = conn.execute(
            text("INSERT INTO etl_run_log (pipeline_step, status) "
                 "VALUES (:n, 'RUNNING') RETURNING run_id"), {"n": name}
        ).scalar_one()
    print(f"[{name}] started (run_id={run_id})")

    last_error = None
    for attempt in range(1, retries + 1):
        try:
            result = func(run_id) or {}
            _finish(engine, run_id, "SUCCESS", result, None)
            print(f"[{name}] OK {result}")
            return run_id, result
        except PipelineStop as stop:
            _finish(engine, run_id, "FAILED", {}, str(stop))
            print(f"[{name}] STOPPED: {stop}")
            raise
        except Exception as error:  # noqa: BLE001 - we log everything
            last_error = f"attempt {attempt}/{retries}: {error}"
            print(f"[{name}] {last_error}")
            if attempt < retries:
                time.sleep(backoff * attempt)
    _finish(engine, run_id, "FAILED", {}, last_error)
    raise RuntimeError(f"Step {name} failed: {last_error}")


def _finish(engine, run_id, status, result, error):
    with engine.begin() as conn:
        conn.execute(
            text("""UPDATE etl_run_log
                    SET finished_at = now(), status = :s, rows_extracted = :re,
                        rows_loaded = :rl, watermark = :w, error_message = :e
                    WHERE run_id = :id"""),
            {"s": status, "re": result.get("rows_extracted"),
             "rl": result.get("rows_loaded"), "w": result.get("watermark"),
             "e": error, "id": run_id},
        )
