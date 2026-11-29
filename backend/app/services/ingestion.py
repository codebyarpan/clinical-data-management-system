"""File parsing and standardisation (Section 4.2.3).

Accepts Synthea-style CSV exports, CSVs that already use our internal column names, and
FHIR R4 Bundles (JSON). Produces clean pandas DataFrames in a fixed internal shape plus a
rejection report. Nothing here touches the database, so it is fully unit-testable.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .units import normalise_unit

# Internal column layout per entity.
COLUMNS: dict[str, list[str]] = {
    "patients": ["id", "first_name", "last_name", "birth_date", "death_date", "gender"],
    "encounters": ["id", "patient_id", "encounter_class", "description", "start_time", "end_time"],
    "observations": ["patient_id", "encounter_id", "loinc_code", "description", "value", "unit", "observed_at"],
    "medications": ["patient_id", "encounter_id", "code", "description", "start_date", "stop_date"],
    "conditions": ["patient_id", "encounter_id", "code", "description", "start_date", "stop_date"],
    "notes": ["patient_id", "encounter_id", "note_type", "note_date", "author", "body"],
}

# Synthea CSV column -> internal column
SYNTHEA_MAP: dict[str, dict[str, str]] = {
    "patients": {"Id": "id", "FIRST": "first_name", "LAST": "last_name", "BIRTHDATE": "birth_date",
                 "DEATHDATE": "death_date", "GENDER": "gender"},
    "encounters": {"Id": "id", "PATIENT": "patient_id", "ENCOUNTERCLASS": "encounter_class",
                   "DESCRIPTION": "description", "START": "start_time", "STOP": "end_time"},
    "observations": {"PATIENT": "patient_id", "ENCOUNTER": "encounter_id", "CODE": "loinc_code",
                     "DESCRIPTION": "description", "VALUE": "value", "UNITS": "unit", "DATE": "observed_at"},
    "medications": {"PATIENT": "patient_id", "ENCOUNTER": "encounter_id", "CODE": "code",
                    "DESCRIPTION": "description", "START": "start_date", "STOP": "stop_date"},
    "conditions": {"PATIENT": "patient_id", "ENCOUNTER": "encounter_id", "CODE": "code",
                   "DESCRIPTION": "description", "START": "start_date", "STOP": "stop_date"},
}

REQUIRED = {  # a row missing any of these cannot be stored at all
    "patients": ["id"],
    "encounters": ["id", "patient_id"],
    "observations": ["patient_id", "loinc_code", "observed_at"],
    "medications": ["patient_id"],
    "conditions": ["patient_id"],
    "notes": ["patient_id", "body"],
}
DATETIME_COLS = {"start_time", "end_time", "observed_at"}
DATE_COLS = {"birth_date", "death_date", "start_date", "stop_date", "note_date"}
UUID_COLS = {"id", "patient_id", "encounter_id"}


@dataclass
class Rejection:
    row: int
    rule_id: str
    reason: str

    def as_dict(self) -> dict:
        return {"row": self.row, "rule_id": self.rule_id, "reason": self.reason}


@dataclass
class ParseResult:
    entity: str
    frame: pd.DataFrame
    rows_total: int
    converted: int = 0
    rejections: list[Rejection] = field(default_factory=list)
    unit_issues: list[int] = field(default_factory=list)  # row positions kept with unconvertible units

    @property
    def rows_rejected(self) -> int:
        return len(self.rejections)

    @property
    def rows_accepted(self) -> int:
        return len(self.frame)


class SchemaError(ValueError):
    """The file as a whole does not match any supported layout (rejected before import)."""


# ----------------------------------------------------------------------------- helpers

def _is_uuid(v) -> bool:
    try:
        uuid.UUID(str(v))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and np.isnan(v)) or (isinstance(v, str) and v.strip() == "")


MED_ONLY_COLUMNS = {"PAYER", "BASE_COST", "DISPENSES", "TOTALCOST", "PAYER_COVERAGE"}


def detect_entity(columns: list[str], filename: str | None = None) -> tuple[str, dict[str, str] | None]:
    """Guess the entity from column names (and the file name, when it names an entity).

    Synthea's medications.csv and conditions.csv share their core columns, so they are told
    apart by the file name or by medication-only columns such as PAYER / DISPENSES.
    """
    cols = set(columns)
    hint = None
    if filename:
        stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower()
        hint = next((e for e in COLUMNS if e in stem or (e == "observations" and "lab" in stem)), None)
    matches = [e for e, m in SYNTHEA_MAP.items() if set(m).issubset(cols)]
    if matches:
        if hint in matches:
            return hint, SYNTHEA_MAP[hint]
        if {"medications", "conditions"} <= set(matches):
            entity = "medications" if cols & MED_ONLY_COLUMNS else "conditions"
            return entity, SYNTHEA_MAP[entity]
        return matches[0], SYNTHEA_MAP[matches[0]]
    if hint and set(REQUIRED[hint]).issubset(cols):
        return hint, None
    for entity, internal in COLUMNS.items():
        if set(REQUIRED[entity]).issubset(cols) and len(cols & set(internal)) >= max(2, len(internal) - 2):
            return entity, None
    raise SchemaError("Columns do not match any supported file layout "
                      f"(patients, encounters, observations, medications, conditions, notes): {sorted(cols)[:12]}")


GENDER_MAP = {"m": "M", "male": "M", "f": "F", "female": "F"}


def _gender(v):
    if _blank(v):
        return None
    s = str(v).strip().lower()
    return GENDER_MAP.get(s, s[:1].upper())


# ----------------------------------------------------------------------------- core

def standardise(df: pd.DataFrame, entity: str | None = None, mapping: dict[str, str] | None = None,
                lab_only: bool = True, filename: str | None = None) -> ParseResult:
    """Map columns, parse dates, convert units and split accepted rows from rejected ones."""
    if entity is None:
        entity, mapping = detect_entity(list(df.columns), filename)
    elif mapping is None and entity in SYNTHEA_MAP and set(SYNTHEA_MAP[entity]).issubset(df.columns):
        mapping = SYNTHEA_MAP[entity]
    if mapping:
        df = df.rename(columns=mapping)
    missing = [c for c in REQUIRED[entity] if c not in df.columns]
    if missing:
        raise SchemaError(f"{entity} file is missing required column(s): {missing}")

    if entity == "observations" and lab_only and "CATEGORY" in df.columns:
        df = df[df["CATEGORY"].fillna("").str.lower().isin(["laboratory", "vital-signs"])]
    if entity == "observations" and "TYPE" in df.columns:
        df = df[df["TYPE"].fillna("numeric").str.lower() == "numeric"]

    cols = COLUMNS[entity]
    df = df.reindex(columns=cols).reset_index(drop=True)
    total = len(df)
    rejections: list[Rejection] = []
    bad = np.zeros(total, dtype=bool)

    # required fields
    for c in REQUIRED[entity]:
        miss = df[c].map(_blank).to_numpy()
        for i in np.flatnonzero(miss & ~bad):
            rejections.append(Rejection(int(i), "COMP-00", f"Required field '{c}' is empty"))
        bad |= miss

    # identifiers must be UUIDs (CONF-01)
    for c in UUID_COLS & set(cols):
        vals = df[c]
        invalid = (~vals.map(_blank)) & (~vals.map(_is_uuid))
        invalid = invalid.to_numpy()
        for i in np.flatnonzero(invalid & ~bad):
            rejections.append(Rejection(int(i), "CONF-01", f"'{c}' is not a valid identifier: {df.at[i, c]!r}"))
        bad |= invalid
        df[c] = vals.map(lambda v: None if _blank(v) or not _is_uuid(v) else str(uuid.UUID(str(v))))

    # dates (CONF-03)
    for c in (DATETIME_COLS | DATE_COLS) & set(cols):
        raw = df[c]
        parsed = pd.to_datetime(raw.where(~raw.map(_blank)), errors="coerce", utc=True, format="mixed")
        invalid = ((~raw.map(_blank)) & parsed.isna()).to_numpy()
        for i in np.flatnonzero(invalid & ~bad):
            rejections.append(Rejection(int(i), "CONF-03", f"'{c}' is not a valid date: {raw.iat[i]!r}"))
        bad |= invalid
        df[c] = parsed if c in DATETIME_COLS else parsed.dt.date

    converted = 0
    unit_issues: list[int] = []
    if entity == "observations":
        converted, unit_issues = _standardise_values(df, bad, rejections)

    if entity == "patients":
        df["gender"] = df["gender"].map(_gender)
    if entity == "encounters":
        df["encounter_class"] = df["encounter_class"].map(lambda v: None if _blank(v) else str(v).strip().lower())

    for c in ("first_name", "last_name", "description", "note_type", "author", "code"):
        if c in df.columns:
            df[c] = df[c].map(lambda v: None if _blank(v) else str(v).strip())

    keep = ~bad
    unit_issues = [i for i in unit_issues if keep[i]]
    # translate unit-issue row positions into positions within the accepted frame
    new_pos = np.cumsum(keep) - 1
    unit_issues = [int(new_pos[i]) for i in unit_issues]
    out = df[keep].reset_index(drop=True)
    out = out.astype(object).where(pd.notna(out), None)
    rejections.sort(key=lambda r: r.row)
    return ParseResult(entity, out, total, converted, rejections, unit_issues)


def _standardise_values(df: pd.DataFrame, bad: np.ndarray, rejections: list[Rejection]) -> tuple[int, list[int]]:
    """Vectorised numeric parsing + unit conversion for observations (fast on millions of rows)."""
    from ..constants import CANONICAL_UNIT
    from .units import FACTORS

    df["loinc_code"] = df["loinc_code"].astype(str).str.strip()
    raw = df["value"]
    blank = raw.map(_blank).to_numpy()
    num = pd.to_numeric(raw.where(~blank).astype(str).str.strip().where(~blank), errors="coerce")
    nonnum = (~blank) & num.isna().to_numpy()
    for i in np.flatnonzero(nonnum & ~bad):
        rejections.append(Rejection(int(i), "CONF-04", f"Value is not numeric: {raw.iat[i]!r}"))
    bad |= nonnum

    uniq = {u: normalise_unit(None if _blank(u) else u) for u in df["unit"].unique()}
    units = df["unit"].map(uniq)
    canonical = df["loinc_code"].map(CANONICAL_UNIT)
    has_canon = canonical.notna().to_numpy()
    same = (units == canonical).to_numpy() | (units == "").to_numpy()
    need = has_canon & ~same
    factors = np.full(len(df), np.nan)
    idx = np.flatnonzero(need)
    for i in idx:
        f = FACTORS.get((df["loinc_code"].iat[i], units.iat[i]))
        if f is not None:
            factors[i] = f
    convertible = need & ~np.isnan(factors)
    unconvertible = need & np.isnan(factors)

    values = num.to_numpy(dtype=float, na_value=np.nan).copy()
    values[convertible] = np.round(values[convertible] * factors[convertible], 4)
    out_units = units.to_numpy(dtype=object).copy()
    out_units[has_canon & (same | convertible)] = canonical.to_numpy(dtype=object)[has_canon & (same | convertible)]
    df["value"] = [None if np.isnan(v) else float(v) for v in values]
    df["unit"] = out_units
    converted = int((convertible & ~np.isnan(values) & ~bad).sum())
    return converted, [int(i) for i in np.flatnonzero(unconvertible)]


def read_csv_bytes(data: bytes) -> pd.DataFrame:
    return pd.read_csv(io.BytesIO(data), dtype=str, keep_default_na=False, na_values=[""])


# ----------------------------------------------------------------------------- FHIR

def _ref_id(ref: str | None) -> str | None:
    if not ref:
        return None
    m = re.search(r"([0-9a-fA-F-]{36})$", ref)
    return m.group(1) if m else ref.split("/")[-1].replace("urn:uuid:", "")


def parse_fhir_bundle(data: bytes | str | dict) -> dict[str, pd.DataFrame]:
    """Flatten a FHIR R4 Bundle into raw internal-layout frames (before standardise)."""
    bundle = data if isinstance(data, dict) else json.loads(data)
    if bundle.get("resourceType") != "Bundle":
        raise SchemaError("JSON file is not a FHIR Bundle")
    rows: dict[str, list[dict]] = {k: [] for k in COLUMNS}
    for entry in bundle.get("entry", []):
        r = entry.get("resource", {})
        t = r.get("resourceType")
        if t == "Patient":
            name = (r.get("name") or [{}])[0]
            rows["patients"].append({
                "id": r.get("id"), "first_name": " ".join(name.get("given", [])) or None,
                "last_name": name.get("family"), "birth_date": r.get("birthDate"),
                "death_date": (r.get("deceasedDateTime") or "")[:10] or None, "gender": r.get("gender")})
        elif t == "Encounter":
            period = r.get("period", {})
            klass = r.get("class", {})
            rows["encounters"].append({
                "id": r.get("id"), "patient_id": _ref_id(r.get("subject", {}).get("reference")),
                "encounter_class": klass.get("code") if isinstance(klass, dict) else None,
                "description": ((r.get("type") or [{}])[0].get("text")),
                "start_time": period.get("start"), "end_time": period.get("end")})
        elif t == "Observation":
            coding = next((c for c in r.get("code", {}).get("coding", []) if "loinc" in c.get("system", "")),
                          (r.get("code", {}).get("coding") or [{}])[0])
            vq = r.get("valueQuantity")
            if vq is None:
                continue
            rows["observations"].append({
                "patient_id": _ref_id(r.get("subject", {}).get("reference")),
                "encounter_id": _ref_id(r.get("encounter", {}).get("reference")),
                "loinc_code": coding.get("code"), "description": coding.get("display"),
                "value": vq.get("value"), "unit": vq.get("unit") or vq.get("code"),
                "observed_at": r.get("effectiveDateTime") or r.get("issued")})
        elif t in ("MedicationRequest", "MedicationStatement"):
            cc = r.get("medicationCodeableConcept", {})
            coding = (cc.get("coding") or [{}])[0]
            rows["medications"].append({
                "patient_id": _ref_id(r.get("subject", {}).get("reference")),
                "encounter_id": _ref_id(r.get("encounter", {}).get("reference")),
                "code": coding.get("code"), "description": coding.get("display") or cc.get("text"),
                "start_date": (r.get("authoredOn") or "")[:10] or None, "stop_date": None})
        elif t == "Condition":
            coding = (r.get("code", {}).get("coding") or [{}])[0]
            rows["conditions"].append({
                "patient_id": _ref_id(r.get("subject", {}).get("reference")),
                "encounter_id": _ref_id(r.get("encounter", {}).get("reference")),
                "code": coding.get("code"), "description": coding.get("display"),
                "start_date": (r.get("onsetDateTime") or "")[:10] or None,
                "stop_date": (r.get("abatementDateTime") or "")[:10] or None})
        elif t == "DocumentReference":
            import base64
            att = ((r.get("content") or [{}])[0]).get("attachment", {})
            body = base64.b64decode(att["data"]).decode("utf-8", "replace") if att.get("data") else None
            rows["notes"].append({
                "patient_id": _ref_id(r.get("subject", {}).get("reference")),
                "encounter_id": _ref_id(((r.get("context") or {}).get("encounter") or [{}])[0].get("reference")),
                "note_type": (r.get("type", {}).get("coding") or [{}])[0].get("display") or "Clinical note",
                "note_date": (r.get("date") or "")[:10] or None, "author": None, "body": body})
    return {k: pd.DataFrame(v, columns=COLUMNS[k]) for k, v in rows.items() if v}
