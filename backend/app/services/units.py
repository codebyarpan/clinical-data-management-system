"""Unit standardisation for laboratory analytes (Section 3.2.1).

Every model feature has one canonical unit. Values reported in another known unit are
converted; values in an unknown unit are kept as reported and flagged by rule CONF-05.
"""
from __future__ import annotations

from ..constants import CANONICAL_UNIT


class UnitError(ValueError):
    pass


def normalise_unit(unit: str | None) -> str:
    if unit is None:
        return ""
    u = str(unit).strip().replace("µ", "u").replace("μ", "u")
    low = u.lower().replace(" ", "")
    aliases = {
        "mg/dl": "mg/dL", "mg/100ml": "mg/dL",
        "mmol/l": "mmol/L", "meq/l": "mEq/L", "umol/l": "umol/L",
        "g/dl": "g/dL", "g/l": "g/L",
    }
    return aliases.get(low, u)


# (loinc_code, source_unit) -> multiplication factor to reach the canonical unit
FACTORS: dict[tuple[str, str], float] = {
    # glucose: mmol/L -> mg/dL
    ("2339-0", "mmol/L"): 18.016,
    # creatinine: umol/L -> mg/dL
    ("38483-4", "umol/L"): 1 / 88.42,
    # urea nitrogen: mmol/L (urea) -> mg/dL (BUN)
    ("6299-2", "mmol/L"): 2.801,
    # calcium: mmol/L -> mg/dL ; mEq/L -> mg/dL
    ("49765-1", "mmol/L"): 4.008,
    ("49765-1", "mEq/L"): 2.004,
    # monovalent ions: mEq/L == mmol/L
    ("2947-0", "mEq/L"): 1.0,
    ("6298-4", "mEq/L"): 1.0,
    ("2069-3", "mEq/L"): 1.0,
    ("20565-8", "mEq/L"): 1.0,
}


def to_canonical(code: str, value: float | None, unit: str | None) -> tuple[float | None, str, bool]:
    """Return (value, unit, converted). Codes without a canonical unit pass through unchanged.

    Raises UnitError when the code has a canonical unit but the given unit cannot be converted.
    """
    u = normalise_unit(unit)
    canonical = CANONICAL_UNIT.get(code)
    if canonical is None:
        return value, u, False
    if u == canonical or u == "":
        return value, canonical, False
    factor = FACTORS.get((code, u))
    if factor is None:
        raise UnitError(f"Unit '{unit}' cannot be converted to {canonical} for LOINC {code}")
    if value is None:
        return None, canonical, True
    return round(float(value) * factor, 4), canonical, True
