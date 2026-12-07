"""Tenant-scope model-linked data and add reader preferences/feedback/features."""
from alembic import op
import sqlalchemy as sa

revision = "0007_personalization_tenant_feedback"
down_revision = "0006_user_collection_indexes"
branch_labels = None
depends_on = None


def _cols(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _uniques(table):
    return {c.get("name") for c in sa.inspect(op.get_bind()).get_unique_constraints(table)}


def upgrade():
    bind = op.get_bind()
    # Backfill tenant ownership through the owning work/collection/user before making it mandatory.
    if "tenant_id" not in _cols("editions"):
        op.add_column("editions", sa.Column("tenant_id", sa.Integer(), nullable=True))
        op.execute(sa.text("UPDATE editions SET tenant_id=(SELECT tenant_id FROM works WHERE works.id=editions.work_id)"))
        with op.batch_alter_table("editions") as batch:
            batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
            if "uq_editions_isbn13" in _uniques("editions"):
                batch.drop_constraint("uq_editions_isbn13", type_="unique")
            if "uq_editions_isbn10" in _uniques("editions"):
                batch.drop_constraint("uq_editions_isbn10", type_="unique")
            batch.create_foreign_key("fk_editions_tenant_id_tenants", "tenants", ["tenant_id"], ["id"])
            batch.create_unique_constraint("uq_editions_tenant_isbn13", ["tenant_id", "isbn13"])
            batch.create_unique_constraint("uq_editions_tenant_isbn10", ["tenant_id", "isbn10"])
        op.create_index("ix_editions_tenant_id", "editions", ["tenant_id"])
        op.create_index("ix_editions_tenant_work", "editions", ["tenant_id", "work_id"])

    if "tenant_id" not in _cols("source_records"):
        op.add_column("source_records", sa.Column("tenant_id", sa.Integer(), nullable=True))
        op.execute(sa.text("UPDATE source_records SET tenant_id=(SELECT tenant_id FROM works WHERE works.id=source_records.work_id)"))
        op.execute(sa.text("UPDATE source_records SET tenant_id=1 WHERE tenant_id IS NULL"))
        with op.batch_alter_table("source_records") as batch:
            batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
            if "uq_source_record_key" in _uniques("source_records"):
                batch.drop_constraint("uq_source_record_key", type_="unique")
            batch.create_foreign_key("fk_source_records_tenant_id_tenants", "tenants", ["tenant_id"], ["id"])
            batch.create_unique_constraint("uq_source_record_tenant_key", ["tenant_id", "source", "source_key"])
        op.create_index("ix_source_records_tenant_id", "source_records", ["tenant_id"])

    for table, owner_sql in (
        ("collection_items", "SELECT tenant_id FROM collections WHERE collections.id=collection_items.collection_id"),
        ("ratings", "SELECT tenant_id FROM users WHERE users.id=ratings.user_id"),
        ("reading_progress", "SELECT tenant_id FROM users WHERE users.id=reading_progress.user_id"),
    ):
        if "tenant_id" not in _cols(table):
            op.add_column(table, sa.Column("tenant_id", sa.Integer(), nullable=True))
            op.execute(sa.text(f"UPDATE {table} SET tenant_id=({owner_sql})"))
            op.execute(sa.text(f"UPDATE {table} SET tenant_id=1 WHERE tenant_id IS NULL"))
            with op.batch_alter_table(table) as batch:
                batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
                batch.create_foreign_key(f"fk_{table}_tenant_id_tenants", "tenants", ["tenant_id"], ["id"])
                if table == "collection_items" and "uq_collection_work" in _uniques(table):
                    batch.drop_constraint("uq_collection_work", type_="unique")
                    batch.create_unique_constraint("uq_collection_tenant_work", ["tenant_id", "collection_id", "work_id"])
                elif table == "ratings" and "uq_rating_user_work" in _uniques(table):
                    batch.drop_constraint("uq_rating_user_work", type_="unique")
                    batch.create_unique_constraint("uq_rating_tenant_user_work", ["tenant_id", "user_id", "work_id"])
                elif table == "reading_progress" and "uq_progress_user_work" in _uniques(table):
                    batch.drop_constraint("uq_progress_user_work", type_="unique")
                    batch.create_unique_constraint("uq_progress_tenant_user_work", ["tenant_id", "user_id", "work_id"])
            op.create_index(f"ix_{table}_tenant_id", table, ["tenant_id"])

    op.create_table(
        "reader_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("preferences", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_reader_profile_tenant_user"),
    )
    op.create_index("ix_reader_profiles_tenant_id", "reader_profiles", ["tenant_id"])
    op.create_index("ix_reader_profiles_user_id", "reader_profiles", ["user_id"])

    op.create_table(
        "recommendation_feedback",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("request_id", sa.String(64), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(80)),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "user_id", "request_id", "work_id", name="uq_feedback_request_item"),
    )
    op.create_index("ix_recommendation_feedback_tenant_id", "recommendation_feedback", ["tenant_id"])
    op.create_index("ix_recommendation_feedback_user_id", "recommendation_feedback", ["user_id"])
    op.create_index("ix_recommendation_feedback_work_id", "recommendation_feedback", ["work_id"])
    op.create_index("ix_recommendation_feedback_created_at", "recommendation_feedback", ["created_at"])
    op.create_index("ix_feedback_tenant_created", "recommendation_feedback", ["tenant_id", "created_at"])

    op.create_table(
        "user_feature_snapshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subject_scores", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("author_scores", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("recent_work_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("interaction_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_user_features_tenant_user"),
    )
    op.create_index("ix_user_feature_snapshots_tenant_id", "user_feature_snapshots", ["tenant_id"])
    op.create_index("ix_user_feature_snapshots_user_id", "user_feature_snapshots", ["user_id"])


def downgrade():
    for table in ("user_feature_snapshots", "recommendation_feedback", "reader_profiles"):
        op.drop_table(table)
    # Keep tenant columns/constraints on interaction tables during downgrade: dropping them
    # could merge previously isolated uniqueness domains and is intentionally not automated.
