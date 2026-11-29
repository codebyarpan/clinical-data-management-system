"""Initial schema (Appendix A) from sql/schema.sql

Revision ID: 0001
Revises:
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = Path(__file__).resolve().parents[2] / "sql" / "schema.sql"

TABLES = ["audit_log", "anomaly_flags", "dq_issues", "imports", "note_chunks", "clinical_notes", "conditions",
          "medications", "lab_results", "lab_panels", "encounters", "patients", "users"]


def upgrade() -> None:
    # Run the whole script through psycopg directly: multiple statements, no parameters.
    raw = op.get_bind().connection.driver_connection
    raw.execute(SCHEMA.read_text())


def downgrade() -> None:
    for t in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    op.execute("DROP FUNCTION IF EXISTS audit_log_immutable() CASCADE")
