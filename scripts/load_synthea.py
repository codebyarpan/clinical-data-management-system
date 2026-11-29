"""Load a Synthea CSV export (+ generated notes) into PostgreSQL through the normal import service.

Usage: python scripts/load_synthea.py --csv data/synthea_main/csv [--no-index]
Runs the same pipeline as the dashboard upload: standardise → insert → DQ checks → panels → scoring,
then embeds the notes with nomic-embed-text (needs Ollama running).
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

import pandas as pd

from _common import ROOT  # noqa: F401
from app.db import SessionLocal
from app.services.import_service import import_results
from app.services.ingestion import standardise
from app.services.llm import get_llm
from app.services.retriever import index_notes

FILES = ["patients", "encounters", "observations", "medications", "conditions", "notes"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/synthea_main/csv")
    ap.add_argument("--no-index", action="store_true", help="skip note embedding")
    ap.add_argument("--index-only", action="store_true", help="only embed notes that are not indexed yet")
    args = ap.parse_args()
    d = Path(args.csv)
    if not args.index_only:
        load(d)
    if not args.no_index:
        index_all()


def load(d: Path) -> None:

    results = {}
    for name in FILES:
        path = d / f"{name}.csv"
        if not path.exists():
            print(f"  (skipping {name}: {path} not found)")
            continue
        t = time.time()
        df = pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""])
        res = standardise(df, name)
        results[name] = res
        print(f"  parsed {name:13s} {res.rows_total:>9,} rows → {res.rows_accepted:>9,} accepted, "
              f"{res.rows_rejected:,} rejected, {res.converted:,} converted ({time.time() - t:.0f}s)")

    t = time.time()
    with SessionLocal() as db:
        s = import_results(db, results, f"synthea:{d}", user_id=None)
        db.commit()
    print(f"Imported in {time.time() - t:.0f}s: {s.rows_accepted:,} rows, {s.dq_issues:,} data-quality issues, "
          f"{s.panels_scored:,} panels scored")


def index_all() -> None:
    llm = get_llm()
    if not llm.health().get("embed_ready"):
        print("Ollama / nomic-embed-text not available — run `ollama pull nomic-embed-text`, then `make index`.")
        return
    total, t = 0, time.time()
    while True:
        with SessionLocal() as db:
            n = _index_some(db, llm)
            db.commit()
        if n == 0:
            break
        total += n
        print(f"  embedded {total:,} note chunks ({time.time() - t:.0f}s)")
    print("Note indexing complete.")


def _index_some(db, llm, notes_per_round: int = 2000) -> int:
    """Index in rounds so progress is committed and visible."""
    from sqlalchemy import text
    ids = [r[0] for r in db.execute(text("""SELECT n.patient_id::text FROM clinical_notes n
            WHERE NOT EXISTS (SELECT 1 FROM note_chunks c WHERE c.note_id = n.id)
            GROUP BY n.patient_id LIMIT :k"""), {"k": max(1, notes_per_round // 8)}).fetchall()]
    if not ids:
        return 0
    return index_notes(db, llm, ids, batch=64)


if __name__ == "__main__":
    main()
