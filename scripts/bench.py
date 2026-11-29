"""Response-time measurements (Section 5.2.3, Table 5.6). Needs the API running (`make api`).

Usage: python scripts/bench.py --reps 50 --llm-reps 20
"""
from __future__ import annotations

import argparse
import statistics
import time

import httpx
import numpy as np
import pandas as pd
from sqlalchemy import text

from _common import ART, load_split, write_json
from app.db import SessionLocal
from app.ml.scoring import AnomalyArtifacts
from app.services import retriever
from app.services.import_service import import_results
from app.services.ingestion import standardise
from app.services.llm import get_llm

API = "http://localhost:8000/api/v1"


def timeit(fn, reps):
    out = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000)
    return out


def fmt_ms(v):
    return f"{v:.0f} ms" if v < 1000 else f"{v / 1000:.2f} s"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="datamanager")
    ap.add_argument("--password", default="ClinData@2026")
    ap.add_argument("--reps", type=int, default=50)
    ap.add_argument("--llm-reps", type=int, default=20)
    args = ap.parse_args()
    http = httpx.Client(timeout=300)
    login = lambda: http.post(f"{API}/auth/login", json={"username": args.user, "password": args.password})  # noqa
    tok = login().json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}
    with SessionLocal() as db:
        pid = db.execute(text("""SELECT patient_id::text FROM note_chunks GROUP BY patient_id
                                 ORDER BY count(*) DESC LIMIT 1""")).scalar_one()
    rows = {}
    rows["Login (bcrypt verification)"] = timeit(login, args.reps)
    rows["Exact-value question (template path)"] = timeit(lambda: http.post(
        f"{API}/agent/ask", json={"patient_id": pid, "question": "What was the latest potassium?"}, headers=H),
        args.reps)
    rows["Patient record page load (API)"] = timeit(lambda: http.get(f"{API}/patients/{pid}", headers=H), args.reps)

    art = AnomalyArtifacts.load(ART)
    _, X, _ = load_split("test")
    X = X[:1000]
    rows["Anomaly scoring of 1,000 panels"] = timeit(lambda: art.score(X), args.reps)

    llm = get_llm()
    with SessionLocal() as db:
        rows["Note retrieval (embedding + vector search)"] = timeit(
            lambda: retriever.search(db, llm, pid, "reason for starting medication"), args.reps)
    rows["Note-based answer with Gemma 3 4B"] = timeit(lambda: http.post(
        f"{API}/agent/ask", json={"patient_id": pid, "question": "Summarise what happened at the last visit"},
        headers=H), args.llm_reps)
    rows["Summary of a single clinical note"] = timeit(lambda: http.post(
        f"{API}/reports/summary", json={"patient_id": pid, "last_n": 1}, headers=H), args.llm_reps)

    # import of 10,000 observation rows with checks, rolled back afterwards
    with SessionLocal() as db:
        src = db.execute(text("""SELECT patient_id::text AS "PATIENT", encounter_id::text AS "ENCOUNTER",
                 loinc_code AS "CODE", value::text AS "VALUE", unit AS "UNITS",
                 to_char(observed_at + interval '1 second', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') AS "DATE"
                 FROM lab_results LIMIT 10000""")).mappings().all()
    df = pd.DataFrame(src).assign(DESCRIPTION="bench", CATEGORY="laboratory", TYPE="numeric")

    def do_import():
        with SessionLocal() as db:
            import_results(db, {"observations": standardise(df.copy(), "observations")}, "bench.csv", None)
            db.rollback()
    rows["Import of 10,000 observation rows with checks"] = timeit(do_import, max(3, args.reps // 10))

    table = [{"Operation": k, "Median": fmt_ms(statistics.median(v)), "95th percentile": fmt_ms(np.percentile(v, 95)),
              "n": len(v)} for k, v in rows.items()]
    write_json(ART / "bench.json", table)
    print("\nTable 5.6 – Measured response times\n")
    print(pd.DataFrame(table).set_index("Operation").to_markdown())


if __name__ == "__main__":
    main()
