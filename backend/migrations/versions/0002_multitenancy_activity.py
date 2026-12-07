"""Add tenant ownership and reader activity to the original 1.0 schema."""
from alembic import op
import sqlalchemy as sa
revision="0002_multitenancy_activity";down_revision="0001_initial";branch_labels=None;depends_on=None

def _columns(table):return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
def _tables():return set(sa.inspect(op.get_bind()).get_table_names())
def upgrade():
    if "tenants" not in _tables():
        op.create_table("tenants",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("slug",sa.String(80),nullable=False),sa.Column("name",sa.String(160),nullable=False),sa.Column("is_active",sa.Boolean(),nullable=False,server_default=sa.true()),sa.Column("created_at",sa.DateTime(),nullable=False,server_default=sa.func.now()))
        op.create_index("ix_tenants_slug","tenants",["slug"],unique=True)
    bind=op.get_bind()
    if not bind.execute(sa.text("SELECT id FROM tenants WHERE slug='public'")).first():
        bind.execute(sa.text("INSERT INTO tenants (id,slug,name,is_active,created_at) VALUES (1,'public','Pustakosh Public Catalog',TRUE,CURRENT_TIMESTAMP)"))
    for table in ("users","works","collections"):
        if table in _tables() and "tenant_id" not in _columns(table):
            op.add_column(table,sa.Column("tenant_id",sa.Integer(),nullable=True,server_default="1"))
            op.execute(sa.text(f"UPDATE {table} SET tenant_id=1 WHERE tenant_id IS NULL"))
            with op.batch_alter_table(table) as batch:
                batch.create_foreign_key(f"fk_{table}_tenant_id_tenants","tenants",["tenant_id"],["id"])
                batch.alter_column("tenant_id",existing_type=sa.Integer(),nullable=False,server_default="1")
            op.create_index(f"ix_{table}_tenant_id",table,["tenant_id"])
    if "works" in _tables() and "created_at" not in _columns("works"):
        op.add_column("works",sa.Column("created_at",sa.DateTime(),nullable=True))
        op.execute(sa.text("UPDATE works SET created_at=CURRENT_TIMESTAMP WHERE created_at IS NULL"))
        with op.batch_alter_table("works") as batch:batch.alter_column("created_at",existing_type=sa.DateTime(),nullable=False,server_default=sa.func.now())
    # Original v1 used a globally unique email index. Email uniqueness is now tenant-scoped.
    for idx in sa.inspect(bind).get_indexes("users"):
        if idx["name"]=="ix_users_email" and idx.get("unique"):
            op.drop_index("ix_users_email",table_name="users");op.create_index("ix_users_email","users",["email"],unique=False)
    # ISBN-10 is also unique at edition level; v1 only constrained ISBN-13.
    constraints=sa.inspect(bind).get_unique_constraints("editions")
    if not any(c.get("name")=="uq_editions_isbn10" for c in constraints):
        with op.batch_alter_table("editions") as batch:batch.create_unique_constraint("uq_editions_isbn10",["isbn10"])
    if "activities" not in _tables():
        op.create_table("activities",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("tenant_id",sa.Integer(),sa.ForeignKey("tenants.id"),nullable=False),sa.Column("user_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="CASCADE"),nullable=False),sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),nullable=False),sa.Column("event_type",sa.String(32),nullable=False),sa.Column("dwell_seconds",sa.Integer(),nullable=False,server_default="0"),sa.Column("created_at",sa.DateTime(),nullable=False,server_default=sa.func.now()))
        for col in ("tenant_id","user_id","work_id","created_at"):op.create_index(f"ix_activities_{col}","activities",[col])

def downgrade():
    if "activities" in _tables():op.drop_table("activities")
    for table in ("collections","works","users"):
        if table in _tables() and "tenant_id" in _columns(table):
            op.drop_index(f"ix_{table}_tenant_id",table_name=table)
            with op.batch_alter_table(table) as batch:batch.drop_constraint(f"fk_{table}_tenant_id_tenants",type_="foreignkey");batch.drop_column("tenant_id")
    if "works" in _tables() and "created_at" in _columns("works"):
        with op.batch_alter_table("works") as batch:batch.drop_column("created_at")
    if "tenants" in _tables():op.drop_index("ix_tenants_slug",table_name="tenants");op.drop_table("tenants")
