from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..constants import FEATURES
from ..db import get_db
from ..deps import DM_CL, CurrentUser
from ..services.intents import ANALYTE_NAME
from ..services.tools import fmt

router = APIRouter(prefix="/patients", tags=["patients"])


def _uuid_or_404(pid: str) -> str:
    import uuid
    try:
        return str(uuid.UUID(pid))
    except ValueError:
        raise HTTPException(404, "Patient not found")


@router.get("")
def list_patients(search: str | None = None, limit: int = Query(50, le=200), offset: int = 0,
                  db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    params = {"s": f"%{search.lower()}%" if search else None, "lim": limit, "off": offset}
    where = """WHERE (CAST(:s AS text) IS NULL OR lower(p.first_name || ' ' || p.last_name) LIKE :s
                      OR p.id::text LIKE :s)"""
    total = db.execute(text(f"SELECT count(*) FROM patients p {where}"), params).scalar_one()
    rows = db.execute(text(f"""
        SELECT p.id::text, p.first_name, p.last_name, p.gender, p.birth_date, p.death_date,
          (SELECT count(*) FROM lab_panels lp WHERE lp.patient_id = p.id AND lp.is_complete) AS panels,
          (SELECT count(*) FROM dq_issues d WHERE d.patient_id = p.id AND d.status = 'open') AS open_issues,
          (SELECT count(*) FROM anomaly_flags f JOIN lab_panels lp ON lp.id = f.panel_id
             WHERE lp.patient_id = p.id AND f.model = 'autoencoder' AND f.flagged AND f.review_status = 'open')
             AS open_flags
        FROM patients p {where} ORDER BY p.last_name, p.first_name LIMIT :lim OFFSET :off"""), params).mappings().all()
    return {"total": total, "items": [dict(r) for r in rows]}


@router.get("/{patient_id}")
def get_patient(patient_id: str, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    pid = _uuid_or_404(patient_id)
    p = db.execute(text("SELECT id::text, first_name, last_name, gender, birth_date, death_date FROM patients "
                        "WHERE id = CAST(:p AS uuid)"), {"p": pid}).mappings().first()
    if p is None:
        raise HTTPException(404, "Patient not found")
    q = {"p": pid}
    conditions = db.execute(text("""SELECT id, description, start_date, stop_date FROM conditions
        WHERE patient_id = CAST(:p AS uuid) ORDER BY start_date DESC LIMIT 50"""), q).mappings().all()
    meds = db.execute(text("""SELECT id, description, start_date, stop_date FROM medications
        WHERE patient_id = CAST(:p AS uuid) ORDER BY start_date DESC NULLS LAST LIMIT 50"""), q).mappings().all()
    labs = db.execute(text("""SELECT id, loinc_code, description, value::float AS value, unit, observed_at, panel_id
        FROM lab_results WHERE patient_id = CAST(:p AS uuid) ORDER BY observed_at DESC, loinc_code LIMIT 200"""),
        q).mappings().all()
    encounters = db.execute(text("""SELECT id::text, encounter_class, description, start_time FROM encounters
        WHERE patient_id = CAST(:p AS uuid) ORDER BY start_time DESC LIMIT 30"""), q).mappings().all()
    notes = db.execute(text("""SELECT id, note_type, note_date, left(body, 220) AS preview FROM clinical_notes
        WHERE patient_id = CAST(:p AS uuid) ORDER BY note_date DESC, id DESC LIMIT 50"""), q).mappings().all()
    flags = db.execute(text("""SELECT f.id, f.panel_id, p.panel_time, f.score_max, f.top_feature, f.review_status
        FROM anomaly_flags f JOIN lab_panels p ON p.id = f.panel_id
        WHERE p.patient_id = CAST(:p AS uuid) AND f.model = 'autoencoder' AND f.flagged
        ORDER BY p.panel_time DESC"""), q).mappings().all()
    issues = db.execute(text("""SELECT id, rule_id, category, severity, detail, status FROM dq_issues
        WHERE patient_id = CAST(:p AS uuid) ORDER BY created_at DESC LIMIT 50"""), q).mappings().all()
    return {
        "patient": dict(p),
        "conditions": [dict(r) for r in conditions],
        "medications": [dict(r) for r in meds],
        "labs": [dict(r, analyte=ANALYTE_NAME.get(r["loinc_code"], r["description"]), display=fmt(r["value"]),
                      is_feature=r["loinc_code"] in FEATURES) for r in labs],
        "encounters": [dict(r) for r in encounters],
        "notes": [dict(r) for r in notes],
        "anomaly_flags": [dict(r) for r in flags],
        "dq_issues": [dict(r) for r in issues],
    }


@router.get("/{patient_id}/notes/{note_id}")
def get_note(patient_id: str, note_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    pid = _uuid_or_404(patient_id)
    n = db.execute(text("""SELECT id, note_type, note_date, author, body FROM clinical_notes
                           WHERE id = :n AND patient_id = CAST(:p AS uuid)"""), {"n": note_id, "p": pid}).mappings().first()
    if n is None:
        raise HTTPException(404, "Note not found")
    return dict(n)
