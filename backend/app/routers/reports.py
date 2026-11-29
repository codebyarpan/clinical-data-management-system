from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import DM, DM_CL, CurrentUser
from ..services import reports
from ..services.llm import get_llm

router = APIRouter(prefix="/reports", tags=["reports"])


class SummaryRequest(BaseModel):
    patient_id: str
    note_id: int | None = None
    last_n: int = Field(3, ge=1, le=20)


class QualityRequest(BaseModel):
    patient_id: str | None = None
    narrative: bool = True


def _patient_or_404(db: Session, patient_id: str) -> str:
    try:
        pid = str(uuid.UUID(patient_id))
    except ValueError:
        raise HTTPException(404, "Patient not found")
    if db.execute(text("SELECT 1 FROM patients WHERE id = CAST(:p AS uuid)"), {"p": pid}).first() is None:
        raise HTTPException(404, "Patient not found")
    return pid


@router.post("/summary")
def summary(req: SummaryRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    pid = _patient_or_404(db, req.patient_id)
    out = reports.summarise_notes(db, get_llm(), pid, req.note_id, req.last_n)
    audit(db, user.id, "report.summary", patient_id=pid, note_id=req.note_id,
          sources=[s["label"] for s in out["sources"]])
    return out


@router.post("/quality")
def quality(req: QualityRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    pid = _patient_or_404(db, req.patient_id) if req.patient_id else None
    out = reports.quality_report(db, get_llm() if req.narrative else None, pid)
    audit(db, user.id, "report.quality", patient_id=pid)
    return out
