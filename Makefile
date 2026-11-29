# AI-Powered Clinical Data Management System — common tasks. Run `make help`.
SHELL := /bin/bash
PY    := $(CURDIR)/.venv/bin/python
SYNTHEA_JAR := tools/synthea-with-dependencies.jar
MAIN_PATIENTS  ?= 2300
FINAL_PATIENTS ?= 300
COMPOSE := $(shell docker compose version >/dev/null 2>&1 && echo "docker compose" || echo "docker-compose")

.PHONY: help setup db synthea notes data train evaluate load index api web run test test-api eval-agent bench reset

help:
	@grep -E '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  make %-11s %s\n", $$1, $$2}'

setup: ## One-time setup of everything (runs ./setup.sh)
	./setup.sh

db: ## Start Postgres (Docker), apply schema, create demo users
	$(COMPOSE) up -d --wait db
	$(PY) scripts/init_db.py

synthea: ## Generate synthetic patients with Synthea (main + separate final population)
	@test -f $(SYNTHEA_JAR) || (mkdir -p tools && curl -L -o $(SYNTHEA_JAR) \
	  https://github.com/synthetichealth/synthea/releases/download/master-branch-latest/synthea-with-dependencies.jar)
	java -jar $(SYNTHEA_JAR) -p $(MAIN_PATIENTS) -s 42 -cs 42 --exporter.baseDirectory ./data/synthea_main \
	  --exporter.csv.export true --exporter.fhir.export false --exporter.hospital.fhir.export false \
	  --exporter.practitioner.fhir.export false Massachusetts
	java -jar $(SYNTHEA_JAR) -p $(FINAL_PATIENTS) -s 7 -cs 7 --exporter.baseDirectory ./data/synthea_final \
	  --exporter.csv.export true --exporter.fhir.export false --exporter.hospital.fhir.export false \
	  --exporter.practitioner.fhir.export false Massachusetts

notes: ## Write clinical notes for the main population (data/synthea_main/csv/notes.csv)
	$(PY) scripts/make_notes.py --csv data/synthea_main/csv

data: notes ## Build complete chemistry panels + patient-separated splits
	$(PY) scripts/prepare_panels.py --main data/synthea_main/csv --final data/synthea_final/csv

train: ## Train the autoencoder and the Isolation Forest baseline
	$(PY) scripts/train_ae.py
	$(PY) scripts/train_if.py

evaluate: ## Tables 5.1–5.4 and Figures 5.1–5.3 (artifacts/results.md, artifacts/figures/)
	$(PY) scripts/evaluate.py
	$(PY) scripts/eval_dq.py --csv data/synthea_main/csv

load: ## Import the main population into Postgres (DQ checks + scoring) and embed notes
	$(PY) scripts/load_synthea.py --csv data/synthea_main/csv

index: ## Embed any notes that are not indexed yet (needs Ollama)
	$(PY) scripts/load_synthea.py --index-only

api: ## Run the FastAPI backend on :8000 (docs at /api/docs)
	cd backend && $(CURDIR)/.venv/bin/uvicorn app.main:app --reload --port 8000

web: ## Run the React dashboard on :5173
	cd frontend && npm run dev

run: ## Run backend and dashboard together (Ctrl+C stops both)
	@trap 'kill 0' INT TERM EXIT; \
	 (cd backend && $(CURDIR)/.venv/bin/uvicorn app.main:app --port 8000) & \
	 (cd frontend && npm run dev) & wait

test: ## Unit tests + API integration tests
	cd backend && $(PY) -m pytest tests -q
	cd backend && $(PY) -m pytest tests_api -q

test-api: ## API integration tests only (uses database cdms_test)
	cd backend && $(PY) -m pytest tests_api -q

eval-agent: ## Agent evaluation for Table 5.5 (API must be running)
	$(PY) scripts/eval_agent.py

bench: ## Response times for Table 5.6 (API must be running)
	$(PY) scripts/bench.py

reset: ## Delete the database volume (all imported data)
	$(COMPOSE) down -v
