from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..audit import audit
from ..db import get_db
from ..deps import DM, CurrentUser
from ..services.import_service import import_results
from ..services.ingestion import SchemaError, parse_fhir_bundle, read_csv_bytes, standardise
from ..services.llm import get_llm

router = APIRouter(prefix="/imports", tags=["imports"])

MAX_BYTES = 200 * 1024 * 1024


@router.post("")
def upload(files: list[UploadFile] = File(...), db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    # A plain `def` endpoint runs in FastAPI's thread pool. Parsing, COPY, DQ rules, scoring and note
    # embedding are all blocking, and inside `async def` they would stall every other request.
    results = {}
    names = []
    for f in files:
        data = f.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, f"{f.filename} is larger than 200 MB")
        names.append(f.filename or "upload")
        try:
            if (f.filename or "").lower().endswith(".json"):
                for entity, frame in parse_fhir_bundle(data).items():
                    results[entity] = standardise(frame, entity)
            else:
                res = standardise(read_csv_bytes(data), filename=f.filename)
                if res.entity in results:
                    raise SchemaError(f"Two files contain {res.entity}; upload them separately")
                results[res.entity] = res
        except SchemaError as e:
            raise HTTPException(400, f"{f.filename}: {e}")
        except UnicodeDecodeError:
            raise HTTPException(400, f"{f.filename}: file is not UTF-8 text")
    summary = import_results(db, results, ", ".join(names), user.id, llm=get_llm())
    audit(db, user.id, "import.create", import_id=summary.import_id, files=names,
          accepted=summary.rows_accepted, rejected=summary.rows_rejected)
    out = asdict(summary)
    out["rejections"] = out["rejections"][:200]
    return out


@router.get("")
def list_imports(limit: int = 20, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    rows = db.execute(text("""SELECT i.id, i.filename, i.file_type, i.rows_total, i.rows_accepted, i.rows_converted,
                                     i.rows_rejected, i.dq_issues, i.panels_scored, i.created_at, u.username
                              FROM imports i LEFT JOIN users u ON u.id = i.user_id
                              ORDER BY i.id DESC LIMIT :l"""), {"l": limit}).mappings().all()
    return [dict(r) for r in rows]


@router.get("/{import_id}")
def get_import(import_id: int, db: Session = Depends(get_db), user: CurrentUser = Depends(DM)):
    r = db.execute(text("SELECT * FROM imports WHERE id = :i"), {"i": import_id}).mappings().first()
    if r is None:
        raise HTTPException(404, "Import not found")
    return dict(r)
