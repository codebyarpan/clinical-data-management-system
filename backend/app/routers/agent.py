from __future__ import annotations

import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import DM_CL, CurrentUser
from ..services.agent import ClinicalAgent
from ..services.llm import get_llm

router = APIRouter(prefix="/agent", tags=["agent"])


class AskRequest(BaseModel):
    patient_id: str
    question: str = Field(min_length=2, max_length=1000)


class AskResponse(BaseModel):
    answer: str
    sources: list[dict]
    route: str
    tool: str | None = None
    retrieval: dict | None = None
    elapsed_ms: int


@router.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    try:
        pid = str(uuid.UUID(req.patient_id))
    except ValueError:
        raise HTTPException(404, "Patient not found")
    if db.execute(text("SELECT 1 FROM patients WHERE id = CAST(:p AS uuid)"), {"p": pid}).first() is None:
        raise HTTPException(404, "Patient not found")
    t0 = time.perf_counter()
    ans = ClinicalAgent(get_llm()).answer(db, pid, req.question)
    ms = int((time.perf_counter() - t0) * 1000)
    audit(db, user.id, "agent.ask", patient_id=pid, question=req.question, route=ans.route, tool=ans.tool,
          sources=[s.get("label") or s.get("chunk_id") for s in ans.sources], elapsed_ms=ms)
    return AskResponse(answer=ans.answer, sources=ans.sources, route=ans.route, tool=ans.tool,
                       retrieval=ans.retrieval, elapsed_ms=ms)
