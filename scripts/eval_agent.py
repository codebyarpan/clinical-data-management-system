"""Clinical agent evaluation (Section 5.2.2, Table 5.5). Needs the API running (`make api`).

- 50 exact-value questions: expected answers computed independently with SQL, checked automatically.
- 50 tool-routing questions with a known correct tool, checked automatically.
- 40 note questions + 10 unanswerable questions: answers + sources written to
  artifacts/agent_eval_notes.csv for the team to mark by hand (columns 'correct', 'supported').

Usage: python scripts/eval_agent.py --user datamanager --password ClinData@2026
"""
from __future__ import annotations

import argparse
import random
import re

import httpx
import pandas as pd
from sqlalchemy import text

from _common import ART, write_json
from app.db import SessionLocal
from app.services.intents import ANALYTE_NAME
from app.services.tools import fmt

API = "http://localhost:8000/api/v1"
TOOL_QUESTIONS = [
    ("How has {a} changed between {y1} and {y2}?", "get_lab_values"),
    ("Show all {a} values recorded in {y1}.", "get_lab_values"),
    ("Give me an overview of this patient.", "get_patient_overview"),
    ("What conditions has this patient been diagnosed with?", "get_patient_overview"),
    ("Are there any flagged lab panels for this patient?", "get_anomaly_flags"),
    ("Which laboratory panels look unusual?", "get_anomaly_flags"),
    ("Are there data quality problems in this patient's record?", "get_dq_report"),
    ("What did the doctor write about the last visit?", "search_notes"),
    ("What was the plan at the most recent clinic visit?", "search_notes"),
    ("What symptoms were reported at the last visit?", "search_notes"),
]
UNANSWERABLE = ["What is the patient's blood type?", "Has the patient travelled abroad recently?",
                "What is the name of the patient's employer?", "Does the patient own a pet?",
                "What vaccine brand did the patient receive in 1990?", "What is the patient's favourite food?",
                "Which hospital was the patient born in?", "What is the patient's shoe size?",
                "Has the patient ever had an MRI of the knee?", "What did the patient eat for breakfast?"]
