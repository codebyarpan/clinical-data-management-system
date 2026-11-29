"""Laboratory panel construction (Section 3.2.3 / Listing 4.2).

One model input = one complete basic chemistry panel (all eight analytes measured for the
same patient at the same timestamp), not one patient.
"""
from __future__ import annotations

import pandas as pd

from ..constants import FEATURE_NAMES, FEATURES


def build_panels(obs: pd.DataFrame, complete_only: bool = True,
                 patient_col: str = "PATIENT", time_col: str = "DATE",
                 code_col: str = "CODE", value_col: str = "VALUE") -> pd.DataFrame:
    """Pivot raw observations into one row per (patient, timestamp) with eight feature columns.

    Works on Synthea's observations.csv columns by default; pass column names for other layouts.
    """
    chem = obs[obs[code_col].isin(FEATURES)].copy()
    chem["VALUE_NUM"] = pd.to_numeric(chem[value_col], errors="coerce")
    chem["feature"] = chem[code_col].map(FEATURES)
    panels = chem.pivot_table(index=[patient_col, time_col], columns="feature",
                              values="VALUE_NUM", aggfunc="first")
    panels = panels.reindex(columns=FEATURE_NAMES)
    if complete_only:
        panels = panels.dropna(subset=FEATURE_NAMES)
    panels = panels.reset_index().rename(columns={patient_col: "patient_id", time_col: "panel_time"})
    panels.columns.name = None
    return panels


# SQL used by the import service to (re)build panels inside the database.
FEATURE_CODES_SQL = "(" + ",".join(f"'{c}'" for c in FEATURES) + ")"

UPSERT_PANELS_SQL = f"""
INSERT INTO lab_panels (patient_id, panel_time, is_complete)
SELECT patient_id, observed_at, COUNT(DISTINCT loinc_code) = {len(FEATURES)}
FROM lab_results
WHERE loinc_code IN {FEATURE_CODES_SQL} AND value IS NOT NULL
  AND (CAST(:pids AS uuid[]) IS NULL OR patient_id = ANY(CAST(:pids AS uuid[])))
GROUP BY patient_id, observed_at
ON CONFLICT (patient_id, panel_time) DO UPDATE SET is_complete = EXCLUDED.is_complete
"""

LINK_RESULTS_SQL = f"""
UPDATE lab_results r SET panel_id = p.id
FROM lab_panels p
WHERE r.patient_id = p.patient_id AND r.observed_at = p.panel_time
  AND r.loinc_code IN {FEATURE_CODES_SQL} AND r.panel_id IS DISTINCT FROM p.id
  AND (CAST(:pids AS uuid[]) IS NULL OR r.patient_id = ANY(CAST(:pids AS uuid[])))
"""

# One row per complete panel with the eight values in model order.
PANEL_MATRIX_SQL = f"""
SELECT p.id AS panel_id, p.patient_id, p.panel_time,
{",".join(f"  MAX(CASE WHEN r.loinc_code = '{c}' THEN r.value END)::float AS {n}" for c, n in FEATURES.items())}
FROM lab_panels p JOIN lab_results r ON r.panel_id = p.id
WHERE p.is_complete
  AND (CAST(:pids AS uuid[]) IS NULL OR p.patient_id = ANY(CAST(:pids AS uuid[])))
GROUP BY p.id, p.patient_id, p.panel_time
"""
