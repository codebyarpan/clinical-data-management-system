"""Widen imports.file_type to TEXT

It stores the comma-separated list of entities in an import ("patients,encounters,observations,..."),
which overflowed VARCHAR(20) for any import with more than two entity types.

Revision ID: 0003
Revises: 0002
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE imports ALTER COLUMN file_type TYPE TEXT")


def downgrade() -> None:
    op.execute("ALTER TABLE imports ALTER COLUMN file_type TYPE VARCHAR(20) USING left(file_type, 20)")
