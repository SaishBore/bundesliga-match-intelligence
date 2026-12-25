"""Database helpers: engine, SQL file runner, and the upsert helper."""
import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from sqlalchemy import MetaData, Table, create_engine
from sqlalchemy.dialects.postgresql import insert as pg_insert

from src.config import DATABASE_URL


@lru_cache(maxsize=1)
def get_engine():
    """Return one shared SQLAlchemy engine."""
    return create_engine(DATABASE_URL, pool_pre_ping=True)


def run_sql_file(engine, path):
    """Execute a whole .sql file (used for schema and indexes)."""
    with engine.begin() as conn:
        conn.exec_driver_sql(Path(path).read_text(encoding="utf-8"))


def to_native(value):
    """Convert numpy / NaN values to plain Python so psycopg2 can store them."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def upsert(engine, table, records, key_cols, conn=None, chunk=1000):
    """INSERT ... ON CONFLICT upsert of a list of dicts. Returns rows sent.

    Duplicate keys inside `records` are collapsed (last one wins), because
    PostgreSQL cannot update the same row twice in one statement.
    """
    if not records:
        return 0
    deduped = {}
    for rec in records:
        clean = {k: to_native(v) for k, v in rec.items()}
        deduped[tuple(clean[k] for k in key_cols)] = clean
    rows = list(deduped.values())
    update_cols = [c for c in rows[0] if c not in key_cols]

    def _run(connection):
        tbl = Table(table, MetaData(), autoload_with=connection)
        for i in range(0, len(rows), chunk):
            stmt = pg_insert(tbl).values(rows[i:i + chunk])
            if update_cols:
                stmt = stmt.on_conflict_do_update(
                    index_elements=key_cols,
                    set_={c: stmt.excluded[c] for c in update_cols},
                )
            else:
                stmt = stmt.on_conflict_do_nothing(index_elements=key_cols)
            connection.execute(stmt)

    if conn is not None:
        _run(conn)
    else:
        with engine.begin() as own:
            _run(own)
    return len(rows)
