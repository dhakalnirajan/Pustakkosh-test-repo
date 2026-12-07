"""Track source-specific permission for catalog metadata model training.

Revision ID: 0017_source_training_permission
Revises: 0016_author_source_metadata
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0017_source_training_permission"
down_revision = "0016_author_source_metadata"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("source_records", sa.Column("training_allowed", sa.Boolean(), nullable=False, server_default=sa.false()))
    # Existing imported records remain excluded until an operator re-attests their rights.
    # Keep the server default: it is portable to SQLite development and fail-closed.


def downgrade():
    op.drop_column("source_records", "training_allowed")
