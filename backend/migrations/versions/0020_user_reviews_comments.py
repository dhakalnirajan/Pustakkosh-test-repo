"""Add tenant-scoped first-party reviews and moderated comments."""
from alembic import op
import sqlalchemy as sa

revision = "0020_user_reviews_comments"
down_revision = "0019_pgvector_embeddings"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(240), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("contains_spoilers", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("moderation_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("moderation_reason", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "user_id", "work_id", name="uq_user_review_tenant_user_work"),
        sa.CheckConstraint("rating IS NULL OR (rating >= 1 AND rating <= 5)", name="ck_user_review_rating"),
        sa.CheckConstraint("moderation_status IN ('pending','approved','rejected','hidden')", name="ck_user_review_moderation_status"),
    )
    for col in ("tenant_id", "user_id", "work_id", "moderation_status"):
        op.create_index(f"ix_user_reviews_{col}", "user_reviews", [col])
    op.create_index("ix_user_reviews_public", "user_reviews", ["tenant_id", "work_id", "moderation_status", "created_at"])

    op.create_table(
        "review_comments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("review_id", sa.Integer(), sa.ForeignKey("user_reviews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("moderation_status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("moderation_reason", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("moderation_status IN ('pending','approved','rejected','hidden')", name="ck_review_comment_moderation_status"),
    )
    for col in ("tenant_id", "review_id", "user_id", "moderation_status"):
        op.create_index(f"ix_review_comments_{col}", "review_comments", [col])
    op.create_index("ix_review_comments_public", "review_comments", ["tenant_id", "review_id", "moderation_status", "created_at"])


def downgrade():
    op.drop_table("review_comments")
    op.drop_table("user_reviews")
