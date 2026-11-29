"""Shared helpers for the command-line scripts."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

ART = ROOT / "artifacts"
ART.mkdir(exist_ok=True)
FIG = ART / "figures"
FIG.mkdir(exist_ok=True)

from app.constants import FEATURE_NAMES  # noqa: E402


def load_split(name: str):
    import pandas as pd
    df = pd.read_csv(ART / f"panels_{name}.csv")
    return df, df[FEATURE_NAMES].to_numpy(dtype=float), df["patient_id"].to_numpy()


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, default=float))


def read_json(path: Path):
    return json.loads(Path(path).read_text())
