"""Store rating update time for leak-free temporal recommendation training."""
from alembic import op
import sqlalchemy as sa
revision="0004_rating_timestamp";down_revision="0003_user_roles";branch_labels=None;depends_on=None

def upgrade():
    cols={c["name"] for c in sa.inspect(op.get_bind()).get_columns("ratings")}
    if "updated_at" not in cols:
        op.add_column("ratings",sa.Column("updated_at",sa.DateTime(),nullable=True))
        op.execute(sa.text("UPDATE ratings SET updated_at=CURRENT_TIMESTAMP WHERE updated_at IS NULL"))
        with op.batch_alter_table("ratings") as batch:batch.alter_column("updated_at",existing_type=sa.DateTime(),nullable=False,server_default=sa.func.now())

def downgrade():
    cols={c["name"] for c in sa.inspect(op.get_bind()).get_columns("ratings")}
    if "updated_at" in cols:
        with op.batch_alter_table("ratings") as batch:batch.drop_column("updated_at")
