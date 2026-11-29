"""Note summaries and data-quality reports (FR8). Counts are computed in SQL; the LLM only writes prose."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from .llm import LLMError, OllamaClient

SUMMARY_SYSTEM = """Summarise the clinical note(s) below for a clinician in 4-6 sentences.
Use only information in the notes; keep every number and date exactly as written; no advice.
End each sentence with the note reference it came from, like [note 42]."""

DQ_SYSTEM = """Write a short data-quality summary (3-5 sentences) for a data manager from the JSON statistics.
Use only the numbers given. Point out the categories and rules with the most open issues and what to fix first."""


def summarise_notes(db: Session, llm: OllamaClient, patient_id: str, note_id: int | None = None,
                    last_n: int = 3) -> dict:
    if note_id is not None:
        rows = db.execute(text("""SELECT id, note_type, note_date, body FROM clinical_notes
                                  WHERE id = :n AND patient_id = CAST(:p AS uuid)"""),
                          {"n": note_id, "p": patient_id}).fetchall()
    else:
        rows = db.execute(text("""SELECT id, note_type, note_date, body FROM clinical_notes
                                  WHERE patient_id = CAST(:p AS uuid) ORDER BY note_date DESC, id DESC LIMIT :k"""),
                          {"p": patient_id, "k": last_n}).fetchall()
    if not rows:
        return {"summary": "No notes found for this patient.", "sources": []}
    ctx = "\n\n".join(f"[note {r.id}] {r.note_type} — {r.note_date}\n{r.body}" for r in rows)
    try:
        summary = llm.chat(SUMMARY_SYSTEM, ctx[:16000]).strip()
    except LLMError as e:
        return {"summary": f"Summary unavailable: {e}", "sources": []}
    return {"summary": summary,
            "sources": [{"type": "note", "id": int(r.id), "label": f"clinical_notes #{r.id}",
                         "note_type": r.note_type, "date": str(r.note_date)} for r in rows]}


def dq_statistics(db: Session, patient_id: str | None = None) -> dict:
    p = {"p": patient_id}
    where = "WHERE (CAST(:p AS uuid) IS NULL OR patient_id = CAST(:p AS uuid))"
    by_cat = db.execute(text(f"""SELECT category, status, count(*) FROM dq_issues {where}
                                 GROUP BY category, status ORDER BY category"""), p).fetchall()
    by_rule = db.execute(text(f"""SELECT rule_id, severity, count(*) AS n, min(detail) AS example FROM dq_issues
                                  {where} AND status = 'open' GROUP BY rule_id, severity ORDER BY n DESC LIMIT 12"""),
                         p).fetchall()
    stats = {"scope": "patient" if patient_id else "dataset", "by_category": {}, "top_open_rules": []}
    for cat, status, n in by_cat:
        stats["by_category"].setdefault(cat, {})[status] = n
    stats["top_open_rules"] = [{"rule": r.rule_id, "severity": r.severity, "open": r.n, "example": r.example}
                               for r in by_rule]
    stats["open_total"] = sum(v.get("open", 0) for v in stats["by_category"].values())
    return stats


def quality_report(db: Session, llm: OllamaClient | None, patient_id: str | None = None) -> dict:
    stats = dq_statistics(db, patient_id)
    narrative = None
    if llm is not None and stats["open_total"]:
        import json
        try:
            narrative = llm.chat(DQ_SYSTEM, json.dumps(stats, default=str)).strip()
        except LLMError:
            narrative = None
    return {"statistics": stats, "narrative": narrative,
            "sources": [{"type": "dq_rule", "label": f"{r['rule']} ({r['open']} open)"} for r in stats["top_open_rules"]]}
