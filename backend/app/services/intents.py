"""Deterministic intent matcher for exact-value questions (Section 3.2.5).

Questions matched here are answered with parameterised SQL + fixed templates, so the
numbers in the answer always come straight from the database, never from the LLM.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..constants import EXTRA_ANALYTES, FEATURES, PRETTY_NAME

# analyte synonyms -> LOINC code
ANALYTE_SYNONYMS: dict[str, str] = {}
for code, feat in FEATURES.items():
    ANALYTE_SYNONYMS[PRETTY_NAME[feat].lower()] = code
ANALYTE_SYNONYMS.update({
    "blood sugar": "2339-0", "sugar": "2339-0", "glucose": "2339-0",
    "bun": "6299-2", "urea": "6299-2", "urea nitrogen": "6299-2", "blood urea nitrogen": "6299-2",
    "creatinine": "38483-4", "creat": "38483-4",
    "sodium": "2947-0", "na": "2947-0",
    "potassium": "6298-4", "k": "6298-4",
    "chloride": "2069-3", "cl": "2069-3",
    "calcium": "49765-1", "ca": "49765-1",
    "co2": "20565-8", "carbon dioxide": "20565-8", "bicarbonate": "20565-8", "total co2": "20565-8",
    "ldl": "18262-6", "ldl cholesterol": "18262-6",
    "hdl": "2085-9", "hdl cholesterol": "2085-9",
    "cholesterol": "2093-3", "total cholesterol": "2093-3",
    "triglycerides": "2571-8", "triglyceride": "2571-8",
    "hba1c": "4548-4", "a1c": "4548-4", "hemoglobin a1c": "4548-4", "glycated hemoglobin": "4548-4",
    "hemoglobin": "718-7", "haemoglobin": "718-7", "hb": "718-7",
    "wbc": "6690-2", "white blood cell count": "6690-2", "white cell count": "6690-2",
    "platelets": "777-3", "platelet count": "777-3",
    "egfr": "33914-3",
    "systolic blood pressure": "8480-6", "systolic": "8480-6",
    "diastolic blood pressure": "8462-4", "diastolic": "8462-4",
    "weight": "29463-7", "body weight": "29463-7",
    "bmi": "39156-5", "body mass index": "39156-5",
})
ANALYTE_NAME = {**{c: PRETTY_NAME[f] for c, f in FEATURES.items()}, **EXTRA_ANALYTES}

_syn = sorted(ANALYTE_SYNONYMS, key=len, reverse=True)
_ANALYTE_RE = r"(?P<analyte>" + "|".join(re.escape(s) for s in _syn) + r")"


@dataclass(frozen=True)
class Intent:
    kind: str                 # latest | highest | lowest | count | medications_active | medications_all
    loinc_code: str | None = None

    @property
    def analyte(self) -> str | None:
        return ANALYTE_NAME.get(self.loinc_code) if self.loinc_code else None


_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("latest", re.compile(rf"\b(latest|last|most recent|recent|current)\b.*?\b{_ANALYTE_RE}\b")),
    ("latest", re.compile(rf"\b{_ANALYTE_RE}\b\s*(value|result|level|reading)?s?\s*(latest|last|most recent|now|currently)\b")),
    ("highest", re.compile(rf"\b(highest|maximum|max|peak)\b.*?\b{_ANALYTE_RE}\b")),
    ("lowest", re.compile(rf"\b(lowest|minimum|min)\b.*?\b{_ANALYTE_RE}\b")),
    ("count", re.compile(rf"\bhow many\b.*?\b{_ANALYTE_RE}\b.*?\b(tests?|results?|measurements?|values?|readings?)\b")),
    ("latest", re.compile(rf"^\s*what\s+(is|was|are)\s+(the\s+)?(patient'?s\s+|their\s+|his\s+|her\s+)?{_ANALYTE_RE}\s*(value|result|level)?s?\s*\??\s*$")),
]
_MED_ACTIVE = re.compile(r"\b(current|active|ongoing|present|taking|on)\b.*\b(medications?|medicines?|drugs?|prescriptions?|meds)\b"
                         r"|\b(medications?|medicines?|drugs?|meds)\b.*\b(currently|now|taking|active)\b")
_MED_ALL = re.compile(r"\b(list|all|which|what)\b.*\b(medications?|medicines?|drugs?|prescriptions?|meds)\b")
# words that signal the question is about notes/reasons, not a single value
_NARRATIVE = re.compile(r"\b(why|summari[sz]e|summary|explain|describe|reason|plan|history of|trend|notes?)\b")


def normalise(q: str) -> str:
    q = q.lower().strip()
    q = re.sub(r"[“”\"']", "'", q)
    return re.sub(r"\s+", " ", q)


def match_intent(question: str) -> Intent | None:
    q = normalise(question)
    if _NARRATIVE.search(q):
        return None
    for kind, pat in _PATTERNS:
        m = pat.search(q)
        if m:
            return Intent(kind, ANALYTE_SYNONYMS[m.group("analyte")])
    if _MED_ACTIVE.search(q):
        return Intent("medications_active")
    if _MED_ALL.search(q):
        return Intent("medications_all")
    return None
