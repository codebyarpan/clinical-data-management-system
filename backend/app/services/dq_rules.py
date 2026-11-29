"""Data-quality rules (Section 3.2.2 / 4.2.4).

24 rules in four categories, following Kahn et al.'s harmonised framework:
  conformance (7), completeness (6), plausibility (8), duplicate (3).

CONF-01, CONF-03 and CONF-04 are applied while a file is parsed (ingestion.py) because rows
that fail them cannot be stored; their failures are recorded from the rejection report.
Every other rule runs here on DataFrames loaded from the database, so each issue points to
a stored record id. Rules are pure functions: (dataset) -> list[Issue].
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone

import pandas as pd

from ..constants import (CANONICAL_UNIT, ENCOUNTER_CLASSES, FEATURE_NAMES, FEATURES,
                         PLAUSIBLE_RANGE, PRETTY_NAME)

Dataset = dict[str, pd.DataFrame]
MIN_PANEL_ANALYTES = 3


@dataclass(frozen=True)
class Issue:
    rule_id: str
    category: str
    severity: str
    table_name: str
    record_id: str
    patient_id: str | None
    detail: str


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    severity: str
    table: str
    description: str
    check: Callable[[Dataset], list[Issue]] | None  # None = applied during parsing


RULES: list[Rule] = []


def rule(id: str, category: str, severity: str, table: str, description: str):
    def deco(fn: Callable[[pd.DataFrame, Dataset], list[tuple[str, str | None, str]]]):
        def run(ds: Dataset) -> list[Issue]:
            df = ds.get(table)
            if df is None or df.empty:
                return []
            return [Issue(id, category, severity, table, str(rid), None if pid is None else str(pid), detail)
                    for rid, pid, detail in fn(df, ds)]
        RULES.append(Rule(id, category, severity, table, description, run))
        return run
    return deco


def _parse_time_rule(id: str, category: str, severity: str, table: str, description: str):
    RULES.append(Rule(id, category, severity, table, description, None))


def _rows(df: pd.DataFrame, mask, detail: Callable[[pd.Series], str], pid_col: str = "patient_id"):
    out = []
    for _, r in df[mask].iterrows():
        out.append((r["id"], r.get(pid_col), detail(r)))
    return out


def _to_ts(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce")


# ============================================================================ conformance

_parse_time_rule("CONF-01", "conformance", "high", "any", "Identifiers must be valid UUIDs")


@rule("CONF-02", "conformance", "low", "lab_results", "Observation code must be a recognised LOINC code")
def conf_02(df, ds):
    pat = re.compile(r"^\d{1,7}-\d$")
    mask = ~df["loinc_code"].astype(str).str.match(pat)
    return _rows(df, mask, lambda r: f"Unknown code \"{r['loinc_code']}\"")


_parse_time_rule("CONF-03", "conformance", "medium", "any", "Dates must be valid ISO 8601 dates")
_parse_time_rule("CONF-04", "conformance", "medium", "lab_results", "Laboratory values must be numeric")


@rule("CONF-05", "conformance", "medium", "lab_results", "Unit must be convertible to the canonical unit")
def conf_05(df, ds):
    canon = df["loinc_code"].map(CANONICAL_UNIT)
    mask = canon.notna() & (df["unit"].fillna("") != canon) & (df["unit"].fillna("") != "")
    return _rows(df, mask, lambda r: f"Unit \"{r['unit']}\" not convertible for "
                                     f"{PRETTY_NAME.get(FEATURES.get(r['loinc_code'], ''), r['loinc_code'])}"
                                     f" (expected {CANONICAL_UNIT[r['loinc_code']]})")


@rule("CONF-06", "conformance", "low", "patients", "Gender must be M or F")
def conf_06(df, ds):
    mask = df["gender"].notna() & ~df["gender"].isin(["M", "F"])
    return _rows(df, mask, lambda r: f"Gender value \"{r['gender']}\" not in allowed values (M, F)", "id")


@rule("CONF-07", "conformance", "low", "encounters", "Encounter class must be an allowed value")
def conf_07(df, ds):
    mask = df["encounter_class"].notna() & ~df["encounter_class"].isin(ENCOUNTER_CLASSES)
    return _rows(df, mask, lambda r: f"Encounter class \"{r['encounter_class']}\" not recognised")


# ============================================================================ completeness

@rule("COMP-01", "completeness", "medium", "patients", "Patient must have date of birth and gender")
def comp_01(df, ds):
    mask = df["birth_date"].isna() | df["gender"].isna()
    def d(r):
        missing = [n for n, c in (("date of birth", "birth_date"), ("gender", "gender")) if pd.isna(r[c])]
        return " and ".join(missing).capitalize() + " missing"
    return _rows(df, mask, d, "id")


@rule("COMP-02", "completeness", "medium", "lab_results", "Laboratory result must have a value")
def comp_02(df, ds):
    return _rows(df, df["value"].isna(), lambda r: f"No value recorded for LOINC {r['loinc_code']}")


@rule("COMP-03", "completeness", "low", "lab_results", "Laboratory result should be linked to an encounter")
def comp_03(df, ds):
    return _rows(df, df["encounter_id"].isna(), lambda r: "Result is not linked to any encounter")


@rule("COMP-04", "completeness", "medium", "lab_results", "Chemistry panel must contain all eight analytes")
def comp_04(df, ds):
    chem = df[df["loinc_code"].isin(FEATURES) & df["panel_id"].notna()]
    if chem.empty:
        return []
    out = []
    for (panel_id, pid), g in chem.groupby(["panel_id", "patient_id"]):
        present = set(g["loinc_code"])
        # Only panels that were clearly meant to be chemistry panels (>= 3 analytes) are reported,
        # so a stand-alone glucose test is not listed as "missing seven analytes".
        if MIN_PANEL_ANALYTES <= len(present) < len(FEATURES):
            missing = [PRETTY_NAME[FEATURES[c]].lower() for c in FEATURES if c not in present]
            out.append((f"panel:{int(panel_id)}", pid, "Panel missing: " + ", ".join(missing)))
    return out


@rule("COMP-05", "completeness", "low", "medications", "Medication must have a start date")
def comp_05(df, ds):
    return _rows(df, df["start_date"].isna(), lambda r: f"No start date for {r.get('description') or r['code']}")


@rule("COMP-06", "completeness", "low", "patients", "Patient must have first and last name")
def comp_06(df, ds):
    mask = df["first_name"].isna() | df["last_name"].isna()
    return _rows(df, mask, lambda r: "First or last name missing", "id")


# ============================================================================ plausibility

def _range_rule(id: str, codes: list[str], description: str):
    @rule(id, "plausibility", "high", "lab_results", description)
    def check(df, ds):
        sub = df[df["loinc_code"].isin(codes) & df["value"].notna()]
        if sub.empty:
            return []
        lo = sub["loinc_code"].map(lambda c: PLAUSIBLE_RANGE[c][0])
        hi = sub["loinc_code"].map(lambda c: PLAUSIBLE_RANGE[c][1])
        v = sub["value"].astype(float)
        mask = (v < lo) | (v > hi)
        def d(r):
            lo_, hi_ = PLAUSIBLE_RANGE[r["loinc_code"]]
            name = PRETTY_NAME[FEATURES[r["loinc_code"]]]
            return f"{name} {float(r['value']):g} {r['unit'] or ''} outside {lo_:g}–{hi_:g}".replace("  ", " ")
        return _rows(sub, mask, d)
    return check


_range_rule("PLAU-01", ["2947-0"], "Sodium must lie between 90 and 200 mmol/L")
_range_rule("PLAU-02", ["6298-4"], "Potassium must lie between 1.0 and 10.0 mmol/L")
_range_rule("PLAU-03", ["2339-0"], "Glucose must lie between 10 and 2000 mg/dL")
_range_rule("PLAU-04", ["38483-4"], "Creatinine must lie between 0.1 and 25 mg/dL")
_range_rule("PLAU-05", ["6299-2", "2069-3", "49765-1", "20565-8"],
            "Urea nitrogen, chloride, calcium and CO2 must lie within physiological limits")


def _birth_death(ds: Dataset) -> pd.DataFrame:
    p = ds.get("patients")
    if p is None or p.empty:
        return pd.DataFrame(columns=["patient_id", "birth_date", "death_date"])
    return p[["id", "birth_date", "death_date"]].rename(columns={"id": "patient_id"})


@rule("PLAU-06", "plausibility", "high", "lab_results", "Observation date must not precede birth date")
def plau_06(df, ds):
    m = df.merge(_birth_death(ds), on="patient_id", how="inner")
    if m.empty:
        return []
    obs = _to_ts(m["observed_at"]).dt.date
    birth = pd.to_datetime(m["birth_date"], errors="coerce").dt.date
    mask = birth.notna() & (obs < birth)
    return _rows(m, mask, lambda r: f"Observation dated {pd.Timestamp(r['observed_at']).date()} "
                                    f"is before birth date {r['birth_date']}")


@rule("PLAU-07", "plausibility", "high", "lab_results", "Observation date must not be after death or in the future")
def plau_07(df, ds):
    m = df.merge(_birth_death(ds), on="patient_id", how="left")
    obs = _to_ts(m["observed_at"])
    death = pd.to_datetime(m["death_date"], errors="coerce", utc=True) + pd.Timedelta(days=1)
    now = pd.Timestamp(datetime.now(timezone.utc))
    mask = (obs > now) | (death.notna() & (obs > death))
    return _rows(m, mask, lambda r: f"Observation dated {pd.Timestamp(r['observed_at']).date()} is "
                                    + ("in the future" if pd.Timestamp(r['observed_at']) > now
                                       else f"after death date {r['death_date']}"))


@rule("PLAU-08", "plausibility", "medium", "medications", "Medication stop date must not precede start date")
def plau_08(df, ds):
    s = pd.to_datetime(df["start_date"], errors="coerce")
    e = pd.to_datetime(df["stop_date"], errors="coerce")
    mask = s.notna() & e.notna() & (e < s)
    return _rows(df, mask, lambda r: f"Stop date {r['stop_date']} precedes start date {r['start_date']}")


# ============================================================================ duplicates

def normalise_name(v) -> str:
    """Synthea appends digits to names (e.g. 'Lorenzo669'); strip them and punctuation."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return re.sub(r"[^a-z]", "", str(v).lower())


