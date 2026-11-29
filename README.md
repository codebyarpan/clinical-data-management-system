# AI-Powered Clinical Data Management System

Major project — Arpan Pandey (231B062), Bharat Goyal (231B085), Hardik Pateriya (231B124)
Department of CSE, Jaypee University of Engineering & Technology, Guna.

A secure, local-first platform that stores clinical data centrally, checks its quality automatically,
flags unusual laboratory panels with an autoencoder, and answers questions about patient records in
plain language using locally hosted models (Gemma 3 4B + nomic-embed-text through Ollama).
No patient data leaves the machine.

---

## Quick start (macOS)

```bash
cd ~/projects/major-one
./setup.sh            # full run: ~2,300 Synthea patients (20–40 min, mostly Synthea + note embedding)
# or
./setup.sh --quick    # 500 + 120 patients for a fast first try (~10 min)

make run              # backend :8000 + dashboard :5173
```

Open <http://localhost:5173> and sign in as `admin`, `datamanager`, `clinician` or `researcher`
(password is `DEMO_PASSWORD` in `.env`, default `ClinData@2026`).
API docs: <http://localhost:8000/api/docs>.

`setup.sh` installs what is missing (Homebrew packages: python, node, Java 17, Ollama, Colima/Docker),
pulls the two Ollama models, creates `.venv`, starts PostgreSQL + pgvector in Docker on port **5433**,
generates Synthea data, trains and evaluates the models, loads the database and runs the tests.
Every step can also be run on its own — see `make help`.

## What maps to what in the report

| Report section | Code |
|---|---|
| 3.1 Layered architecture | `frontend/` → `backend/app/routers/` → `backend/app/services/` → `backend/app/ml/` + Ollama → PostgreSQL (`backend/sql/schema.sql`) |
| 3.2.1 / 4.2.3 Ingestion, units | `services/ingestion.py`, `services/units.py`, `services/import_service.py` |
| 3.2.2 / 4.2.4 Data-quality engine (24 rules) | `services/dq_rules.py`, `services/dq_service.py` |
| 3.2.3 Panel construction | `services/panels.py`, `scripts/prepare_panels.py` |
| 3.2.4 / 4.2.5–4.2.6 Isolation Forest, autoencoder, Eq. 3.1–3.6 | `scripts/train_if.py`, `ml/autoencoder.py`, `ml/scoring.py`, `scripts/train_ae.py` |
| 4.2.7 Corruption experiment, Eq. 4.1 | `ml/experiment.py`, `scripts/evaluate.py` |
| 3.2.5 / 4.2.8–4.2.9 Retrieval + clinical agent | `services/retriever.py`, `services/intents.py`, `services/tools.py`, `services/agent.py` |
| 3.2.6 / 4.2.11 Security, audit | `security.py`, `deps.py`, `audit.py`, audit trigger in `sql/schema.sql` |
| 4.2.10 Dashboard | `frontend/src/pages/*` |
| Appendix A schema | `backend/sql/schema.sql` (applied by Alembic, `backend/migrations/`) |
| Appendix B API | `backend/app/routers/*` (all under `/api/v1`) |
| 4.3–4.4 Testing | `backend/tests/` (unit) and `backend/tests_api/` (API, test cases TC-01…TC-52) |

## Getting the real numbers for the report

The numbers currently in the report were written before the system existed. Replace them with
the outputs below after running setup:

| Report item | Where the real value comes from |
|---|---|
| 4.2.2 / 5.1.1 patient, row, panel counts; Table 4.2 splits | `artifacts/data_summary.json` (printed by `make data`) |
| 5.1.2 best epoch, losses, 5,580 parameters | printed by `make train`; `artifacts/thresholds.json` |
| Tables 5.1, 5.2, 5.3 | `artifacts/results.md` (from `make evaluate`) |
| Figures 5.1–5.3 | `artifacts/figures/fig5_*.png` |
| Table 5.4 (data-quality evaluation) | printed by `make evaluate` (`scripts/eval_dq.py`) |
| Table 5.5 (agent evaluation) | `make run` in one terminal, `make eval-agent` in another; then mark the 40 note answers by hand in `artifacts/agent_eval_notes.csv` |
| Table 5.6 (response times) | `make bench` while the app is running |
| Table 4.4 test counts | `make test` output |
| Figs. 4.1–4.4 screenshots | take them from the running dashboard |

