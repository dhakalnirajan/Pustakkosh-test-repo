"""add imported author biography and source-level popularity fields

Revision ID: 0016_author_source_metadata
Revises: 0015_external_catalog_signals
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0016_author_source_metadata"
down_revision = "0015_external_catalog_signals"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("authors", sa.Column("bio", sa.Text(), nullable=True))
    op.add_column("authors", sa.Column("external_book_count", sa.Integer(), nullable=True))
    op.add_column("authors", sa.Column("external_follower_count", sa.Integer(), nullable=True))

def downgrade():
    op.drop_column("authors", "external_follower_count")
    op.drop_column("authors", "external_book_count")
    op.drop_column("authors", "bio")
