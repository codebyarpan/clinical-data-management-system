"""Generate free-text clinical notes from Synthea's structured records.

Synthea's CSV export has no free-text notes, so this script writes one note per selected
encounter from the encounter's reason, active conditions, vitals, lab results, new diagnoses
and medication changes. The notes are synthetic, like the rest of the data.

Usage:  python scripts/make_notes.py --csv data/synthea_main/csv --per-patient 8
Output: <csv>/notes.csv (columns: patient_id, encounter_id, note_type, note_date, author, body)
"""
from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from _common import ROOT  # noqa: F401  (sets sys.path)
from app.constants import FEATURES, PRETTY_NAME

NOTE_TYPE = {"wellness": "Annual wellness visit note", "ambulatory": "Outpatient progress note",
             "outpatient": "Outpatient clinic note", "inpatient": "Discharge summary",
             "emergency": "Emergency department note", "urgentcare": "Urgent care note"}
SPECIALTY = [("cardi", "Cardiology"), ("diabet", "Endocrinology"), ("renal", "Nephrology"), ("kidney", "Nephrology"),
             ("asthma", "Pulmonology"), ("copd", "Pulmonology"), ("prenatal", "Obstetrics"), ("pregnan", "Obstetrics"),
             ("depress", "Psychiatry"), ("anxiety", "Psychiatry"), ("hypertens", "Cardiology")]
DOCTORS = ["Dr. A. Mehta", "Dr. S. Iyer", "Dr. R. Kapoor", "Dr. P. Nair", "Dr. L. Fernandes", "Dr. K. Rao",
           "Dr. M. Sharma", "Dr. J. Thomas", "Dr. N. Verma", "Dr. D. Banerjee"]
VITALS = {"8480-6": ("BP systolic", "mmHg"), "8462-4": ("BP diastolic", "mmHg"), "29463-7": ("weight", "kg"),
          "39156-5": ("BMI", "kg/m2"), "8867-4": ("heart rate", "/min"), "8310-5": ("temperature", "°C")}
LABS_OF_INTEREST = {**{c: PRETTY_NAME[f] for c, f in FEATURES.items()},
                    "4548-4": "HbA1c", "18262-6": "LDL cholesterol", "2093-3": "Total cholesterol",
                    "2085-9": "HDL cholesterol", "2571-8": "Triglycerides", "718-7": "Hemoglobin",
                    "33914-3": "eGFR", "6690-2": "WBC count"}

OPENERS = ["Patient seen today for {r}.", "Seen in clinic for {r}.", "Presents for {r}.",
           "Attended for {r}.", "Reviewed today; visit reason: {r}."]
HISTORY = ["Patient reports feeling generally well.", "No new complaints since the last visit.",
           "Reports mild fatigue over the past few weeks.", "Denies chest pain, shortness of breath or palpitations.",
           "Reports adherence to current medications.", "Sleep and appetite are reported as normal."]
FOLLOW = ["Review in three months.", "Follow up in six weeks with repeat bloods.", "Return if symptoms worsen.",
          "Routine follow-up in twelve months.", "Repeat chemistry panel at next visit."]


