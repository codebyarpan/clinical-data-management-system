"""Clinical constants shared by ingestion, data-quality checks, panels and the agent."""
from __future__ import annotations

# The eight basic-chemistry analytes used as model features (Table 3.3 of the report).
# Order matters: it is the column order of every model input.
FEATURES: dict[str, str] = {
    "2339-0": "glucose",
    "38483-4": "creatinine",
    "6299-2": "urea_nitrogen",
    "2947-0": "sodium",
    "6298-4": "potassium",
    "2069-3": "chloride",
    "49765-1": "calcium",
    "20565-8": "co2",
}
FEATURE_NAMES: list[str] = list(FEATURES.values())
CODE_BY_FEATURE: dict[str, str] = {v: k for k, v in FEATURES.items()}

CANONICAL_UNIT: dict[str, str] = {
    "2339-0": "mg/dL",
    "38483-4": "mg/dL",
    "6299-2": "mg/dL",
    "2947-0": "mmol/L",
    "6298-4": "mmol/L",
    "2069-3": "mmol/L",
    "49765-1": "mg/dL",
    "20565-8": "mmol/L",
}

PRETTY_NAME: dict[str, str] = {
    "glucose": "Glucose",
    "creatinine": "Creatinine",
    "urea_nitrogen": "Urea nitrogen",
    "sodium": "Sodium",
    "potassium": "Potassium",
    "chloride": "Chloride",
    "calcium": "Calcium",
    "co2": "Total CO2",
}

# Physiologically *possible* limits (plausibility rules). Deliberately wide: they catch
# impossible entries, not abnormal-but-real results.
PLAUSIBLE_RANGE: dict[str, tuple[float, float]] = {
    "2947-0": (90, 200),      # sodium mmol/L          (PLAU-01)
    "6298-4": (1.0, 10.0),    # potassium mmol/L       (PLAU-02)
    "2339-0": (10, 2000),     # glucose mg/dL          (PLAU-03)
    "38483-4": (0.1, 25),     # creatinine mg/dL       (PLAU-04)
    "6299-2": (1, 300),       # urea nitrogen mg/dL    (PLAU-05)
    "2069-3": (50, 150),      # chloride mmol/L        (PLAU-05)
    "49765-1": (3, 20),       # calcium mg/dL          (PLAU-05)
    "20565-8": (3, 60),       # total CO2 mmol/L       (PLAU-05)
}

# Extra analytes the agent can answer exact-value questions about (not model features).
EXTRA_ANALYTES: dict[str, str] = {
    "18262-6": "LDL cholesterol",
    "2093-3": "Total cholesterol",
    "2085-9": "HDL cholesterol",
    "2571-8": "Triglycerides",
    "4548-4": "HbA1c",
    "718-7": "Hemoglobin",
    "6690-2": "White blood cell count",
    "777-3": "Platelet count",
    "33914-3": "eGFR",
    "8480-6": "Systolic blood pressure",
    "8462-4": "Diastolic blood pressure",
    "29463-7": "Body weight",
    "39156-5": "BMI",
}

ENCOUNTER_CLASSES = {"ambulatory", "wellness", "outpatient", "inpatient", "emergency",
                     "urgentcare", "home", "hospice", "snf", "virtual"}

ROLES = ("admin", "data_manager", "clinician", "researcher")
