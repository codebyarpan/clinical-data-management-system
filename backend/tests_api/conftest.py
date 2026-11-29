"""API integration tests against a real PostgreSQL test database (cdms_test).

Run with:  make test-api   (needs the Docker database running; Ollama is replaced by a fake)
"""
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

TEST_DB = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://cdms:cdms@localhost:5433/cdms_test")
ART_DIR = ROOT / ".pytest_artifacts"
os.environ["DATABASE_URL"] = TEST_DB
os.environ["ARTIFACTS_DIR"] = str(ART_DIR)
os.environ["JWT_SECRET"] = "test-secret-for-the-api-integration-suite-only"

pytest.importorskip("fastapi")
psycopg = pytest.importorskip("psycopg")

from helpers import PASSWORD  # noqa: E402


def _admin_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://").rsplit("/", 1)[0] + "/postgres"


def _make_artifacts():
    """Tiny PCA 'autoencoder' (linear 8-4-8) fitted on fixture panels — enough to exercise scoring."""
    from app.ml.scoring import NumpyAutoencoder, Scaler, feature_errors, score_panels
    from fixtures import chem_panels
    ART_DIR.mkdir(exist_ok=True)
    rng = np.random.default_rng(0)
    X, Xv = chem_panels(4000, rng), chem_panels(1000, rng)
    sc = Scaler.fit(X)
    z, zv = sc.transform(X), sc.transform(Xv)
    _, _, vt = np.linalg.svd(z - z.mean(0), full_matrices=False)
    V = vt[:4]
    ae = NumpyAutoencoder([(V, np.zeros(4), "linear"), (V.T, np.zeros(8), "linear")])
    q = np.percentile(feature_errors(ae, zv), 99, axis=0)
    sa, sm, _ = score_panels(ae, zv, q)
    sc.save(ART_DIR / "scaler.json")
    ae.save(ART_DIR / "ae_weights.npz")
    (ART_DIR / "thresholds.json").write_text(json.dumps({
        "version": "test", "q": q.tolist(), "threshold_avg": float(np.percentile(sa, 99)),
        "threshold_max": float(np.percentile(sm, 99))}))


class FakeLLM:
    """Deterministic stand-in for Ollama."""
    def __init__(self):
        self.tool = "search_notes"
        self.reply = None

    def embed(self, texts, kind="document"):
        out = []
        for t in texts:
            words = t.lower().replace("search_query: ", "").replace("search_document: ", "").split()
            v = np.zeros(768)
            for w in words:
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 768] += 1
            n = np.linalg.norm(v) or 1
            out.append((v / n).tolist())
        return out

    def chat_json(self, system, user, schema):
        return {"tool": self.tool, "args": {}}

    def chat(self, system, user, json_schema=None, temperature=0.1):
        if self.reply:
            return self.reply
        import re
        ids = re.findall(r"\[chunk (\d+)\]", user)
        return f"Summary based on the notes [chunk {ids[0]}]." if ids else "Summary of the data."

    def health(self):
        return {"ok": True, "models": [], "llm_ready": True, "embed_ready": True}


@pytest.fixture(scope="session")
def app_client():
    dbname = TEST_DB.rsplit("/", 1)[1]
    with psycopg.connect(_admin_url(TEST_DB), autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {dbname} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {dbname}")
    with psycopg.connect(TEST_DB.replace("postgresql+psycopg://", "postgresql://"), autocommit=True) as c:
        c.execute((ROOT / "sql" / "schema.sql").read_text())
    _make_artifacts()

    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from app.db import SessionLocal
    from app.main import app
    from app.security import hash_password
    from app.services import llm as llm_mod
    fake = FakeLLM()
    llm_mod._client = fake
    with SessionLocal() as db:
        for u, r in [("admin", "admin"), ("dm", "data_manager"), ("clin", "clinician"), ("res", "researcher")]:
            db.execute(text("INSERT INTO users (username, password_hash, role) VALUES (:u, :h, :r)"),
                       {"u": u, "h": hash_password(PASSWORD), "r": r})
        db.commit()
    client = TestClient(app)
    client.fake_llm = fake
    return client


