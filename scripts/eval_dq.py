"""Data-quality engine evaluation (Section 5.2.1, Table 5.4).

Known problems are planted into a copy of the Synthea data; the engine's issues are compared
with what was planted. Runs fully in memory (no database needed). Wrong-unit values that the
rules miss are also checked against the anomaly model, if it has been trained.

Usage: python scripts/eval_dq.py --csv data/synthea_main/csv --patients 400
"""
from __future__ import annotations

import argparse
import uuid

import numpy as np
import pandas as pd

from _common import ART, write_json
from app.constants import FEATURE_NAMES, FEATURES
from app.services.dq_rules import run_rules
from app.services.ingestion import standardise
from app.services.panels import build_panels


def load_sample(d: str, n_patients: int, rng) -> dict[str, pd.DataFrame]:
    pats = pd.read_csv(f"{d}/patients.csv", dtype=str, keep_default_na=False, na_values=[""])
    pats = pats.sample(n=min(n_patients, len(pats)), random_state=int(rng.integers(1e9)))
    keep = set(pats["Id"])
    obs = pd.concat(c[c["PATIENT"].isin(keep)] for c in
                    pd.read_csv(f"{d}/observations.csv", dtype=str, chunksize=500_000,
                                keep_default_na=False, na_values=[""]))
    meds = pd.read_csv(f"{d}/medications.csv", dtype=str, keep_default_na=False, na_values=[""])
    meds = meds[meds["PATIENT"].isin(keep)]
    p = standardise(pats, "patients").frame
    lab = standardise(obs, "observations").frame
    lab = lab[lab["value"].notna()].reset_index(drop=True)
    lab.insert(0, "id", np.arange(1, len(lab) + 1))
    lab["panel_id"] = None
    m = standardise(meds, "medications").frame
    m = m.drop_duplicates(subset=["patient_id", "code", "start_date"]).reset_index(drop=True)
    m.insert(0, "id", np.arange(1, len(m) + 1))
    return {"patients": p, "lab_results": lab, "medications": m}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/synthea_main/csv")
    ap.add_argument("--patients", type=int, default=400)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    ds = load_sample(args.csv, args.patients, rng)
    baseline = {(i.rule_id, i.record_id) for i in run_rules(ds)}  # issues already present in clean data
    p, lab, med = ds["patients"].copy(), ds["lab_results"].copy(), ds["medications"].copy()
    planted: dict[str, list[tuple[set[str], str]]] = {}   # type -> [(acceptable rules, record_id)]
    next_lab = int(lab["id"].max()) + 1
    taken: set[int] = set()

    def pick_labs(n, mask=None):
        pool = lab.index[(mask if mask is not None else np.ones(len(lab), bool)) & ~lab.index.isin(taken)]
        idx = rng.choice(pool, size=min(n, len(pool)), replace=False)
        taken.update(int(i) for i in idx)
        return idx

    # duplicate patients (150)
    src = p.sample(n=min(150, len(p)), random_state=1)
    dups = src.copy()
    dups["id"] = [str(uuid.uuid4()) for _ in range(len(dups))]
    dups["first_name"] = dups["first_name"].str.replace(r"\d+$", "", regex=True) + "7"
    p = pd.concat([p, dups], ignore_index=True)
    planted["Duplicate patient records"] = [({"DUP-01"}, i) for i in dups["id"]]

    # duplicate observations (400)
    idx = pick_labs(400)
    d = lab.loc[idx].copy()
    d["id"] = np.arange(next_lab, next_lab + len(d))
    next_lab += len(d)
    lab = pd.concat([lab, d], ignore_index=True)
    taken.update(range(len(lab) - len(d), len(lab)))   # never modify the copies afterwards
    planted["Duplicate observations"] = [({"DUP-02"}, str(i)) for i in d["id"]]

    # missing required fields (300): 100 gender, 100 lab values, 100 medication start dates
    free = p.index[: len(p) - len(dups)].difference(src.index)   # keep duplicate sources intact
    pi = rng.choice(free, size=min(100, len(free)), replace=False)
    p.loc[pi, "gender"] = None
    li = pick_labs(100)
    lab.loc[li, "value"] = None
    mi = rng.choice(med.index, size=min(100, len(med)), replace=False)
    med.loc[mi, "start_date"] = None
    planted["Missing required fields"] = ([({"COMP-01"}, p.at[i, "id"]) for i in pi]
                                          + [({"COMP-02"}, str(lab.at[i, "id"])) for i in li]
                                          + [({"COMP-05"}, str(med.at[i, "id"])) for i in mi])

    # impossible dates (100): observation before birth
    birth = dict(zip(p["id"], pd.to_datetime(p["birth_date"])))
    li = pick_labs(100)
    for i in li:
        lab.at[i, "observed_at"] = pd.Timestamp(birth[lab.at[i, "patient_id"]] - pd.Timedelta(days=400), tz="UTC")
    planted["Impossible dates"] = [({"PLAU-06"}, str(lab.at[i, "id"])) for i in li]

    # out-of-range values (250)
    chem = lab["loinc_code"].isin(FEATURES).to_numpy()
    li = pick_labs(250, chem)
    from app.constants import PLAUSIBLE_RANGE
    for k, i in enumerate(li):
        lo, hi = PLAUSIBLE_RANGE[lab.at[i, "loinc_code"]]
        lab.at[i, "value"] = hi * 1.5 if k % 2 == 0 else lo / 2
    planted["Out-of-range values"] = [({"PLAU-01", "PLAU-02", "PLAU-03", "PLAU-04", "PLAU-05"},
                                       str(lab.at[i, "id"])) for i in li]

    # wrong unit label, value still plausible (200): SI value stored under the conventional unit
    si = {"2339-0": 1 / 18.016, "6299-2": 1 / 2.801, "38483-4": 88.42, "49765-1": 1 / 4.008}
    li = pick_labs(200, lab["loinc_code"].isin(si).to_numpy())
    for i in li:
        lab.at[i, "value"] = round(float(lab.at[i, "value"]) * si[lab.at[i, "loinc_code"]], 2)
    wrong_unit_ids = [str(lab.at[i, "id"]) for i in li]
    planted["Wrong unit label (value plausible)"] = [(None, r) for r in wrong_unit_ids]  # any rule or model

    issues = [i for i in run_rules({"patients": p, "lab_results": lab, "medications": med})
              if (i.rule_id, i.record_id) not in baseline]
    found = {}
    for i in issues:
        found.setdefault(i.record_id, set()).add(i.rule_id)

    # anomaly model for wrong-unit rows the rules missed
    model_hits: set[str] = set()
    try:
        from app.ml.scoring import AnomalyArtifacts
        art = AnomalyArtifacts.load(ART)
        panels = build_panels(lab.assign(observed_at=lab["observed_at"].astype(str)), patient_col="patient_id",
                              time_col="observed_at", code_col="loinc_code", value_col="value")
        flagged = panels[art.score(panels[FEATURE_NAMES].to_numpy(float))["flag_max"]]
        keys = set(zip(flagged["patient_id"], flagged["panel_time"]))
        sub = lab[lab["id"].astype(str).isin(wrong_unit_ids)]
        model_hits = {str(r.id) for r in sub.itertuples() if (r.patient_id, str(r.observed_at)) in keys}
    except FileNotFoundError:
        print("(anomaly artifacts not found — wrong-unit detection uses rules only)")

    rows = []
    for kind, items in planted.items():
        if kind.startswith("Wrong unit"):
            det = sum(1 for _, r in items if r in found or r in model_hits)
        else:
            det = sum(1 for ok, r in items if found.get(r, set()) & ok)
        rows.append({"Problem type": kind, "Inserted": len(items), "Detected": det,
                     "Rate": f"{100 * det / max(1, len(items)):.1f}%"})
    table = pd.DataFrame(rows).set_index("Problem type")
    write_json(ART / "dq_eval.json", rows)
    print("\nTable 5.4 – Detection of inserted data-quality problems\n")
    print(table.to_markdown())
    wu = planted["Wrong unit label (value plausible)"]
    print(f"\nWrong-unit rows caught by rules: {sum(1 for _, r in wu if r in found)}, "
          f"by the anomaly model only: {sum(1 for _, r in wu if r in model_hits and r not in found)}")


if __name__ == "__main__":
    main()
