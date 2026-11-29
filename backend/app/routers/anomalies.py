from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..constants import FEATURES, PRETTY_NAME
from ..db import get_db
from ..deps import DM, DM_CL, CurrentUser
from ..services.anomaly_service import get_artifacts, score_panels
from ..services.tools import fmt

router = APIRouter(prefix="/anomalies", tags=["anomalies"])


@router.get("")
def list_flags(status: str | None = "open", limit: int = Query(50, le=500), offset: int = 0,
               db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    params = {"st": None if status in (None, "all") else status, "lim": limit, "off": offset}
    base = """FROM anomaly_flags f JOIN lab_panels lp ON lp.id = f.panel_id JOIN patients p ON p.id = lp.patient_id
              WHERE f.model = 'autoencoder' AND f.flagged AND (CAST(:st AS text) IS NULL OR f.review_status = :st)"""
    total = db.execute(text(f"SELECT count(*) {base}"), params).scalar_one()
    rows = db.execute(text(f"""SELECT f.id, f.panel_id, lp.panel_time, f.score_max, f.score_avg, f.top_feature,
                                      f.review_status, p.id::text AS patient_id,
                                      p.first_name || ' ' || p.last_name AS patient_name
                               {base} ORDER BY f.score_max DESC LIMIT :lim OFFSET :off"""), params).mappings().all()
    return {"total": total, "items": [dict(r, top_analyte=PRETTY_NAME.get(r["top_feature"])) for r in rows]}


@router.get("/{flag_id}")
def flag_detail(flag_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(DM_CL)):
    f = db.execute(text("""SELECT f.*, lp.panel_time, lp.patient_id::text AS patient_id,
                                  p.first_name || ' ' || p.last_name AS patient_name,
                                  (SELECT flagged FROM anomaly_flags i WHERE i.panel_id = f.panel_id
                                     AND i.model = 'iforest') AS iforest_flagged
                           FROM anomaly_flags f JOIN lab_panels lp ON lp.id = f.panel_id
                           JOIN patients p ON p.id = lp.patient_id WHERE f.id = :i"""), {"i": flag_id}).mappings().first()
    if f is None:
        raise HTTPException(404, "Flag not found")
    panels = db.execute(text("""SELECT id, panel_time FROM lab_panels
                                WHERE patient_id = CAST(:p AS uuid) AND is_complete AND panel_time <= :t
                                ORDER BY panel_time DESC LIMIT 4"""),
                        {"p": f["patient_id"], "t": f["panel_time"]}).fetchall()
    ids = [r.id for r in panels]
    vals = db.execute(text("""SELECT panel_id, loinc_code, value::float AS value, unit FROM lab_results
                              WHERE panel_id = ANY(:ids)"""), {"ids": ids}).fetchall()
    by_panel = {pid: {} for pid in ids}
    for v in vals:
        by_panel[v.panel_id][v.loinc_code] = (v.value, v.unit)
    rows = []
    for code, feat in FEATURES.items():
        unit = next((by_panel[p][code][1] for p in ids if code in by_panel[p]), "")
        rows.append({"analyte": PRETTY_NAME[feat], "feature": feat, "unit": unit,
                     "values": [fmt(by_panel[p].get(code, (None,))[0]) for p in ids],
                     "is_top": feat == f["top_feature"]})
    art = get_artifacts()
    return {"flag": dict(f), "panel_dates": [str(r.panel_time)[:10] for r in panels], "rows": rows,
            "model_version": art.version if art else None}


class FlagReview(BaseModel):
    review_status: Literal["open", "confirmed_error", "genuine_abnormal", "dismissed"]
    comment: str | None = None


@router.patch("/{flag_id}")
def review(flag_id: int, body: FlagReview, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    r = db.execute(text("""UPDATE anomaly_flags SET review_status = :s, comment = coalesce(:c, comment),
                           reviewer_id = :u WHERE id = :i RETURNING id"""),
                   {"s": body.review_status, "c": body.comment, "u": user.id, "i": flag_id}).first()
    if r is None:
        raise HTTPException(404, "Flag not found")
    audit(db, user.id, "anomaly.review", flag_id=flag_id, status=body.review_status, comment=body.comment)
    return {"id": flag_id, "review_status": body.review_status}


@router.post("/rescore")
def rescore(db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    get_artifacts.cache_clear()
    n = score_panels(db)
    audit(db, user.id, "anomaly.rescore", panels=n)
    return {"panels_scored": n}
