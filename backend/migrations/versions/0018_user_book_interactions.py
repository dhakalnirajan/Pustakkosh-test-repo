"""Add append-only interaction events and current user/book state projection."""
from alembic import op
import sqlalchemy as sa

revision = "0018_user_book_interactions"
down_revision = "0017_source_training_permission"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "user_book_interactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("interaction_type", sa.String(40), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("session_id", sa.String(96), nullable=True),
        sa.Column("surface", sa.String(40), nullable=True),
        sa.Column("idempotency_key", sa.String(96), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", "idempotency_key", name="uq_interaction_idempotency"),
        sa.CheckConstraint("interaction_type IN ('impression','click','dwell','like','unlike','dislike','undislike','rating','rating_clear','wishlist_add','wishlist_remove','tbr_add','tbr_remove','reading_start','reading_progress','reading_finish','dnf','share','orbit_center','orbit_open','search_click','rec_click','rec_dismiss','rec_feedback_pos','rec_feedback_neg','explain_open','save','collection_add','collection_remove','collection_reorder')", name="ck_interaction_type"),
        sa.CheckConstraint("interaction_type != 'rating' OR (value IS NOT NULL AND value >= 1 AND value <= 5)", name="ck_interaction_rating_value"),
        sa.CheckConstraint("interaction_type != 'reading_progress' OR (value IS NOT NULL AND value >= 0 AND value <= 100)", name="ck_interaction_progress_value"),
    )
    for col in ("tenant_id", "user_id", "work_id", "interaction_type", "created_at"):
        op.create_index(f"ix_user_book_interactions_{col}", "user_book_interactions", [col])
    op.create_index("ix_interaction_user_created", "user_book_interactions", ["tenant_id", "user_id", "created_at"])
    op.create_index("ix_interaction_work_type_created", "user_book_interactions", ["tenant_id", "work_id", "interaction_type", "created_at"])
    op.create_index("ix_interaction_request", "user_book_interactions", ["request_id"])

    op.create_table(
        "user_book_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("is_liked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_disliked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rating", sa.Float(), nullable=True),
        sa.Column("in_wishlist", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("in_tbr", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reading_status", sa.String(20), nullable=False, server_default="none"),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "user_id", "work_id", name="uq_user_book_state"),
    )
    for col in ("tenant_id", "user_id", "work_id"):
        op.create_index(f"ix_user_book_state_{col}", "user_book_state", [col])
    op.create_index("ix_user_book_state_user", "user_book_state", ["tenant_id", "user_id", "updated_at"])


def downgrade():
    op.drop_table("user_book_state")
    op.drop_table("user_book_interactions")
