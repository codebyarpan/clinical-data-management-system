"""Runs the data-quality rules against stored records and saves new issues."""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session

from .dbutil import pid_param, read_frame
from .dq_rules import CATEGORY_OF, SEVERITY_OF, Issue, run_rules
from .ingestion import Rejection

PATIENTS_SQL = "SELECT id::text AS id, first_name, last_name, birth_date, death_date, gender FROM patients"
ENC_SQL = """SELECT id::text AS id, patient_id::text AS patient_id, encounter_class, start_time
             FROM encounters WHERE (CAST(:pids AS uuid[]) IS NULL OR patient_id = ANY(CAST(:pids AS uuid[])))"""
LAB_SQL = """SELECT id, patient_id::text AS patient_id, encounter_id::text AS encounter_id, panel_id,
                    loinc_code, value::float AS value, unit, observed_at
             FROM lab_results WHERE (CAST(:pids AS uuid[]) IS NULL OR patient_id = ANY(CAST(:pids AS uuid[])))"""
MED_SQL = """SELECT id, patient_id::text AS patient_id, code, description, start_date, stop_date
             FROM medications WHERE (CAST(:pids AS uuid[]) IS NULL OR patient_id = ANY(CAST(:pids AS uuid[])))"""


def load_dataset(db: Session, patient_ids: Iterable[str] | None = None):
    p = pid_param(patient_ids)
    return {
        "patients": read_frame(db, PATIENTS_SQL),  # all patients: needed for duplicate detection
        "encounters": read_frame(db, ENC_SQL, pids=p),
        "lab_results": read_frame(db, LAB_SQL, pids=p),
        "medications": read_frame(db, MED_SQL, pids=p),
    }


def _existing_keys(db: Session) -> set[tuple[str, str, str]]:
    rows = db.execute(text("SELECT rule_id, table_name, record_id FROM dq_issues")).fetchall()
    return {tuple(r) for r in rows}


def save_issues(db: Session, issues: list[Issue], import_id: int | None = None) -> int:
    existing = _existing_keys(db)
    new = []
    for i in issues:
        key = (i.rule_id, i.table_name, i.record_id)
        if key in existing:
            continue
        existing.add(key)
        new.append({"rule_id": i.rule_id, "category": i.category, "severity": i.severity,
                    "table_name": i.table_name, "record_id": i.record_id, "patient_id": i.patient_id,
                    "detail": i.detail[:2000], "import_id": import_id})
    if new:
        db.execute(text("""INSERT INTO dq_issues (rule_id, category, severity, table_name, record_id,
                                                  patient_id, detail, import_id)
                           VALUES (:rule_id, :category, :severity, :table_name, :record_id,
                                   CAST(:patient_id AS uuid), :detail, :import_id)"""), new)
    return len(new)


def run_dq(db: Session, patient_ids: Iterable[str] | None = None, import_id: int | None = None) -> int:
    ds = load_dataset(db, patient_ids)
    issues = run_rules(ds)
    if patient_ids is not None:
        keep = {str(p) for p in patient_ids}
        issues = [i for i in issues if i.patient_id is None or i.patient_id in keep]
    return save_issues(db, issues, import_id)


def rejection_issues(import_id: int, filename: str, rejections: list[Rejection]) -> list[Issue]:
    return [Issue(r.rule_id, CATEGORY_OF.get(r.rule_id, "conformance"), SEVERITY_OF.get(r.rule_id, "medium"),
                  "import", f"import:{import_id}:{filename}:row:{r.row + 2}", None,
                  f"Row {r.row + 2} rejected: {r.reason}")
            for r in rejections]
