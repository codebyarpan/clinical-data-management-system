"""Drop the HNSW index on note_chunks.embedding

pgvector filters rows *after* an approximate index scan, so with the HNSW index a search restricted
to one patient could return fewer than k chunks, or none. Searches are always per patient, so an
exact scan over that patient's chunks (via ix_chunks_patient) is correct and fast.

Revision ID: 0002
Revises: 0001
"""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_chunks_hnsw")


def downgrade() -> None:
    op.execute("CREATE INDEX IF NOT EXISTS ix_chunks_hnsw ON note_chunks USING hnsw (embedding vector_cosine_ops)")
