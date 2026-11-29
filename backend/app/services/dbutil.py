"""Small database helpers shared by the services."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session


def copy_rows(db: Session, table: str, columns: Sequence[str], rows: Iterable[Sequence]) -> int:
    """Fast bulk insert with PostgreSQL COPY (psycopg 3). Runs inside the session's transaction."""
    conn = db.connection().connection.driver_connection  # psycopg.Connection
    n = 0
    with conn.cursor() as cur:
        with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as cp:
            for row in rows:
                cp.write_row(row)
                n += 1
    return n


def frame_rows(df: pd.DataFrame, columns: Sequence[str]):
    for rec in df[list(columns)].itertuples(index=False, name=None):
        yield tuple(None if (v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT) else v
                    for v in rec)


def read_frame(db: Session, sql: str, **params) -> pd.DataFrame:
    res = db.execute(text(sql), params)
    return pd.DataFrame(res.fetchall(), columns=list(res.keys()))


def pid_param(patient_ids: Iterable[str] | None):
    """Value for the CAST(:pids AS uuid[]) filters used in SQL (None = all patients)."""
    if patient_ids is None:
        return None
    ids = sorted({str(p) for p in patient_ids})
    return "{" + ",".join(ids) + "}"
