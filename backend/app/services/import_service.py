"""Import workflow (Fig. 3.9): validate → standardise → insert → DQ checks → panels → scoring.

Everything happens inside the caller's transaction, so a failure at any step rolls the whole
import back and leaves no partial data (test case TC-15).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from .anomaly_service import rebuild_panels, score_panels
from .dbutil import copy_rows, frame_rows
from .dq_service import rejection_issues, run_dq, save_issues
from .ingestion import COLUMNS, ParseResult, Rejection

log = logging.getLogger(__name__)

ORDER = ["patients", "encounters", "observations", "medications", "conditions", "notes"]
TABLE_OF = {"patients": "patients", "encounters": "encounters", "observations": "lab_results",
            "medications": "medications", "conditions": "conditions", "notes": "clinical_notes"}


@dataclass
class ImportSummary:
    import_id: int
    filename: str
    rows_total: int = 0
    rows_accepted: int = 0
    rows_converted: int = 0
    rows_rejected: int = 0
    dq_issues: int = 0
    panels_scored: int = 0
    chunks_indexed: int = 0
    by_entity: dict = field(default_factory=dict)
    rejections: list[dict] = field(default_factory=list)


def _existing_ids(db: Session, table: str, ids: set[str]) -> set[str]:
    if not ids:
        return set()
    rows = db.execute(text(f"SELECT id::text FROM {table} WHERE id = ANY(CAST(:ids AS uuid[]))"),
                      {"ids": "{" + ",".join(ids) + "}"}).fetchall()
    return {r[0] for r in rows}


def _drop_unknown_patients(db: Session, res: ParseResult, batch_patients: set[str]) -> None:
    df = res.frame
    if df.empty or "patient_id" not in df:
        return
    ids = set(df["patient_id"].dropna())
    known = batch_patients | _existing_ids(db, "patients", ids - batch_patients)
    bad = ~df["patient_id"].isin(known)
    for pos in df.index[bad]:
        res.rejections.append(Rejection(int(pos), "COMP-00", f"Unknown patient {df.at[pos, 'patient_id']}"))
    res.frame = df[~bad].reset_index(drop=True)


def _null_unknown_encounters(db: Session, df: pd.DataFrame, batch_encounters: set[str]) -> pd.DataFrame:
    if df.empty or "encounter_id" not in df:
        return df
    ids = set(df["encounter_id"].dropna())
    known = batch_encounters | _existing_ids(db, "encounters", ids - batch_encounters)
    df = df.copy()
    df.loc[~df["encounter_id"].isin(known), "encounter_id"] = None
    return df


def import_results(db: Session, results: dict[str, ParseResult], filename: str, user_id: int | None,
                   llm=None, score: bool = True, run_checks: bool = True) -> ImportSummary:
    imp_id = db.execute(text("INSERT INTO imports (filename, file_type, user_id) VALUES (:f, :t, :u) RETURNING id"),
                        {"f": filename, "t": ",".join(k for k in ORDER if k in results), "u": user_id}).scalar_one()
    summary = ImportSummary(imp_id, filename)
    batch_patients: set[str] = set()
    batch_encounters: set[str] = set()
    touched: set[str] = set()

    for entity in ORDER:
        res = results.get(entity)
        if res is None:
            continue
        if entity != "patients":
            _drop_unknown_patients(db, res, batch_patients)
        df = res.frame
        table = TABLE_OF[entity]
        if entity == "patients":
            existing = _existing_ids(db, "patients", set(df["id"]))
            new = df[~df["id"].isin(existing)].drop_duplicates("id")
            copy_rows(db, "patients", COLUMNS["patients"], frame_rows(new, COLUMNS["patients"]))
            batch_patients |= set(df["id"])
            touched |= set(df["id"])
        elif entity == "encounters":
            existing = _existing_ids(db, "encounters", set(df["id"]))
            new = df[~df["id"].isin(existing)].drop_duplicates("id")
            copy_rows(db, "encounters", COLUMNS["encounters"], frame_rows(new, COLUMNS["encounters"]))
            batch_encounters |= set(df["id"])
            touched |= set(df["patient_id"])
        else:
            df = _null_unknown_encounters(db, df, batch_encounters)
            cols = COLUMNS[entity]
            copy_rows(db, table, cols, frame_rows(df, cols))
            touched |= set(df["patient_id"])
        summary.by_entity[entity] = {"total": res.rows_total, "accepted": len(res.frame),
                                     "rejected": res.rows_rejected, "converted": res.converted}
        summary.rows_total += res.rows_total
        summary.rows_accepted += len(res.frame)
        summary.rows_rejected += res.rows_rejected
        summary.rows_converted += res.converted
        summary.rejections += [dict(r.as_dict(), entity=entity, line=r.row + 2) for r in res.rejections]
        if res.rejections:
            summary.dq_issues += save_issues(db, rejection_issues(imp_id, f"{filename}[{entity}]", res.rejections),
                                             imp_id)

    rebuild_panels(db, touched)
    if run_checks:
        summary.dq_issues += run_dq(db, touched, imp_id)
    if score:
        summary.panels_scored = score_panels(db, touched)
    if llm is not None and "notes" in results:
        from .retriever import index_notes
        summary.chunks_indexed = index_notes(db, llm, touched)

    db.execute(text("""UPDATE imports SET rows_total=:t, rows_accepted=:a, rows_converted=:c, rows_rejected=:r,
                       dq_issues=:d, panels_scored=:s, rejection_report=CAST(:rep AS JSONB) WHERE id=:id"""),
               {"t": summary.rows_total, "a": summary.rows_accepted, "c": summary.rows_converted,
                "r": summary.rows_rejected, "d": summary.dq_issues, "s": summary.panels_scored,
                "rep": json.dumps(summary.rejections[:1000], default=str), "id": imp_id})
    return summary
