"""Tenant-bind refresh sessions and add time-boxed JIT grants."""
from alembic import op
import sqlalchemy as sa

revision = "0009_sessions_and_jit"
down_revision = "0008_audit_events"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("refresh_sessions") as batch:
        batch.add_column(sa.Column("tenant_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("last_used_at", sa.DateTime(), nullable=True))
    op.execute("UPDATE refresh_sessions SET tenant_id = (SELECT tenant_id FROM users WHERE users.id = refresh_sessions.user_id)")
    with op.batch_alter_table("refresh_sessions") as batch:
        batch.alter_column("tenant_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key("fk_refresh_sessions_tenant", "tenants", ["tenant_id"], ["id"], ondelete="CASCADE")
        batch.create_index("ix_refresh_sessions_tenant_id", ["tenant_id"])
    op.create_table(
        "jit_role_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("granted_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("granted_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_jit_role_grants_tenant_id", "jit_role_grants", ["tenant_id"])
    op.create_index("ix_jit_role_grants_user_id", "jit_role_grants", ["user_id"])
    op.create_index("ix_jit_role_grants_granted_by_user_id", "jit_role_grants", ["granted_by_user_id"])
    op.create_index("ix_jit_role_grants_expires_at", "jit_role_grants", ["expires_at"])
    op.create_index("ix_jit_tenant_user_expiry", "jit_role_grants", ["tenant_id", "user_id", "expires_at"])

def downgrade():
    op.drop_table("jit_role_grants")
    with op.batch_alter_table("refresh_sessions") as batch:
        batch.drop_index("ix_refresh_sessions_tenant_id")
        batch.drop_constraint("fk_refresh_sessions_tenant", type_="foreignkey")
        batch.drop_column("last_used_at")
        batch.drop_column("tenant_id")
