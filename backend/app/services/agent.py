"""Clinical agent (Section 3.2.5 / 4.2.9, Fig. 3.8).

Routing:
  1. Deterministic intent matcher → parameterised SQL → fixed template (numbers from the DB).
  2. Otherwise Gemma chooses ONE tool from a fixed list and returns JSON args, validated
     with Pydantic (two attempts).
  3. Note questions: retrieved passages → Gemma answers ONLY from them, citing chunk ids.
Every answer carries its sources.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from . import retriever
from .intents import Intent, match_intent
from .llm import LLMError, OllamaClient
from .tools import TOOL_CHOICE_SCHEMA, TOOLS, ToolResult, fmt, lab_source

log = logging.getLogger(__name__)

ROUTER_SYSTEM = """You route questions about ONE patient's clinical record to exactly one tool.
Tools:
{tools}
Return JSON {{"tool": <name>, "args": {{...}}}}. Use search_notes for questions about reasons, symptoms,
plans, visit summaries or anything written in notes. Use get_lab_values for lab or vital-sign values and
trends. Only include args that the chosen tool uses."""

NOTES_SYSTEM = """You answer questions about a patient using ONLY the numbered note passages provided.
Rules:
- Use only facts stated in the passages. Do not add outside medical knowledge or guesses.
- After each sentence, cite the passage(s) it came from like [chunk 123].
- If the passages do not contain the answer, reply exactly: "The retrieved notes do not contain this information."
- Be concise (at most 6 sentences). Do not give treatment advice."""

DATA_SYSTEM = """You summarise structured clinical data for a data manager or clinician.
Rules:
- Use ONLY the JSON data provided. Copy numbers and dates exactly; never compute or invent values.
- Mention record references (e.g. "lab_results #123") for the key facts.
- If the data is empty, say that no matching records were found.
- Be concise (at most 6 sentences). Do not give treatment advice."""

NOT_FOUND = "The retrieved notes do not contain this information."

_CITATION = re.compile(r"\[chunks?\s+([\d,\s]+)\]", re.I)


def cited_chunk_ids(answer: str) -> set[int]:
    """Chunk ids cited as "[chunk 12]" or "[chunks 12, 15]". Bare numbers (dates, lab values) don't count."""
    return {int(n) for grp in _CITATION.findall(answer) for n in re.findall(r"\d+", grp)}


@dataclass
class AgentAnswer:
    answer: str
    sources: list[dict] = field(default_factory=list)
    route: str = "template"        # template | tool | rag | error
    tool: str | None = None
    retrieval: dict | None = None


# ----------------------------------------------------------------------------- template path

def answer_intent(db: Session, patient_id: str, intent: Intent) -> AgentAnswer:
    if intent.kind.startswith("medications"):
        active = intent.kind == "medications_active"
        rows = db.execute(text("""
            SELECT id, description, start_date, stop_date FROM medications
            WHERE patient_id = CAST(:p AS uuid) AND (NOT :active OR stop_date IS NULL OR stop_date >= CURRENT_DATE)
            ORDER BY start_date DESC NULLS LAST LIMIT 30"""), {"p": patient_id, "active": active}).fetchall()
        if not rows:
            return AgentAnswer("No active medications are recorded for this patient." if active
                               else "No medications are recorded for this patient.")
        items = "; ".join(f"{r.description} (since {r.start_date}" + (f", stopped {r.stop_date})" if r.stop_date else ")")
                          for r in rows)
        head = f"{len(rows)} active medication{'s' if len(rows) != 1 else ''}" if active \
            else f"{len(rows)} medication record{'s' if len(rows) != 1 else ''}"
        srcs = [{"type": "medication", "id": int(r.id), "label": f"medications #{r.id}", "date": str(r.start_date)}
                for r in rows]
        return AgentAnswer(f"{head}: {items}.", srcs)

    name = intent.analyte or intent.loinc_code
    base = """SELECT id, loinc_code, value::float AS value, unit, observed_at FROM lab_results
              WHERE patient_id = CAST(:p AS uuid) AND loinc_code = :c AND value IS NOT NULL"""
    params = {"p": patient_id, "c": intent.loinc_code}
    if intent.kind == "count":
        rows = db.execute(text(base + " ORDER BY observed_at"), params).fetchall()
        if not rows:
            return AgentAnswer(f"No {name} results are recorded for this patient.")
        return AgentAnswer(f"{len(rows)} {name} result{'s are' if len(rows) != 1 else ' is'} recorded, "
                           f"from {str(rows[0].observed_at)[:10]} to {str(rows[-1].observed_at)[:10]}.",
                           [lab_source(rows[0]), lab_source(rows[-1])])
    order = {"latest": "observed_at DESC", "highest": "value DESC, observed_at DESC",
             "lowest": "value ASC, observed_at DESC"}[intent.kind]
    r = db.execute(text(f"{base} ORDER BY {order} LIMIT 1"), params).first()
    if r is None:
        return AgentAnswer(f"No {name} results are recorded for this patient.")
    n = db.execute(text("SELECT count(*) FROM lab_results WHERE patient_id = CAST(:p AS uuid) AND loinc_code = :c "
                        "AND value IS NOT NULL"), params).scalar_one()
    when = str(r.observed_at)[:10]
    if intent.kind == "latest":
        msg = f"The most recent {name} result is {fmt(r.value)} {r.unit or ''}, recorded on {when}."
    else:
        msg = (f"The {intent.kind} {name} result is {fmt(r.value)} {r.unit or ''}, recorded on {when} "
               f"(out of {n} result{'s' if n != 1 else ''}).")
    return AgentAnswer(msg.replace(" ,", ","), [lab_source(r)])


