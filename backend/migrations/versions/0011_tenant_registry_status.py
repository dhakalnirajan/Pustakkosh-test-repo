"""Add tenant registry status and subscription tier."""
from alembic import op
import sqlalchemy as sa

revision = "0011_tenant_registry_status"
down_revision = "0010_tenant_scoped_authors"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("tenants") as batch:
        batch.add_column(sa.Column("status", sa.String(length=24), nullable=False, server_default="active"))
        batch.add_column(sa.Column("subscription_tier", sa.String(length=32), nullable=False, server_default="free"))
        batch.create_index("ix_tenants_status", ["status"])
    op.execute("UPDATE tenants SET status = CASE WHEN is_active = 1 THEN 'active' ELSE 'suspended' END")

def downgrade():
    with op.batch_alter_table("tenants") as batch:
        batch.drop_index("ix_tenants_status")
        batch.drop_column("subscription_tier")
        batch.drop_column("status")
