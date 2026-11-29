"""Synthetic corruption experiment (Section 4.2.7, Equation 4.1).

One analyte in each eligible panel is multiplied or divided by ten (a misplaced decimal
point or unit error). Eligible panels are those NOT flagged before corruption by the
scoring methods being compared. Detection rate is averaged per patient, then across
patients, so patients with many panels do not dominate.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..constants import FEATURE_NAMES, PRETTY_NAME

# (feature, factor, label) — the eight changes of Table 5.2
CHANGES: list[tuple[str, float, str]] = [
    ("urea_nitrogen", 0.1, "Urea nitrogen ÷ 10"),
    ("urea_nitrogen", 10.0, "Urea nitrogen × 10"),
    ("creatinine", 10.0, "Creatinine × 10"),
    ("creatinine", 0.1, "Creatinine ÷ 10"),
    ("glucose", 10.0, "Glucose × 10"),
    ("calcium", 0.1, "Calcium ÷ 10"),
    ("potassium", 10.0, "Potassium × 10"),
    ("sodium", 0.1, "Sodium ÷ 10"),
]

Flagger = Callable[[np.ndarray], np.ndarray]  # raw panels -> boolean flags


def patient_weighted_rate(flags: np.ndarray, patient_ids: np.ndarray) -> float:
    """DR = (1/|P|) Σ_p d_p / n_p   (Equation 4.1)."""
    if len(flags) == 0:
        return float("nan")
    df = pd.DataFrame({"p": patient_ids, "f": flags.astype(float)})
    return float(df.groupby("p")["f"].mean().mean())


@dataclass
class ExperimentResult:
    table: pd.DataFrame            # rows = changes, columns = methods (detection rate in %)
    eligible_panels: int
    eligible_patients: int


def run(X_raw: np.ndarray, patient_ids: np.ndarray, flaggers: dict[str, Flagger],
        changes: list[tuple[str, float, str]] = CHANGES) -> ExperimentResult:
    X_raw = np.asarray(X_raw, dtype=np.float64)
    patient_ids = np.asarray(patient_ids)
    base = np.zeros(len(X_raw), dtype=bool)
    for f in flaggers.values():
        base |= f(X_raw)
    eligible = ~base
    Xe, pe = X_raw[eligible], patient_ids[eligible]
    rows = []
    for feature, factor, label in changes:
        j = FEATURE_NAMES.index(feature)
        Xc = Xe.copy()
        Xc[:, j] *= factor
        row = {"change": label}
        for name, f in flaggers.items():
            row[name] = round(100 * patient_weighted_rate(f(Xc), pe), 1)
        rows.append(row)
    return ExperimentResult(pd.DataFrame(rows).set_index("change"), int(eligible.sum()), int(len(set(pe))))


def top_feature_accuracy(X_raw: np.ndarray, top_index_fn: Callable[[np.ndarray], np.ndarray],
                         flag_fn: Flagger) -> pd.DataFrame:
    """For each change: among flagged corrupted panels, how often the reported top analyte is the
    corrupted one. Not in the report's tables, but useful when explaining feature-max scoring."""
    rows = []
    base = flag_fn(X_raw)
    Xe = X_raw[~base]
    for feature, factor, label in CHANGES:
        j = FEATURE_NAMES.index(feature)
        Xc = Xe.copy()
        Xc[:, j] *= factor
        fl = flag_fn(Xc)
        top = top_index_fn(Xc)
        acc = float((top[fl] == j).mean()) if fl.any() else float("nan")
        rows.append({"change": label, "flagged": int(fl.sum()),
                     "top_analyte_correct_%": round(100 * acc, 1),
                     "analyte": PRETTY_NAME[feature]})
    return pd.DataFrame(rows).set_index("change")
