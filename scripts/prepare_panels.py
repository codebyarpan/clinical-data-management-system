"""Build complete chemistry panels from Synthea output and split them by patient (Section 4.2.2).

Usage:
    python scripts/prepare_panels.py --main data/synthea_main/csv --final data/synthea_final/csv
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from _common import ART, write_json
from app.constants import FEATURES
from app.services.panels import build_panels

USECOLS = ["DATE", "PATIENT", "CODE", "VALUE"]


def load_observations(csv_dir: str) -> tuple[pd.DataFrame, int]:
    path = f"{csv_dir}/observations.csv"
    total = 0
    parts = []
    for chunk in pd.read_csv(path, usecols=USECOLS, dtype=str, chunksize=500_000):
        total += len(chunk)
        parts.append(chunk[chunk["CODE"].isin(FEATURES)])
    return pd.concat(parts, ignore_index=True), total


def split_patients(patients: np.ndarray, seed: int = 42, ratios=(0.70, 0.15, 0.15)):
    rng = np.random.default_rng(seed)
    p = np.array(sorted(patients))
    rng.shuffle(p)
    n_train = int(round(ratios[0] * len(p)))
    n_val = int(round(ratios[1] * len(p)))
    return set(p[:n_train]), set(p[n_train:n_train + n_val]), set(p[n_train + n_val:])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--main", default="data/synthea_main/csv")
    ap.add_argument("--final", default="data/synthea_final/csv")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    obs, total_rows = load_observations(args.main)
    n_patients_all = len(pd.read_csv(f"{args.main}/patients.csv", usecols=["Id"]))
    panels = build_panels(obs)
    train_p, val_p, test_p = split_patients(panels["patient_id"].unique(), args.seed)

    summary = {
        "generated_patients": n_patients_all,
        "observation_rows": total_rows,
        "chemistry_observations": len(obs),
        "complete_panels": len(panels),
        "patients_with_complete_panels": int(panels["patient_id"].nunique()),
        "splits": {},
    }
    for name, ids in (("train", train_p), ("val", val_p), ("test", test_p)):
        part = panels[panels["patient_id"].isin(ids)]
        part.to_csv(ART / f"panels_{name}.csv", index=False)
        summary["splits"][name] = {"patients": len(ids), "panels": len(part)}

    fobs, ftotal = load_observations(args.final)
    final = build_panels(fobs)
    overlap = set(final["patient_id"]) & set(panels["patient_id"])
    final = final[~final["patient_id"].isin(overlap)]
    final.to_csv(ART / "panels_final.csv", index=False)
    summary["splits"]["final"] = {"patients": int(final["patient_id"].nunique()), "panels": len(final)}

    write_json(ART / "data_summary.json", summary)
    print("Data summary (use these numbers in Sections 4.2.2 and 5.1.1):")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
