import numpy as np
import pandas as pd
import pytest

from app.constants import FEATURE_NAMES
from app.ml import experiment
from app.ml.scoring import AnomalyArtifacts, NumpyAutoencoder, Scaler, score_panels
from app.services.panels import PANEL_MATRIX_SQL, build_panels
from fixtures import chem_panels, synthea_frames


def test_build_panels_complete_only():
    obs = synthea_frames(5, seed=1)["observations"]
    # drop one analyte from one panel
    first_time = obs["DATE"].iloc[0]
    obs = obs[~((obs["DATE"] == first_time) & (obs["CODE"] == "49765-1"))]
    full = build_panels(obs, complete_only=False)
    complete = build_panels(obs)
    assert len(full) == len(complete) + 1
    assert list(complete.columns) == ["patient_id", "panel_time"] + FEATURE_NAMES
    assert complete[FEATURE_NAMES].notna().all().all()


def test_one_row_per_panel_not_per_patient():
    obs = synthea_frames(4, panels_per_patient=(3, 4), seed=2)["observations"]
    p = build_panels(obs)
    assert len(p) == 12 and p["patient_id"].nunique() == 4


def test_scaler_roundtrip(tmp_path):
    X = chem_panels(500, np.random.default_rng(0))
    s = Scaler.fit(X)
    z = s.transform(X)
    assert np.allclose(z.mean(0), 0, atol=1e-9) and np.allclose(z.std(0), 1, atol=1e-9)
    s.save(tmp_path / "s.json")
    assert np.allclose(Scaler.load(tmp_path / "s.json").transform(X), z)


def make_ae(rng):
    sizes = [8, 64, 32, 4, 32, 64, 8]
    acts = ["relu", "relu", "linear", "relu", "relu", "linear"]
    return NumpyAutoencoder([(rng.normal(0, 0.2, (o, i)), rng.normal(0, 0.1, o), a)
                             for i, o, a in zip(sizes[:-1], sizes[1:], acts)])


def test_autoencoder_has_5580_parameters():
    assert make_ae(np.random.default_rng(0)).n_params == 5580


def test_numpy_forward_matches_manual(tmp_path):
    rng = np.random.default_rng(1)
    ae = make_ae(rng)
    z = rng.normal(size=(3, 8))
    h = z
    for W, b, a in ae.layers:
        h = h @ W.T + b
        h = np.maximum(h, 0) if a == "relu" else h
    assert np.allclose(ae(z), h)
    ae.save(tmp_path / "w.npz")
    assert np.allclose(NumpyAutoencoder.load(tmp_path / "w.npz")(z), h)


class Identity:
    """Perfect reconstruction except where told otherwise — lets us check the score maths exactly."""
    def __init__(self, recon):
        self.recon = recon

    def __call__(self, z):
        return self.recon


def test_feature_max_beats_average_for_single_feature_error():
    z = np.zeros((1, 8))
    recon = z.copy()
    recon[0, 2] = 2.0                      # one feature reconstructed badly
    q = np.ones(8)
    s_avg, s_max, top = score_panels(Identity(recon), z, q)
    assert s_avg[0] == pytest.approx(4.0 / 8)   # diluted by averaging (Eq. 3.4)
    assert s_max[0] == pytest.approx(4.0)       # not diluted (Eq. 3.6)
    assert top[0] == 2


def test_q_scaling_prevents_noisy_feature_dominating():
    z = np.zeros((1, 8))
    recon = np.full((1, 8), 0.0)
    recon[0, 0], recon[0, 5] = 2.0, 1.0        # feature 0 bigger raw error but noisier
    q = np.ones(8)
    q[0] = 10.0
    _, _, top = score_panels(Identity(recon), z, q)
    assert top[0] == 5


def test_patient_weighted_detection_rate():
    flags = np.array([1, 1, 1, 1, 0, 0], dtype=bool)
    pids = np.array(["a", "a", "a", "a", "b", "b"])
    # per-panel rate would be 4/6; per-patient mean is (1.0 + 0.0) / 2
    assert experiment.patient_weighted_rate(flags, pids) == pytest.approx(0.5)


def test_experiment_excludes_initially_flagged_panels():
    X = np.ones((10, 8))
    X[0, 0] = 99                            # flagged before corruption -> not eligible
    pids = np.repeat(["a", "b"], 5)
    flag = lambda A: A[:, 0] > 50  # noqa: E731
    res = experiment.run(X, pids, {"rule": flag},
                         changes=[("glucose", 100.0, "glucose ×100"), ("sodium", 0.1, "sodium ÷10")])
    assert res.eligible_panels == 9
    assert res.table.loc["glucose ×100", "rule"] == 100.0
    assert res.table.loc["sodium ÷10", "rule"] == 0.0


def test_panel_sql_selects_all_eight_features():
    for f in FEATURE_NAMES:
        assert f" AS {f}" in PANEL_MATRIX_SQL


def test_artifacts_load_and_score(tmp_path):
    rng = np.random.default_rng(3)
    X = chem_panels(300, rng)
    s = Scaler.fit(X)
    s.save(tmp_path / "scaler.json")
    make_ae(rng).save(tmp_path / "ae_weights.npz")
    import json
    (tmp_path / "thresholds.json").write_text(json.dumps({"q": [1.0] * 8, "threshold_avg": 1.0,
                                                          "threshold_max": 2.0}))
    art = AnomalyArtifacts.load(tmp_path)
    out = art.score(X)
    assert out["s_max"].shape == (300,) and out["flag_max"].dtype == bool and "s_if" not in out