def fmt(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:.1f}".rstrip("0").rstrip(".")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default="data/synthea_main/csv")
    ap.add_argument("--per-patient", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    rng = np.random.default_rng(args.seed)
    d = args.csv

    enc = pd.read_csv(f"{d}/encounters.csv", dtype=str, usecols=lambda c: c in
                      {"Id", "START", "PATIENT", "ENCOUNTERCLASS", "DESCRIPTION", "REASONDESCRIPTION"})
    enc = enc[enc["ENCOUNTERCLASS"].isin(NOTE_TYPE)].copy()
    enc["START_TS"] = pd.to_datetime(enc["START"], utc=True)
    enc = enc.sort_values("START_TS").groupby("PATIENT").tail(args.per_patient)
    keep = set(enc["Id"])

    cond = pd.read_csv(f"{d}/conditions.csv", dtype=str)
    med = pd.read_csv(f"{d}/medications.csv", dtype=str)
    obs_parts = []
    for chunk in pd.read_csv(f"{d}/observations.csv", dtype=str, chunksize=500_000,
                             usecols=["ENCOUNTER", "CODE", "VALUE", "UNITS"]):
        obs_parts.append(chunk[chunk["ENCOUNTER"].isin(keep) & chunk["CODE"].isin(set(VITALS) | set(LABS_OF_INTEREST))])
    obs = pd.concat(obs_parts).groupby("ENCOUNTER")

    cond["START_D"] = pd.to_datetime(cond["START"], errors="coerce")
    cond["STOP_D"] = pd.to_datetime(cond["STOP"], errors="coerce")
    cond_by_pat = dict(tuple(cond.groupby("PATIENT")))
    cond_by_enc = dict(tuple(cond[cond["ENCOUNTER"].isin(keep)].groupby("ENCOUNTER")))
    med_start = dict(tuple(med[med["ENCOUNTER"].isin(keep)].groupby("ENCOUNTER")))

    rows = []
    for e in enc.itertuples():
        date = e.START_TS.date()
        reason = e.REASONDESCRIPTION if isinstance(e.REASONDESCRIPTION, str) and e.REASONDESCRIPTION else e.DESCRIPTION
        reason = (reason or "review").rstrip(".").lower()
        ntype = NOTE_TYPE[e.ENCOUNTERCLASS]
        spec = next((s for k, s in SPECIALTY if k in reason), None)
        if spec and e.ENCOUNTERCLASS in ("ambulatory", "outpatient"):
            ntype = f"{spec} clinic note"

        parts = [f"{ntype} — {date.isoformat()}", rng.choice(OPENERS).format(r=reason), rng.choice(HISTORY)]

        pc = cond_by_pat.get(e.PATIENT)
        if pc is not None:
            ts = pd.Timestamp(date)
            active = pc[(pc["START_D"] <= ts) & (pc["STOP_D"].isna() | (pc["STOP_D"] > ts))]
            active = [c for c in active["DESCRIPTION"].dropna().unique() if "(finding)" not in c or "disorder" in c][:6]
            if active:
                parts.append("Known conditions: " + "; ".join(a.replace(" (disorder)", "") for a in active) + ".")

        if e.Id in obs.groups:
            o = obs.get_group(e.Id)
            vit = {c: (v, u) for c, v, u in zip(o["CODE"], o["VALUE"], o["UNITS"]) if c in VITALS}
            v_txt = []
            if "8480-6" in vit and "8462-4" in vit:
                v_txt.append(f"blood pressure {fmt(vit['8480-6'][0])}/{fmt(vit['8462-4'][0])} mmHg")
            for c in ("8867-4", "29463-7", "39156-5", "8310-5"):
                if c in vit:
                    v_txt.append(f"{VITALS[c][0]} {fmt(vit[c][0])} {VITALS[c][1]}")
            if v_txt:
                parts.append("On examination: " + ", ".join(v_txt) + ".")
            labs = [(LABS_OF_INTEREST[c], v, u) for c, v, u in zip(o["CODE"], o["VALUE"], o["UNITS"])
                    if c in LABS_OF_INTEREST]
            if labs:
                parts.append("Results today: " + ", ".join(f"{n} {fmt(v)} {u}" for n, v, u in labs[:10]) + ".")

        new = cond_by_enc.get(e.Id)
        if new is not None and len(new):
            dx = [c.replace(" (disorder)", "").replace(" (finding)", "") for c in new["DESCRIPTION"].dropna().unique()]
            parts.append("Assessment: new diagnosis of " + "; ".join(dx[:4]) + ".")
        else:
            parts.append("Assessment: stable; no new diagnoses made at this visit.")

        plan = []
        started = med_start.get(e.Id)
        if started is not None:
            for m in started.itertuples():
                why = m.REASONDESCRIPTION if isinstance(getattr(m, "REASONDESCRIPTION", None), str) else None
                plan.append(f"Started {m.DESCRIPTION}" + (f" for {why.replace(' (disorder)', '').lower()}" if why else "")
                            + ".")
        plan.append(rng.choice(FOLLOW))
        parts.append("Plan: " + " ".join(plan[:5]))
        rows.append({"patient_id": e.PATIENT, "encounter_id": e.Id, "note_type": ntype, "note_date": date.isoformat(),
                     "author": rng.choice(DOCTORS), "body": "\n".join(parts)})

    out = pd.DataFrame(rows)
    out.to_csv(f"{d}/notes.csv", index=False)
    print(f"Wrote {len(out):,} notes for {out['patient_id'].nunique():,} patients to {d}/notes.csv")


if __name__ == "__main__":
    main()
