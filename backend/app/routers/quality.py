from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import DM, CurrentUser
from ..services.dq_rules import rule_catalogue
from ..services.dq_service import run_dq

router = APIRouter(prefix="/quality", tags=["quality"])


@router.get("/rules")
def rules(user: CurrentUser = Depends(DM)):
    return rule_catalogue()


@router.get("/issues")
def list_issues(category: str | None = None, severity: str | None = None, status: str | None = "open",
                rule_id: str | None = None, search: str | None = None,
                limit: int = Query(50, le=500), offset: int = 0,
                db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    params = {"c": category, "sev": severity, "st": status if status != "all" else None, "r": rule_id,
              "s": f"%{search.lower()}%" if search else None, "lim": limit, "off": offset}
    where = """WHERE (CAST(:c AS text) IS NULL OR d.category = :c)
                 AND (CAST(:sev AS text) IS NULL OR d.severity = :sev)
                 AND (CAST(:st AS text) IS NULL OR d.status = :st)
                 AND (CAST(:r AS text) IS NULL OR d.rule_id = :r)
                 AND (CAST(:s AS text) IS NULL OR lower(coalesce(p.first_name,'') || ' ' || coalesce(p.last_name,''))
                      LIKE :s OR lower(d.rule_id) LIKE :s OR lower(d.detail) LIKE :s)"""
    base = f"FROM dq_issues d LEFT JOIN patients p ON p.id = d.patient_id {where}"
    total = db.execute(text(f"SELECT count(*) {base}"), params).scalar_one()
    rows = db.execute(text(f"""SELECT d.id, d.rule_id, d.category, d.severity, d.table_name, d.record_id,
                                      d.patient_id::text AS patient_id, d.detail, d.status, d.comment, d.created_at,
                                      p.first_name || ' ' || p.last_name AS patient_name
                               {base} ORDER BY CASE d.severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                                        d.id DESC LIMIT :lim OFFSET :off"""), params).mappings().all()
    return {"total": total, "items": [dict(r) for r in rows]}


class IssueUpdate(BaseModel):
    status: Literal["open", "resolved", "dismissed"]
    comment: str | None = None


@router.patch("/issues/{issue_id}")
def update_issue(issue_id: int, body: IssueUpdate, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    r = db.execute(text("UPDATE dq_issues SET status = :s, comment = coalesce(:c, comment) WHERE id = :i RETURNING id"),
                   {"s": body.status, "c": body.comment, "i": issue_id}).first()
    if r is None:
        raise HTTPException(404, "Issue not found")
    audit(db, user.id, "dq.update", issue_id=issue_id, status=body.status, comment=body.comment)
    return {"id": issue_id, "status": body.status}


@router.post("/run")
def rerun(db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    n = run_dq(db)
    audit(db, user.id, "dq.run", new_issues=n)
    return {"new_issues": n}
