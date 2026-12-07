"""Add explicit catalog/admin roles; all existing accounts remain readers."""
from alembic import op
import sqlalchemy as sa
revision="0003_user_roles";down_revision="0002_multitenancy_activity";branch_labels=None;depends_on=None

def upgrade():
    cols={c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "role" not in cols:op.add_column("users",sa.Column("role",sa.String(32),nullable=False,server_default="reader"))

def downgrade():
    cols={c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "role" in cols:op.drop_column("users","role")
