from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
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
    last_n: int = 3


class QualityRequest(BaseModel):
    patient_id: str | None = None
    narrative: bool = True


@router.post("/summary")
def summary(req: SummaryRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    out = reports.summarise_notes(db, get_llm(), req.patient_id, req.note_id, req.last_n)
    audit(db, user.id, "report.summary", patient_id=req.patient_id, note_id=req.note_id,
          sources=[s["label"] for s in out["sources"]])
    return out


@router.post("/quality")
def quality(req: QualityRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    out = reports.quality_report(db, get_llm() if req.narrative else None, req.patient_id)
    audit(db, user.id, "report.quality", patient_id=req.patient_id)
    return out
