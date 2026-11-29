"""Fit the Isolation Forest baseline (Section 4.2.5).

200 trees, 256 samples per tree; threshold = 99th percentile of validation scores.
Run after train_ae.py (it reuses the scaler fitted on the training split).
"""
from __future__ import annotations

import joblib
import numpy as np
from sklearn.ensemble import IsolationForest

from _common import ART, load_split, read_json, write_json
from app.ml.scoring import Scaler, percentile_threshold


def main() -> None:
    scaler = Scaler.load(ART / "scaler.json")
    _, Xtr, _ = load_split("train")
    _, Xva, _ = load_split("val")
    model = IsolationForest(n_estimators=200, max_samples=256, random_state=42, n_jobs=-1)
    model.fit(scaler.transform(Xtr))
    s_val = -model.score_samples(scaler.transform(Xva))
    thr = percentile_threshold(s_val)
    joblib.dump(model, ART / "isolation_forest.joblib")

    meta = read_json(ART / "thresholds.json")
    meta["threshold_if"] = thr
    write_json(ART / "thresholds.json", meta)
    print(f"Isolation Forest saved. Threshold (99th pct of validation score) = {thr:.4f}")
    print(f"Validation flag rate: {100 * np.mean(s_val > thr):.2f}%")


if __name__ == "__main__":
    main()
