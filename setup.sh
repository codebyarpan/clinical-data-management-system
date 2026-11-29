#!/usr/bin/env bash
# One-time setup on macOS (Apple Silicon or Intel). Safe to re-run: finished steps are skipped.
#   ./setup.sh            full setup: install, data, training, evaluation, database load
#   ./setup.sh --quick    smaller population (500 + 120 patients) for a fast first run
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(pwd)
QUICK=0; [[ "${1:-}" == "--quick" ]] && QUICK=1

step() { printf "\n\033[1;34m==> %s\033[0m\n" "$*"; }
need() { command -v "$1" >/dev/null 2>&1; }
brew_install() { need brew || { echo "Homebrew is required: https://brew.sh"; exit 1; }; brew install "$@"; }

step "Checking tools"
need python3 || brew_install python@3.12
PYV=$(python3 -c 'import sys; print(f"{sys.version_info[0]}.{sys.version_info[1]}")')
case "$PYV" in 3.10|3.11|3.12|3.13) echo "python3 $PYV ok";; *) echo "Python $PYV found; installing 3.12"; brew_install python@3.12; fi_py=1;; esac
PY_BIN=python3; [[ "${fi_py:-0}" == 1 ]] && PY_BIN="$(brew --prefix)/bin/python3.12"
need node || brew_install node
need java && java -version 2>&1 | grep -qE 'version "(1[7-9]|2[0-9])' || { brew_install openjdk@17; export PATH="$(brew --prefix)/opt/openjdk@17/bin:$PATH"; }
need ollama || brew_install ollama
if ! need docker; then brew_install colima docker docker-compose; fi

step "Starting Docker"
if ! docker info >/dev/null 2>&1; then
  if need colima; then colima start --cpu 4 --memory 6; else echo "Start Docker Desktop, then re-run ./setup.sh"; exit 1; fi
fi

step "Starting Ollama and pulling models (Gemma 3 4B ≈ 3.3 GB, nomic-embed-text ≈ 270 MB)"
if ! curl -s http://localhost:11434/api/tags >/dev/null; then (ollama serve >/tmp/ollama.log 2>&1 &); sleep 3; fi
ollama pull gemma3:4b
ollama pull nomic-embed-text

step "Configuration (.env)"
if [[ ! -f .env ]]; then
  cp .env.example .env
  SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
  sed -i '' "s|replace-with-a-long-random-string|$SECRET|" .env
fi

step "Python environment (.venv) and packages"
[[ -d .venv ]] || "$PY_BIN" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r backend/requirements.txt

step "Dashboard packages"
(cd frontend && npm install --silent)

step "Database"
make db

if [[ $QUICK == 1 ]]; then export MAIN_PATIENTS=500 FINAL_PATIENTS=120; fi
step "Synthetic patients (Synthea) — takes a few minutes"
if [[ ! -f data/synthea_main/csv/observations.csv ]]; then make synthea; else echo "already generated"; fi

step "Notes, panels and patient-separated splits"
make data

step "Training the autoencoder and Isolation Forest"
make train

step "Evaluation (Tables 5.1–5.4, Figures 5.1–5.3)"
make evaluate

step "Loading the data into PostgreSQL and embedding the notes"
make load

step "Unit + API tests"
make test || echo "Some tests failed — see output above."

cat <<MSG

Setup complete.
  Start the app:        make run      →  http://localhost:5173   (API docs: http://localhost:8000/api/docs)
  Demo users:           admin, datamanager, clinician, researcher   password: $(grep DEMO_PASSWORD .env | cut -d= -f2)
  Report numbers:       artifacts/results.md, artifacts/data_summary.json, artifacts/figures/
  With the app running: make eval-agent  (Table 5.5)   make bench  (Table 5.6)
MSG