# ----------------------------------------------------------------------------- agent

class ClinicalAgent:
    def __init__(self, llm: OllamaClient):
        self.llm = llm

    def choose_tool(self, question: str) -> tuple[str, object]:
        tools_txt = "\n".join(f"- {t.name}: {t.description}" for t in TOOLS.values())
        last_err = None
        for _ in range(2):
            out = self.llm.chat_json(ROUTER_SYSTEM.format(tools=tools_txt), question, TOOL_CHOICE_SCHEMA)
            name = out.get("tool")
            if name not in TOOLS:
                last_err = f"unknown tool {name!r}"
                continue
            raw_args = out.get("args") or {}
            fields = TOOLS[name].args_model.model_fields
            raw_args = {k: v for k, v in raw_args.items() if k in fields and v not in ("", None, [])}
            if name == "search_notes" and "query" not in raw_args:
                raw_args["query"] = question
            try:
                return name, TOOLS[name].args_model(**raw_args)
            except ValidationError as e:
                last_err = str(e)
        raise LLMError(f"Could not interpret the question ({last_err})")

    def answer_notes(self, db: Session, patient_id: str, question: str, query: str) -> AgentAnswer:
        chunks = retriever.search(db, self.llm, patient_id, query)
        retrieval = {"searched": "this patient's notes only", "passages": len(chunks)}
        if not chunks:
            return AgentAnswer("No indexed notes were found for this patient.", [], "rag", "search_notes", retrieval)
        context = "\n\n".join(f"[chunk {c.chunk_id}] ({c.note_type}, {c.note_date})\n{c.content}" for c in chunks)
        answer = self.llm.chat(NOTES_SYSTEM, f"Passages:\n{context}\n\nQuestion: {question}").strip()
        cited = cited_chunk_ids(answer) & {c.chunk_id for c in chunks}
        sources = [c.as_source() for c in chunks if c.chunk_id in cited] or \
                  ([] if NOT_FOUND in answer else [c.as_source() for c in chunks])
        return AgentAnswer(answer, sources, "rag", "search_notes", retrieval)

    def answer_with_tool(self, db: Session, patient_id: str, question: str, name: str, args) -> AgentAnswer:
        result: ToolResult = TOOLS[name].fn(db, patient_id, args)
        if result.empty:
            return AgentAnswer("No matching records were found for this patient.", [], "tool", name)
        data = json.dumps(result.data, default=str)[:12000]
        answer = self.llm.chat(DATA_SYSTEM, f"Data from tool {name}:\n{data}\n\nQuestion: {question}").strip()
        return AgentAnswer(answer, result.sources, "tool", name)

    def answer(self, db: Session, patient_id: str, question: str) -> AgentAnswer:
        intent = match_intent(question)
        if intent is not None:
            return answer_intent(db, patient_id, intent)
        try:
            name, args = self.choose_tool(question)
            if name == "search_notes":
                return self.answer_notes(db, patient_id, question, args.query)
            return self.answer_with_tool(db, patient_id, question, name, args)
        except LLMError as e:
            log.warning("Agent LLM failure: %s", e)
            return AgentAnswer("I could not interpret that question or the local language model is not "
                               "available. Try rephrasing, or ask for a specific value such as "
                               "'latest potassium'.", [], "error")
