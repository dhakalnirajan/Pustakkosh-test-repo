"""Align tenant user and collection schema with the SQLAlchemy models."""
from alembic import op
import sqlalchemy as sa

revision = "0006_user_collection_indexes"
down_revision = "0005_refresh_sessions"
branch_labels = None
depends_on = None


def _columns(table):
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    user_columns = _columns("users")
    if "is_active" not in user_columns:
        op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()))

    collection_columns = _columns("collections")
    if "created_at" not in collection_columns:
        op.add_column("collections", sa.Column("created_at", sa.DateTime(), nullable=True))
        op.execute(sa.text("UPDATE collections SET created_at=CURRENT_TIMESTAMP WHERE created_at IS NULL"))
        with op.batch_alter_table("collections") as batch:
            batch.alter_column("created_at", existing_type=sa.DateTime(), nullable=False, server_default=sa.func.now())

    unique_constraints = {constraint.get("name") for constraint in sa.inspect(op.get_bind()).get_unique_constraints("users")}
    if "uq_user_tenant_email" not in unique_constraints:
        with op.batch_alter_table("users") as batch:
            batch.create_unique_constraint("uq_user_tenant_email", ["tenant_id", "email"])

    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("works")}
    if "ix_work_tenant_title" not in indexes:
        op.create_index("ix_work_tenant_title", "works", ["tenant_id", "normalized_title"])
    if "ix_works_language" not in indexes:
        op.create_index("ix_works_language", "works", ["language"])


def downgrade():
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("works")}
    if "ix_works_language" in indexes:
        op.drop_index("ix_works_language", table_name="works")
    if "ix_work_tenant_title" in indexes:
        op.drop_index("ix_work_tenant_title", table_name="works")
    unique_constraints = {constraint.get("name") for constraint in sa.inspect(op.get_bind()).get_unique_constraints("users")}
    if "uq_user_tenant_email" in unique_constraints:
        with op.batch_alter_table("users") as batch:
            batch.drop_constraint("uq_user_tenant_email", type_="unique")
    if "created_at" in _columns("collections"):
        with op.batch_alter_table("collections") as batch:
            batch.drop_column("created_at")
    if "is_active" in _columns("users"):
        with op.batch_alter_table("users") as batch:
            batch.drop_column("is_active")