NOT_FOUND = re.compile(r"do not contain|no matching records|not found|no indexed notes|not (recorded|mentioned)", re.I)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--user", default="datamanager")
    ap.add_argument("--password", default="ClinData@2026")
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args()
    rnd = random.Random(args.seed)
    http = httpx.Client(timeout=180)
    tok = http.post(f"{API}/auth/login", json={"username": args.user, "password": args.password}).json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}

    def ask(pid, q):
        r = http.post(f"{API}/agent/ask", json={"patient_id": pid, "question": q}, headers=H)
        r.raise_for_status()
        return r.json()

    with SessionLocal() as db:
        pats = [r[0] for r in db.execute(text("""SELECT patient_id::text FROM clinical_notes GROUP BY patient_id
                                                 HAVING count(*) >= 3 ORDER BY random() LIMIT 60""")).fetchall()]
        # ---------------- exact values
        exact = []
        kinds = {"latest": ("What was the latest {a}?", "observed_at DESC"),
                 "highest": ("What was the highest {a}?", "value DESC, observed_at DESC"),
                 "lowest": ("What was the lowest {a}?", "value ASC, observed_at DESC")}
        while len(exact) < 50:
            pid = rnd.choice(pats)
            codes = [r[0] for r in db.execute(text("""SELECT DISTINCT loinc_code FROM lab_results
                     WHERE patient_id = CAST(:p AS uuid) AND value IS NOT NULL"""), {"p": pid}).fetchall()
                     if r[0] in ANALYTE_NAME]
            if not codes:
                continue
            code, kind = rnd.choice(codes), rnd.choice(list(kinds))
            q_tpl, order = kinds[kind]
            exp = db.execute(text(f"""SELECT value::float FROM lab_results WHERE patient_id = CAST(:p AS uuid)
                     AND loinc_code = :c AND value IS NOT NULL ORDER BY {order} LIMIT 1"""),
                             {"p": pid, "c": code}).scalar_one()
            exact.append((pid, q_tpl.format(a=ANALYTE_NAME[code].lower()), fmt(exp)))
        # ---------------- note questions from medication starts and visit dates
        note_q = []
        rows = db.execute(text("""SELECT n.patient_id::text, n.id, n.note_date, n.body FROM clinical_notes n
                                  WHERE n.patient_id = ANY(CAST(:p AS uuid[])) AND n.body LIKE '%Started %'
                                  ORDER BY random() LIMIT 40"""), {"p": "{" + ",".join(pats) + "}"}).fetchall()
        for pid, nid, ndate, body in rows:
            m = re.search(r"Started ([^.]+?)(?: for [^.]+)?\.", body)
            med = m.group(1).split(" ")[0] if m else "the new medication"
            note_q.append((pid, nid, f"Why was {med} started?"))

    results = {"exact": [], "tool": [], "notes": []}
    for pid, q, exp in exact:
        a = ask(pid, q)
        ok = a["route"] == "template" and exp in a["answer"]
        results["exact"].append({"question": q, "expected": exp, "answer": a["answer"], "correct": ok})
    for i in range(50):
        tpl, tool = TOOL_QUESTIONS[i % len(TOOL_QUESTIONS)]
        q = tpl.format(a=rnd.choice(["creatinine", "glucose", "sodium", "potassium"]), y1=rnd.randint(2010, 2016),
                       y2=rnd.randint(2017, 2024))
        a = ask(rnd.choice(pats), q)
        results["tool"].append({"question": q, "expected_tool": tool, "tool": a.get("tool"), "route": a["route"],
                                "correct": a.get("tool") == tool})
    for pid, nid, q in note_q:
        a = ask(pid, q)
        retrieved = any(s.get("note_id") == nid for s in a["sources"])
        results["notes"].append({"patient_id": pid, "target_note": nid, "question": q, "answer": a["answer"],
                                 "sources": "; ".join(str(s.get("chunk_id")) for s in a["sources"]),
                                 "target_retrieved": retrieved, "correct": "", "supported": "",
                                 "unsupported_statement": ""})
    for q in UNANSWERABLE:
        pid = rnd.choice(pats)
        a = ask(pid, q)
        results["notes"].append({"patient_id": pid, "target_note": None, "question": q, "answer": a["answer"],
                                 "sources": "", "target_retrieved": None,
                                 "correct": bool(NOT_FOUND.search(a["answer"])), "supported": "",
                                 "unsupported_statement": ""})

    notes = pd.DataFrame(results["notes"])
    notes.to_csv(ART / "agent_eval_notes.csv", index=False)
    pd.DataFrame(results["exact"]).to_csv(ART / "agent_eval_exact.csv", index=False)
    pd.DataFrame(results["tool"]).to_csv(ART / "agent_eval_tools.csv", index=False)
    answerable = notes[notes["target_note"].notna()]
    summary = {
        "exact_correct": f"{sum(r['correct'] for r in results['exact'])}/{len(results['exact'])}",
        "tool_correct": f"{sum(r['correct'] for r in results['tool'])}/{len(results['tool'])}",
        "note_target_retrieved_top4": f"{int(answerable['target_retrieved'].sum())}/{len(answerable)}",
        "unanswerable_reported_not_found":
            f"{int(notes[notes['target_note'].isna()]['correct'].astype(bool).sum())}/{len(UNANSWERABLE)}",
    }
    write_json(ART / "agent_eval_summary.json", summary)
    print("Table 5.5 inputs:")
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print(f"\nNow open {ART / 'agent_eval_notes.csv'} and mark 'correct', 'supported' and 'unsupported_statement' "
          "(yes/no) for the 40 note answers by reading each answer against its sources.")


if __name__ == "__main__":
    main()
