"""Small Synthea-shaped test data generator (tests only — real data comes from Synthea).

Chemistry values are drawn from correlated distributions so that the autoencoder/forest
have real structure to learn in tests.
"""
from __future__ import annotations

import uuid

import numpy as np
import pandas as pd

from app.constants import CANONICAL_UNIT, FEATURES


def chem_panels(n: int, rng: np.random.Generator) -> np.ndarray:
    k = rng.lognormal(0.0, 0.25, n)                          # latent kidney function
    ckd = rng.random(n) < 0.08
    k[ckd] *= rng.uniform(1.8, 3.5, ckd.sum())
    creat = 0.9 * k * rng.lognormal(0, 0.08, n)
    urea = 14 * k ** 0.9 * rng.lognormal(0, 0.12, n)
    diab = rng.random(n) < 0.15
    glucose = np.where(diab, rng.normal(160, 30, n), rng.normal(92, 9, n))
    sodium = rng.normal(140, 2.2, n)
    chloride = 104 + 0.75 * (sodium - 140) + rng.normal(0, 1.2, n)
    co2 = 25 - 0.3 * (chloride - 104) - 0.8 * (k - 1) + rng.normal(0, 1.4, n)
    potassium = 4.2 + 0.25 * (k - 1) + rng.normal(0, 0.3, n)
    calcium = 9.4 + rng.normal(0, 0.3, n)
    X = np.column_stack([glucose, creat, urea, sodium, potassium, chloride, calcium, co2])
    return np.round(X, 2)


def synthea_frames(n_patients: int = 60, panels_per_patient: tuple[int, int] = (2, 6), seed: int = 0):
    rng = np.random.default_rng(seed)
    pats, encs, obs, meds = [], [], [], []
    for _ in range(n_patients):
        pid = str(uuid.UUID(int=int(rng.integers(0, 2**63)) << 64 | int(rng.integers(0, 2**63))))
        birth = pd.Timestamp("1950-01-01") + pd.Timedelta(days=int(rng.integers(0, 20000)))
        pats.append({"Id": pid, "BIRTHDATE": birth.date().isoformat(), "DEATHDATE": "",
                     "FIRST": f"Name{int(rng.integers(100, 999))}", "LAST": f"Family{int(rng.integers(100, 999))}",
                     "GENDER": rng.choice(["M", "F"])})
        n = int(rng.integers(*panels_per_patient))
        X = chem_panels(n, rng)
        for j in range(n):
            eid = str(uuid.UUID(int=int(rng.integers(0, 2**63)) << 64 | int(rng.integers(0, 2**63))))
            t = pd.Timestamp("2005-01-01") + pd.Timedelta(days=int(rng.integers(0, 7300)),
                                                         minutes=int(rng.integers(0, 1440)))
            ts = t.strftime("%Y-%m-%dT%H:%M:%SZ")
            encs.append({"Id": eid, "PATIENT": pid, "ENCOUNTERCLASS": "ambulatory",
                         "DESCRIPTION": "General examination", "START": ts, "STOP": ts})
            for (code, feat), v in zip(FEATURES.items(), X[j]):
                obs.append({"DATE": ts, "PATIENT": pid, "ENCOUNTER": eid, "CATEGORY": "laboratory", "CODE": code,
                            "DESCRIPTION": feat, "VALUE": str(v), "UNITS": CANONICAL_UNIT[code], "TYPE": "numeric"})
        meds.append({"START": "2020-01-01", "STOP": "", "PATIENT": pid, "PAYER": "", "ENCOUNTER": encs[-1]["Id"],
                     "CODE": "860975", "DESCRIPTION": "metformin 500 MG Oral Tablet"})
    return {"patients": pd.DataFrame(pats), "encounters": pd.DataFrame(encs),
            "observations": pd.DataFrame(obs), "medications": pd.DataFrame(meds)}
