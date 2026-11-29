-- Clinical database schema (Appendix A of the report).
-- Applied by Alembic migration 0001 (backend/migrations/versions/0001_initial.py).

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
  id SERIAL PRIMARY KEY,
  username VARCHAR(64) UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role VARCHAR(20) NOT NULL CHECK (role IN ('admin','data_manager','clinician','researcher')),
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS patients (
  id UUID PRIMARY KEY,
  first_name VARCHAR(80), last_name VARCHAR(80),
  birth_date DATE, death_date DATE, gender CHAR(1),
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS encounters (
  id UUID PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  encounter_class VARCHAR(40), description TEXT,
  start_time TIMESTAMPTZ, end_time TIMESTAMPTZ);
CREATE INDEX IF NOT EXISTS ix_encounters_patient ON encounters(patient_id);

CREATE TABLE IF NOT EXISTS lab_panels (
  id SERIAL PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  panel_time TIMESTAMPTZ NOT NULL,
  is_complete BOOLEAN NOT NULL DEFAULT FALSE,
  UNIQUE (patient_id, panel_time));

CREATE TABLE IF NOT EXISTS lab_results (
  id BIGSERIAL PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  encounter_id UUID REFERENCES encounters(id) ON DELETE SET NULL,
  panel_id INT REFERENCES lab_panels(id) ON DELETE SET NULL,
  loinc_code VARCHAR(16) NOT NULL,
  description TEXT,
  value NUMERIC, unit VARCHAR(24),
  observed_at TIMESTAMPTZ NOT NULL);
CREATE INDEX IF NOT EXISTS ix_lab_patient_code_time ON lab_results(patient_id, loinc_code, observed_at);

CREATE TABLE IF NOT EXISTS medications (
  id BIGSERIAL PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  encounter_id UUID REFERENCES encounters(id) ON DELETE SET NULL,
  code VARCHAR(20), description TEXT,
  start_date DATE, stop_date DATE);
CREATE INDEX IF NOT EXISTS ix_med_patient ON medications(patient_id);

CREATE TABLE IF NOT EXISTS conditions (
  id BIGSERIAL PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  encounter_id UUID REFERENCES encounters(id) ON DELETE SET NULL,
  code VARCHAR(20), description TEXT,
  start_date DATE, stop_date DATE);
CREATE INDEX IF NOT EXISTS ix_cond_patient ON conditions(patient_id);

CREATE TABLE IF NOT EXISTS clinical_notes (
  id BIGSERIAL PRIMARY KEY,
  patient_id UUID REFERENCES patients(id) ON DELETE CASCADE,
  encounter_id UUID REFERENCES encounters(id) ON DELETE SET NULL,
  note_type VARCHAR(40), note_date DATE, author VARCHAR(80), body TEXT);
CREATE INDEX IF NOT EXISTS ix_notes_patient ON clinical_notes(patient_id);

CREATE TABLE IF NOT EXISTS note_chunks (
  id BIGSERIAL PRIMARY KEY,
  note_id BIGINT REFERENCES clinical_notes(id) ON DELETE CASCADE,
  patient_id UUID NOT NULL,
  position INT, content TEXT,
  embedding vector(768));
CREATE INDEX IF NOT EXISTS ix_chunks_patient ON note_chunks(patient_id);
-- No approximate (HNSW/IVFFlat) index on embedding: pgvector applies WHERE filters *after* an approximate
-- index scan, so a patient-restricted search could return too few or no chunks. Every search is limited
-- to one patient's chunks (ix_chunks_patient), so an exact scan over them is both correct and fast.

CREATE TABLE IF NOT EXISTS imports (
  id SERIAL PRIMARY KEY,
  filename TEXT, file_type TEXT,   -- comma-separated entity list, e.g. "patients,encounters,observations"
  rows_total INT, rows_accepted INT, rows_converted INT, rows_rejected INT,
  dq_issues INT DEFAULT 0, panels_scored INT DEFAULT 0,
  rejection_report JSONB,
  user_id INT REFERENCES users(id),
  created_at TIMESTAMPTZ DEFAULT now());

CREATE TABLE IF NOT EXISTS dq_issues (
  id BIGSERIAL PRIMARY KEY,
  rule_id VARCHAR(12), category VARCHAR(16),
  severity VARCHAR(8), table_name VARCHAR(40),
  record_id TEXT, patient_id UUID, detail TEXT,
  status VARCHAR(12) DEFAULT 'open',
  import_id INT REFERENCES imports(id) ON DELETE SET NULL,
  comment TEXT,
  created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS ix_dq_status ON dq_issues(status, category);

CREATE TABLE IF NOT EXISTS anomaly_flags (
  id BIGSERIAL PRIMARY KEY,
  panel_id INT REFERENCES lab_panels(id) ON DELETE CASCADE,
  model VARCHAR(20), score_avg REAL, score_max REAL,
  top_feature VARCHAR(20), flagged BOOLEAN,
  review_status VARCHAR(20) DEFAULT 'open',
  reviewer_id INT REFERENCES users(id), comment TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  UNIQUE (panel_id, model));
CREATE INDEX IF NOT EXISTS ix_flags_flagged ON anomaly_flags(model, flagged, review_status);

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGSERIAL PRIMARY KEY,
  user_id INT REFERENCES users(id),
  action VARCHAR(40), detail JSONB,
  created_at TIMESTAMPTZ DEFAULT now());

-- audit_log is append-only: block UPDATE and DELETE (test case TC-52).
CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_audit_log_immutable ON audit_log;
CREATE TRIGGER trg_audit_log_immutable
  BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();
