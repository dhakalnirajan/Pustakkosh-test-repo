"""Persist tenant-scoped recommendation exposures for validated feedback."""
from alembic import op
import sqlalchemy as sa

revision = "0014_recommendation_impressions"
down_revision = "0013_transactional_outbox"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recommendation_impressions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", "request_id", "work_id", name="uq_impression_request_item"),
    )
    op.create_index("ix_recommendation_impressions_tenant_id", "recommendation_impressions", ["tenant_id"])
    op.create_index("ix_recommendation_impressions_user_id", "recommendation_impressions", ["user_id"])
    op.create_index("ix_recommendation_impressions_work_id", "recommendation_impressions", ["work_id"])
    op.create_index("ix_recommendation_impressions_request_id", "recommendation_impressions", ["request_id"])
    op.create_index("ix_recommendation_impressions_created_at", "recommendation_impressions", ["created_at"])
    op.create_index("ix_impression_tenant_created", "recommendation_impressions", ["tenant_id", "created_at"])


def downgrade():
    op.drop_index("ix_impression_tenant_created", table_name="recommendation_impressions")
    op.drop_index("ix_recommendation_impressions_created_at", table_name="recommendation_impressions")
    op.drop_index("ix_recommendation_impressions_request_id", table_name="recommendation_impressions")
    op.drop_index("ix_recommendation_impressions_work_id", table_name="recommendation_impressions")
    op.drop_index("ix_recommendation_impressions_user_id", table_name="recommendation_impressions")
    op.drop_index("ix_recommendation_impressions_tenant_id", table_name="recommendation_impressions")
    op.drop_table("recommendation_impressions")
