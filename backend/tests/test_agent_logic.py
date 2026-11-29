import pytest

from app.services.intents import Intent, match_intent
from app.services.retriever import chunk_words
from app.services.tools import TOOL_CHOICE_SCHEMA, TOOLS, LabArgs, fmt, resolve_analyte


@pytest.mark.parametrize("q,kind,code", [
    ("What was the latest potassium value?", "latest", "6298-4"),             # TC-41
    ("Latest potassium for patient X", "latest", "6298-4"),
    ("most recent LDL cholesterol?", "latest", "18262-6"),
    ("What is the patient's HbA1c?", "latest", "4548-4"),
    ("show the highest creatinine", "highest", "38483-4"),
    ("lowest sodium result", "lowest", "2947-0"),
    ("what was the maximum blood sugar", "highest", "2339-0"),
    ("How many glucose tests were done?", "count", "2339-0"),
    ("BUN latest", "latest", "6299-2"),
    ("What is the last eGFR?", "latest", "33914-3"),
])
def test_exact_value_intents(q, kind, code):
    assert match_intent(q) == Intent(kind, code)


@pytest.mark.parametrize("q,kind", [
    ("What medications is the patient currently taking?", "medications_active"),
    ("Is the patient on any medications?", "medications_active"),
    ("List all medications", "medications_all"),
])
def test_medication_intents(q, kind):
    assert match_intent(q).kind == kind


@pytest.mark.parametrize("q", [
    "Why was metformin started?",
    "Summarise the notes from the last cardiology visit",
    "Explain the trend in creatinine",
    "Are there any flagged lab panels for this patient?",
    "What conditions does this patient have?",
])
def test_narrative_questions_go_to_llm(q):
    assert match_intent(q) is None


def test_short_synonyms_need_word_boundaries():
    assert match_intent("latest kidney function summary") is None


def test_resolve_analyte_synonyms():
    assert resolve_analyte("Potassium") == "6298-4"
    assert resolve_analyte("blood urea nitrogen") == "6299-2"
    assert resolve_analyte("6298-4") == "6298-4"
    assert resolve_analyte("unobtainium") is None


def test_fmt_strips_trailing_zeros():
    assert fmt(4.30) == "4.3" and fmt(140.0) == "140" and fmt(None) == "—"


def test_tool_schema_lists_all_six_tools():
    assert set(TOOL_CHOICE_SCHEMA["properties"]["tool"]["enum"]) == set(TOOLS) and len(TOOLS) == 6


def test_lab_args_validation():
    with pytest.raises(Exception):
        LabArgs(analytes=[])
    assert LabArgs(analytes=["sodium"], start_date="2024-01-01").start_date.year == 2024


def test_chunking_overlap():
    words = [f"w{i}" for i in range(1000)]
    chunks = chunk_words(" ".join(words), size=400, overlap=50)
    assert len(chunks) == 3
    assert chunks[0].split()[-50:] == chunks[1].split()[:50]
    assert chunks[-1].split()[-1] == "w999"


def test_short_note_is_one_chunk():
    assert chunk_words("Patient seen today.", 400, 50) == ["Patient seen today."]
    assert chunk_words("", 400, 50) == []


@pytest.mark.parametrize("answer,ids", [
    ("Amlodipine was started for hypertension [chunk 20].", {20}),
    ("Seen on 2020-05-14 for chest pain [chunk 7]. Potassium was 20 mmol/L.", {7}),  # bare numbers ignored
    ("Both visits mention it [chunks 3, 12].", {3, 12}),
    ("The retrieved notes do not contain this information.", set()),
])
def test_cited_chunk_ids(answer, ids):
    from app.services.agent import cited_chunk_ids
    assert cited_chunk_ids(answer) == ids