Things to change in the report text so it matches the code:

- **Table 4.1:** password hashing uses `bcrypt` directly and tokens use `PyJWT` (passlib is no longer
  maintained and breaks with current bcrypt). Ollama structured outputs need Ollama ≥ 0.5.
- **Table 5.3 / Section 5.1.3:** in our own trial runs the Isolation Forest caught very few single-analyte
  ×10 / ÷10 errors. It cannot score points beyond the range it was trained on any higher than the most
  extreme training points. Use the real numbers from `results.md` and explain this. It strengthens the case for feature-max scoring.
- **COMP-04** only reports panels that contain at least 3 of the 8 analytes, so a stand-alone glucose
  test is not listed as "missing seven analytes".
- **Notes:** Synthea's CSV export has no free-text notes, so `scripts/make_notes.py` writes one
  synthetic note per recent encounter from the structured record (reason, conditions, vitals, labs,
  new diagnoses, medications started).

## Project structure

```
major-one/
  setup.sh, Makefile, docker-compose.yml, .env.example
  backend/
    app/
      main.py  config.py  db.py  models.py  security.py  deps.py  audit.py  constants.py
      routers/   auth, patients, imports, quality, anomalies, agent, reports, stats, users
      services/  ingestion, units, dq_rules, dq_service, panels, import_service, anomaly_service,
                 llm, retriever, intents, tools, agent, reports
      ml/        autoencoder.py (PyTorch, training)  scoring.py (NumPy, inference)  experiment.py
    sql/schema.sql   migrations/ (Alembic)   tests/   tests_api/   requirements.txt
  frontend/   React 18 + Vite + Chart.js dashboard
  scripts/    init_db, make_notes, prepare_panels, train_ae, train_if, evaluate, eval_dq,
              load_synthea, eval_agent, bench
  artifacts/  trained models, thresholds, results, figures (generated)
  data/       Synthea output (generated)
```

## Design notes worth knowing for the viva

- **One model input = one complete chemistry panel** (8 analytes, same patient + timestamp), not one patient.
- **Patient-separated splits** (70/15/15 by patient) plus a separately generated final population,
  so no patient appears in both training and evaluation.
- **Feature-max scoring:** each analyte's squared reconstruction error is divided by its 99th-percentile
  validation error (q_j), and the panel score is the maximum. This avoids diluting a single-analyte error
  by averaging, and names the analyte to check. Thresholds = 99th percentile on validation, so ~1% of
  normal panels are flagged. Stored scores are divided by the threshold, so **1.0 = threshold** in the UI.
- **Training in PyTorch, inference in NumPy:** `train_ae.py` exports the weights to `ae_weights.npz`,
  so the API scores panels without importing PyTorch.
- **Numbers never come from the LLM:** exact-value questions ("latest potassium") are matched by
  `intents.py` and answered with SQL templates. Other questions go to Gemma, which picks one tool and
  returns JSON. The JSON is validated with Pydantic and retried once. Note questions use retrieval
  restricted to the selected patient *before* similarity ranking, and answers cite chunk ids.
- **Import is one transaction:** parse → insert (PostgreSQL COPY) → panels → DQ rules → scoring →
  note embedding. Any failure rolls everything back.
- **Audit log is append-only**, enforced by a database trigger, not just by the application.

## Manual steps (if you don't use setup.sh)

```bash
python3 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
cp .env.example .env                                   # set JWT_SECRET
ollama pull gemma3:4b && ollama pull nomic-embed-text
(cd frontend && npm install)
make db synthea data train evaluate load
make run
```

Synthetic data only. This is a data-management and data-quality support tool; it does not give
diagnoses or treatment advice, and its outputs are meant to be reviewed by qualified staff.
