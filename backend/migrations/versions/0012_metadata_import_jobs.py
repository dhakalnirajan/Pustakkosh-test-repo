"""Create tenant-scoped asynchronous metadata import jobs."""
from alembic import op
import sqlalchemy as sa
revision = "0012_metadata_import_jobs"
down_revision = "0011_tenant_registry_status"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "metadata_import_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("s3_key", sa.String(length=1024), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False, server_default="metadata-csv"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_metadata_import_jobs_tenant_id", "metadata_import_jobs", ["tenant_id"])
    op.create_index("ix_metadata_import_jobs_requested_by_user_id", "metadata_import_jobs", ["requested_by_user_id"])
    op.create_index("ix_metadata_import_jobs_status", "metadata_import_jobs", ["status"])
    op.create_index("ix_metadata_import_tenant_created", "metadata_import_jobs", ["tenant_id", "created_at"])
    op.create_index("ix_metadata_import_tenant_status", "metadata_import_jobs", ["tenant_id", "status"])

def downgrade():
    op.drop_index("ix_metadata_import_tenant_status", table_name="metadata_import_jobs")
    op.drop_index("ix_metadata_import_tenant_created", table_name="metadata_import_jobs")
    op.drop_index("ix_metadata_import_jobs_status", table_name="metadata_import_jobs")
    op.drop_index("ix_metadata_import_jobs_requested_by_user_id", table_name="metadata_import_jobs")
    op.drop_index("ix_metadata_import_jobs_tenant_id", table_name="metadata_import_jobs")
    op.drop_table("metadata_import_jobs")
