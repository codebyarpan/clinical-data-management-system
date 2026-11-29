"""Tools available to the clinical agent (Table 3.4). Each returns data plus source references."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..constants import PRETTY_NAME
from .intents import ANALYTE_NAME, ANALYTE_SYNONYMS


@dataclass
class ToolResult:
    data: Any
    sources: list[dict] = field(default_factory=list)
    empty: bool = False


def fmt(v) -> str:
    if v is None:
        return "—"
    f = float(v)
    return f"{f:.2f}".rstrip("0").rstrip(".") if abs(f) < 1000 else f"{f:,.0f}"


def resolve_analyte(name: str) -> str | None:
    n = name.lower().strip()
    if n in ANALYTE_SYNONYMS:
        return ANALYTE_SYNONYMS[n]
    if n in ANALYTE_NAME:  # already a LOINC code
        return n
    for syn, code in ANALYTE_SYNONYMS.items():
        if len(syn) > 3 and (syn in n or n in syn):
            return code
    return None


def lab_source(r) -> dict:
    return {"type": "lab_result", "id": int(r.id), "loinc": r.loinc_code,
            "label": f"lab_results #{r.id} (LOINC {r.loinc_code})", "date": str(r.observed_at)[:10]}


# ------------------------------------------------------------------ argument models

class LabArgs(BaseModel):
    analytes: list[str] = Field(min_length=1, max_length=8)
    start_date: date | None = None
    end_date: date | None = None


class MedArgs(BaseModel):
    status: Literal["active", "all"] = "all"


class NoArgs(BaseModel):
    pass


class SearchArgs(BaseModel):
    query: str = Field(min_length=2)


class FlagArgs(BaseModel):
    only_flagged: bool = True


# ------------------------------------------------------------------ tools

def get_lab_values(db: Session, patient_id: str, args: LabArgs) -> ToolResult:
    codes = [c for c in (resolve_analyte(a) for a in args.analytes) if c]
    if not codes:
        return ToolResult({"error": f"Unknown analyte(s): {args.analytes}"}, empty=True)
    rows = db.execute(text("""
        SELECT id, loinc_code, value::float AS value, unit, observed_at FROM lab_results
        WHERE patient_id = CAST(:p AS uuid) AND loinc_code = ANY(:codes)
          AND (CAST(:s AS date) IS NULL OR observed_at::date >= CAST(:s AS date))
          AND (CAST(:e AS date) IS NULL OR observed_at::date <= CAST(:e AS date))
        ORDER BY observed_at DESC LIMIT 60"""),
        {"p": patient_id, "codes": codes, "s": args.start_date, "e": args.end_date}).fetchall()
    data = [{"analyte": ANALYTE_NAME.get(r.loinc_code, r.loinc_code), "value": fmt(r.value), "unit": r.unit,
             "date": str(r.observed_at)[:10], "ref": f"lab_results #{r.id}"} for r in rows]
    return ToolResult(data, [lab_source(r) for r in rows[:12]], empty=not rows)


def get_medications(db: Session, patient_id: str, args: MedArgs) -> ToolResult:
    rows = db.execute(text("""
        SELECT id, description, start_date, stop_date FROM medications
        WHERE patient_id = CAST(:p AS uuid)
          AND (:all OR stop_date IS NULL OR stop_date >= CURRENT_DATE)
        ORDER BY start_date DESC NULLS LAST LIMIT 40"""), {"p": patient_id, "all": args.status == "all"}).fetchall()
    data = [{"medication": r.description, "start": str(r.start_date), "stop": str(r.stop_date) if r.stop_date else None,
             "ref": f"medications #{r.id}"} for r in rows]
    return ToolResult(data, [{"type": "medication", "id": int(r.id), "label": f"medications #{r.id}",
                              "date": str(r.start_date)} for r in rows[:12]], empty=not rows)


def get_patient_overview(db: Session, patient_id: str, args: NoArgs) -> ToolResult:
    p = db.execute(text("""SELECT id::text, first_name, last_name, birth_date, death_date, gender FROM patients
                           WHERE id = CAST(:p AS uuid)"""), {"p": patient_id}).first()
    if p is None:
        return ToolResult({"error": "Patient not found"}, empty=True)
    conds = db.execute(text("""SELECT id, description, start_date, stop_date FROM conditions
                               WHERE patient_id = CAST(:p AS uuid) ORDER BY start_date DESC LIMIT 25"""),
                       {"p": patient_id}).fetchall()
    counts = db.execute(text("""SELECT
        (SELECT count(*) FROM encounters WHERE patient_id = CAST(:p AS uuid)) AS encounters,
        (SELECT count(*) FROM lab_results WHERE patient_id = CAST(:p AS uuid)) AS lab_results,
        (SELECT count(*) FROM medications WHERE patient_id = CAST(:p AS uuid)) AS medications,
        (SELECT count(*) FROM clinical_notes WHERE patient_id = CAST(:p AS uuid)) AS notes"""),
        {"p": patient_id}).mappings().first()
    data = {"name": f"{p.first_name} {p.last_name}", "gender": p.gender, "birth_date": str(p.birth_date),
            "deceased": str(p.death_date) if p.death_date else None,
            "conditions": [{"condition": c.description, "since": str(c.start_date),
                            "resolved": str(c.stop_date) if c.stop_date else None, "ref": f"conditions #{c.id}"}
                           for c in conds],
            "record_counts": dict(counts)}
    srcs = [{"type": "patient", "id": p.id, "label": f"patients {p.id[:8]}…"}]
    srcs += [{"type": "condition", "id": int(c.id), "label": f"conditions #{c.id}", "date": str(c.start_date)}
             for c in conds[:8]]
    return ToolResult(data, srcs)


def get_anomaly_flags(db: Session, patient_id: str, args: FlagArgs) -> ToolResult:
    rows = db.execute(text("""
        SELECT f.id, f.panel_id, f.score_max, f.score_avg, f.top_feature, f.review_status, p.panel_time
        FROM anomaly_flags f JOIN lab_panels p ON p.id = f.panel_id
        WHERE p.patient_id = CAST(:p AS uuid) AND f.model = 'autoencoder' AND (NOT :only OR f.flagged)
        ORDER BY p.panel_time DESC LIMIT 20"""), {"p": patient_id, "only": args.only_flagged}).fetchall()
    data = []
    for r in rows:
        vals = db.execute(text("""SELECT loinc_code, value::float AS value, unit FROM lab_results
                                  WHERE panel_id = :pid"""), {"pid": r.panel_id}).fetchall()
        data.append({"panel_date": str(r.panel_time)[:10], "feature_max_score": round(r.score_max, 2),
                     "threshold": 1.0, "top_analyte": PRETTY_NAME.get(r.top_feature, r.top_feature),
                     "review_status": r.review_status,
                     "values": {ANALYTE_NAME.get(v.loinc_code, v.loinc_code): f"{fmt(v.value)} {v.unit}" for v in vals},
                     "ref": f"anomaly_flags #{r.id}, lab_panels #{r.panel_id}"})
    srcs = [{"type": "anomaly_flag", "id": int(r.id), "label": f"anomaly_flags #{r.id}, lab_panels #{r.panel_id}",
             "date": str(r.panel_time)[:10]} for r in rows]
    return ToolResult(data, srcs, empty=not rows)


def get_dq_report(db: Session, patient_id: str, args: NoArgs) -> ToolResult:
    rows = db.execute(text("""SELECT id, rule_id, category, severity, detail FROM dq_issues
                              WHERE patient_id = CAST(:p AS uuid) AND status = 'open'
                              ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, id
                              LIMIT 30"""), {"p": patient_id}).fetchall()
    data = [{"rule": r.rule_id, "category": r.category, "severity": r.severity, "detail": r.detail,
             "ref": f"dq_issues #{r.id}"} for r in rows]
    return ToolResult(data, [{"type": "dq_issue", "id": int(r.id), "label": f"dq_issues #{r.id} ({r.rule_id})"}
                             for r in rows[:12]], empty=not rows)


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[Session, str, Any], ToolResult]


TOOLS: dict[str, Tool] = {t.name: t for t in [
    Tool("get_lab_values", "Values of one or more laboratory analytes or vital signs for the patient, "
         "optionally within a date range. Args: analytes (list of names), start_date, end_date.",
         LabArgs, get_lab_values),
    Tool("get_medications", "Active or historical medications. Args: status ('active' or 'all').",
         MedArgs, get_medications),
    Tool("get_patient_overview", "Demographics, diagnosed conditions and counts of records. No args.",
         NoArgs, get_patient_overview),
    Tool("search_notes", "Search the patient's free-text clinical notes for passages relevant to the "
         "question (reasons, plans, symptoms, visit summaries). Args: query (search text).",
         SearchArgs, None),  # handled by the agent (needs the retriever)
    Tool("get_anomaly_flags", "Laboratory panels flagged as unusual by the anomaly model, with the analyte "
         "that contributed most. Args: only_flagged (bool).", FlagArgs, get_anomaly_flags),
    Tool("get_dq_report", "Open data-quality issues for this patient. No args.", NoArgs, get_dq_report),
]}

TOOL_CHOICE_SCHEMA = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": list(TOOLS)},
        "args": {
            "type": "object",
            "properties": {
                "analytes": {"type": "array", "items": {"type": "string"}},
                "start_date": {"type": "string", "description": "YYYY-MM-DD"},
                "end_date": {"type": "string", "description": "YYYY-MM-DD"},
                "status": {"type": "string", "enum": ["active", "all"]},
                "query": {"type": "string"},
                "only_flagged": {"type": "boolean"},
            },
        },
    },
    "required": ["tool", "args"],
}