@rule("DUP-01", "duplicate", "medium", "patients", "Same normalised name, birth date and gender")
def dup_01(df, ds):
    key = (df["first_name"].map(normalise_name) + "|" + df["last_name"].map(normalise_name) + "|"
           + df["birth_date"].astype(str) + "|" + df["gender"].astype(str))
    valid = df["first_name"].notna() & df["last_name"].notna() & df["birth_date"].notna()
    out = []
    for _, g in df[valid].groupby(key[valid]):
        if len(g) < 2:
            continue
        ids = list(g["id"].astype(str))
        first = ids[0]
        for other in ids[1:]:
            out.append((other, other, f"Matches patient {first[:8]}… (name, DOB, gender)"))
    return out


@rule("DUP-02", "duplicate", "low", "lab_results", "Same patient, code, timestamp and value")
def dup_02(df, ds):
    cols = ["patient_id", "loinc_code", "observed_at", "value"]
    d = df.assign(_v=df["value"].astype(str))
    dupmask = d.duplicated(subset=cols[:3] + ["_v"], keep="first")
    firsts = d[~dupmask].set_index(cols[:3] + ["_v"])["id"]
    out = []
    for _, r in d[dupmask].iterrows():
        orig = firsts.get((r["patient_id"], r["loinc_code"], r["observed_at"], r["_v"]))
        out.append((r["id"], r["patient_id"], f"Same code, time and value as #{orig}"))
    return out


@rule("DUP-03", "duplicate", "low", "medications", "Same patient, medication code and start date")
def dup_03(df, ds):
    dupmask = df.duplicated(subset=["patient_id", "code", "start_date"], keep="first") & df["code"].notna()
    return _rows(df, dupmask, lambda r: f"Duplicate prescription of {r.get('description') or r['code']} "
                                        f"starting {r['start_date']}")


# ============================================================================ runner

def run_rules(ds: Dataset, only: set[str] | None = None) -> list[Issue]:
    issues: list[Issue] = []
    for r in RULES:
        if r.check is None or (only and r.id not in only):
            continue
        issues.extend(r.check(ds))
    return issues


def rule_catalogue() -> list[dict]:
    return [{"id": r.id, "category": r.category, "severity": r.severity, "table": r.table,
             "description": r.description, "applied": "during import" if r.check is None else "after import"}
            for r in RULES]


SEVERITY_OF = {r.id: r.severity for r in RULES}
CATEGORY_OF = {r.id: r.category for r in RULES}
SEVERITY_OF["COMP-00"] = "high"
CATEGORY_OF["COMP-00"] = "completeness"
