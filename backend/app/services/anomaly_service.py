"""Scores complete laboratory panels stored in the database and saves anomaly flags."""
from __future__ import annotations

import logging
from collections.abc import Iterable
from functools import lru_cache

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..config import settings
from ..constants import FEATURE_NAMES
from ..ml.scoring import AnomalyArtifacts
from .dbutil import pid_param, read_frame
from .panels import LINK_RESULTS_SQL, PANEL_MATRIX_SQL, UPSERT_PANELS_SQL

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_artifacts() -> AnomalyArtifacts | None:
    try:
        return AnomalyArtifacts.load(settings.artifacts_dir)
    except FileNotFoundError:
        log.warning("Anomaly model artifacts not found in %s — run `make train` first", settings.artifacts_dir)
        return None


def rebuild_panels(db: Session, patient_ids: Iterable[str] | None = None) -> None:
    p = pid_param(patient_ids)
    db.execute(text(UPSERT_PANELS_SQL), {"pids": p})
    db.execute(text(LINK_RESULTS_SQL), {"pids": p})


UPSERT_FLAG_SQL = """
INSERT INTO anomaly_flags (panel_id, model, score_avg, score_max, top_feature, flagged)
VALUES (:panel_id, :model, :score_avg, :score_max, :top_feature, :flagged)
ON CONFLICT (panel_id, model) DO UPDATE SET
  score_avg = EXCLUDED.score_avg, score_max = EXCLUDED.score_max,
  top_feature = EXCLUDED.top_feature, flagged = EXCLUDED.flagged
"""


def score_panels(db: Session, patient_ids: Iterable[str] | None = None, batch: int = 5000) -> int:
    art = get_artifacts()
    if art is None:
        return 0
    df = read_frame(db, PANEL_MATRIX_SQL, pids=pid_param(patient_ids))
    if df.empty:
        return 0
    s = art.score(df[FEATURE_NAMES].to_numpy(dtype=float))
    rows = []
    for i, panel_id in enumerate(df["panel_id"].astype(int)):
        rows.append({"panel_id": panel_id, "model": "autoencoder", "score_avg": float(s["s_avg"][i]),
                     "score_max": float(s["s_max"][i] / art.threshold_max),  # 1.0 == threshold
                     "top_feature": FEATURE_NAMES[int(s["top"][i])], "flagged": bool(s["flag_max"][i])})
        if "s_if" in s:
            rows.append({"panel_id": panel_id, "model": "iforest", "score_avg": None,
                         "score_max": float(s["s_if"][i] / art.threshold_if), "top_feature": None,
                         "flagged": bool(s["flag_if"][i])})
    for i in range(0, len(rows), batch):
        db.execute(text(UPSERT_FLAG_SQL), rows[i:i + batch])
    return len(df)
