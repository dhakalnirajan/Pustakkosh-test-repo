"""Add source-attributed community ratings and rights-gated review text."""
from alembic import op
import sqlalchemy as sa

revision = "0015_external_catalog_signals"
down_revision = "0014_recommendation_impressions"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "community_book_stats",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("source_key", sa.String(300), nullable=False),
        sa.Column("average_rating", sa.Float(), nullable=True),
        sa.Column("ratings_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reviews_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rating_distribution", sa.JSON(), nullable=False),
        sa.Column("source_url", sa.String(1200), nullable=True),
        sa.Column("attribution", sa.String(300), nullable=True),
        sa.Column("data_license", sa.String(160), nullable=True),
        sa.Column("display_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "work_id", "source", "source_key", name="uq_community_stats_source"),
    )
    op.create_index("ix_community_book_stats_tenant_id", "community_book_stats", ["tenant_id"])
    op.create_index("ix_community_book_stats_work_id", "community_book_stats", ["work_id"])
    op.create_index("ix_community_book_stats_source", "community_book_stats", ["source"])
    op.create_index("ix_community_stats_tenant_work", "community_book_stats", ["tenant_id", "work_id"])
    op.create_table(
        "external_book_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.String(80), nullable=False),
        sa.Column("source_review_key", sa.String(64), nullable=False),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("review_date", sa.DateTime(), nullable=True),
        sa.Column("source_url", sa.String(1200), nullable=True),
        sa.Column("attribution", sa.String(300), nullable=True),
        sa.Column("data_license", sa.String(160), nullable=True),
        sa.Column("display_allowed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("imported_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "source", "source_review_key", name="uq_external_review_source"),
    )
    op.create_index("ix_external_book_reviews_tenant_id", "external_book_reviews", ["tenant_id"])
    op.create_index("ix_external_book_reviews_work_id", "external_book_reviews", ["work_id"])
    op.create_index("ix_external_book_reviews_source", "external_book_reviews", ["source"])
    op.create_index("ix_external_book_reviews_display_allowed", "external_book_reviews", ["display_allowed"])
    op.create_index("ix_external_reviews_tenant_work", "external_book_reviews", ["tenant_id", "work_id"])


def downgrade():
    op.drop_index("ix_external_reviews_tenant_work", table_name="external_book_reviews")
    op.drop_index("ix_external_book_reviews_display_allowed", table_name="external_book_reviews")
    op.drop_index("ix_external_book_reviews_source", table_name="external_book_reviews")
    op.drop_index("ix_external_book_reviews_work_id", table_name="external_book_reviews")
    op.drop_index("ix_external_book_reviews_tenant_id", table_name="external_book_reviews")
    op.drop_table("external_book_reviews")
    op.drop_index("ix_community_stats_tenant_work", table_name="community_book_stats")
    op.drop_index("ix_community_book_stats_source", table_name="community_book_stats")
    op.drop_index("ix_community_book_stats_work_id", table_name="community_book_stats")
    op.drop_index("ix_community_book_stats_tenant_id", table_name="community_book_stats")
    op.drop_table("community_book_stats")
