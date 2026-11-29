"""Anomaly scoring in pure NumPy (Equations 3.1 and 3.3–3.6).

Training happens in PyTorch (autoencoder.py); the trained weights are exported to an .npz
file so the API can score panels without importing PyTorch.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..constants import FEATURE_NAMES


# ----------------------------------------------------------------------------- scaler (Eq. 3.1)

@dataclass
class Scaler:
    mean: np.ndarray
    std: np.ndarray

    @classmethod
    def fit(cls, X: np.ndarray) -> "Scaler":
        std = X.std(axis=0)
        std[std == 0] = 1.0
        return cls(X.mean(axis=0), std)

    def transform(self, X: np.ndarray) -> np.ndarray:
        return (np.asarray(X, dtype=np.float64) - self.mean) / self.std

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"features": FEATURE_NAMES, "mean": self.mean.tolist(),
                                    "std": self.std.tolist()}, indent=2))

    @classmethod
    def load(cls, path: Path) -> "Scaler":
        d = json.loads(Path(path).read_text())
        return cls(np.array(d["mean"]), np.array(d["std"]))


# ----------------------------------------------------------------------------- numpy forward pass

class NumpyAutoencoder:
    """Dense network evaluated with NumPy. layers = [(W, b, activation), ...] with W shaped (out, in)."""

    def __init__(self, layers: list[tuple[np.ndarray, np.ndarray, str]]):
        self.layers = layers

    def __call__(self, z: np.ndarray) -> np.ndarray:
        h = np.asarray(z, dtype=np.float64)
        for W, b, act in self.layers:
            h = h @ W.T + b
            if act == "relu":
                h = np.maximum(h, 0.0)
        return h

    @property
    def n_params(self) -> int:
        return int(sum(W.size + b.size for W, b, _ in self.layers))

    def save(self, path: Path) -> None:
        arrays = {}
        for i, (W, b, act) in enumerate(self.layers):
            arrays[f"W{i}"], arrays[f"b{i}"] = W, b
        arrays["acts"] = np.array([a for _, _, a in self.layers])
        np.savez(path, **arrays)

    @classmethod
    def load(cls, path: Path) -> "NumpyAutoencoder":
        d = np.load(path, allow_pickle=False)
        acts = [str(a) for a in d["acts"]]
        return cls([(d[f"W{i}"], d[f"b{i}"], acts[i]) for i in range(len(acts))])


# ----------------------------------------------------------------------------- scores (Eq. 3.3–3.6)

def feature_errors(model, z: np.ndarray) -> np.ndarray:
    """e_j = (ẑ_j − z_j)²  for every panel and feature."""
    recon = model(z)
    return (recon - z) ** 2


def score_panels(model, z: np.ndarray, q: np.ndarray):
    """Return (S_avg, S_max, top_feature_index) — Listing 4.4."""
    err = feature_errors(model, z)
    s_avg = err.mean(axis=1)
    adj = err / q
    s_max = adj.max(axis=1)
    top = adj.argmax(axis=1)
    return s_avg, s_max, top


def percentile_threshold(scores: np.ndarray, pct: float = 99.0) -> float:
    return float(np.percentile(scores, pct))


# ----------------------------------------------------------------------------- bundle of artifacts

@dataclass
class AnomalyArtifacts:
    scaler: Scaler
    ae: NumpyAutoencoder
    q: np.ndarray
    threshold_avg: float
    threshold_max: float
    isolation_forest: object | None = None
    threshold_if: float | None = None
    version: str = "ae-v1"

    @classmethod
    def load(cls, directory: Path) -> "AnomalyArtifacts":
        directory = Path(directory)
        meta = json.loads((directory / "thresholds.json").read_text())
        iforest = None
        if (directory / "isolation_forest.joblib").exists():
            import joblib
            iforest = joblib.load(directory / "isolation_forest.joblib")
        return cls(
            scaler=Scaler.load(directory / "scaler.json"),
            ae=NumpyAutoencoder.load(directory / "ae_weights.npz"),
            q=np.array(meta["q"]),
            threshold_avg=float(meta["threshold_avg"]),
            threshold_max=float(meta["threshold_max"]),
            isolation_forest=iforest,
            threshold_if=meta.get("threshold_if"),
            version=meta.get("version", "ae-v1"),
        )

    def score(self, X_raw: np.ndarray) -> dict[str, np.ndarray]:
        z = self.scaler.transform(X_raw)
        s_avg, s_max, top = score_panels(self.ae, z, self.q)
        out = {"s_avg": s_avg, "s_max": s_max, "top": top,
               "flag_avg": s_avg > self.threshold_avg, "flag_max": s_max > self.threshold_max}
        if self.isolation_forest is not None:
            s_if = -self.isolation_forest.score_samples(z)
            out["s_if"] = s_if
            out["flag_if"] = s_if > self.threshold_if
        return out
