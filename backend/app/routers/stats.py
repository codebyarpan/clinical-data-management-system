"""Aggregated statistics. Contains no direct identifiers, so every role (incl. researcher) may use it."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..constants import FEATURES, PRETTY_NAME
from ..db import get_db
from ..deps import ANY_ROLE, CurrentUser
from ..services.llm import get_llm

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/overview")
def overview(db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_ROLE)):
    c = db.execute(text("""SELECT
        (SELECT count(*) FROM patients) AS patients,
        (SELECT count(*) FROM lab_panels WHERE is_complete) AS complete_panels,
        (SELECT count(*) FROM lab_panels) AS all_panels,
        (SELECT count(*) FROM dq_issues WHERE status = 'open') AS open_issues,
        (SELECT count(*) FROM dq_issues WHERE status = 'open' AND severity = 'high') AS open_high,
        (SELECT count(*) FROM anomaly_flags WHERE model = 'autoencoder' AND flagged AND review_status = 'open') AS open_flags,
        (SELECT count(*) FROM anomaly_flags f WHERE model = 'autoencoder' AND flagged AND review_status = 'open'
             AND created_at < now() - interval '7 days') AS stale_flags,
        (SELECT count(*) FROM clinical_notes) AS notes,
        (SELECT count(*) FROM note_chunks WHERE embedding IS NOT NULL) AS indexed_chunks""")).mappings().first()
    by_cat = db.execute(text("""SELECT category, count(*) FROM dq_issues WHERE status = 'open'
                                GROUP BY category""")).fetchall()
    per_month = db.execute(text("""SELECT to_char(date_trunc('month', lp.panel_time), 'YYYY-MM') AS month, count(*)
        FROM anomaly_flags f JOIN lab_panels lp ON lp.id = f.panel_id
        WHERE f.model = 'autoencoder' AND f.flagged
        GROUP BY 1 ORDER BY 1 DESC LIMIT 12""")).fetchall()
    imports = db.execute(text("""SELECT i.id, i.filename, i.rows_total, i.rows_accepted, i.rows_converted,
                                        i.rows_rejected, i.created_at, u.username
                                 FROM imports i LEFT JOIN users u ON u.id = i.user_id
                                 ORDER BY i.id DESC LIMIT 5""")).mappings().all()
    cats = {k: 0 for k in ("conformance", "completeness", "plausibility", "duplicate")}
    cats.update({k: v for k, v in by_cat})
    return {"counts": dict(c), "dq_by_category": cats,
            "flags_per_month": [{"month": m, "count": n} for m, n in reversed(per_month)],
            "recent_imports": [dict(r) for r in imports] if user.role in ("admin", "data_manager") else []}


@router.get("/research")
def research(db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_ROLE)):
    """De-identified aggregates for researchers: age bands, gender split, analyte distributions."""
    demo = db.execute(text("""SELECT gender, width_bucket(date_part('year', age(coalesce(death_date, now()::date),
                                     birth_date)), 0, 100, 10) AS band, count(*)
                              FROM patients WHERE birth_date IS NOT NULL GROUP BY 1, 2 ORDER BY 2""")).fetchall()
    analytes = db.execute(text(f"""SELECT loinc_code, count(*), avg(value)::float, stddev(value)::float,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY value)::float
        FROM lab_results WHERE loinc_code IN ({",".join(f"'{c}'" for c in FEATURES)}) AND value IS NOT NULL
        GROUP BY loinc_code""")).fetchall()
    bands: dict[str, dict] = {}
    for g, b, n in demo:
        label = f"{(b - 1) * 10}–{b * 10 - 1}" if b and b <= 10 else "100+"
        if n < 5:  # small-cell suppression
            n = "<5"
        bands.setdefault(label, {})[g or "?"] = n
    return {"age_gender": bands,
            "analytes": [{"analyte": PRETTY_NAME[FEATURES[r[0]]], "n": r[1], "mean": round(r[2], 2),
                          "sd": round(r[3] or 0, 2), "median": round(r[4], 2)} for r in analytes]}


@router.get("/health")
def health(db: Session = Depends(get_db), user: CurrentUser = Depends(ANY_ROLE)):
    from ..services.anomaly_service import get_artifacts
    db.execute(text("SELECT 1"))
    art = get_artifacts()
    return {"database": "ok", "ollama": get_llm().health(),
            "anomaly_model": {"loaded": art is not None, "version": art.version if art else None}}
