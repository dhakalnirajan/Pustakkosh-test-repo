"""Create the original Pustakosh 1.0 schema with a stable migration snapshot."""
from alembic import op
import sqlalchemy as sa
revision="0001_initial";down_revision=None;branch_labels=None;depends_on=None

def upgrade():
    op.create_table("users",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("email",sa.String(320),nullable=False),
        sa.Column("password_hash",sa.String(255),nullable=False),sa.Column("display_name",sa.String(100),nullable=False),
        sa.Column("created_at",sa.DateTime(),nullable=False))
    op.create_index("ix_users_email","users",["email"],unique=True)
    op.create_table("works",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("title",sa.String(500),nullable=False),
        sa.Column("normalized_title",sa.String(500),nullable=False),sa.Column("description",sa.Text()),
        sa.Column("language",sa.String(16)),sa.Column("subjects",sa.Text()),sa.Column("cover_url",sa.String(1000)))
    op.create_index("ix_works_title","works",["title"]);op.create_index("ix_works_normalized_title","works",["normalized_title"])
    op.create_table("authors",sa.Column("id",sa.Integer(),primary_key=True),sa.Column("name",sa.String(300),nullable=False,unique=True))
    op.create_index("ix_authors_name","authors",["name"],unique=True)
    op.create_table("editions",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),nullable=False),
        sa.Column("isbn10",sa.String(10)),sa.Column("isbn13",sa.String(13)),sa.Column("publisher",sa.String(300)),
        sa.Column("publish_year",sa.Integer()),sa.Column("page_count",sa.Integer()),sa.Column("format",sa.String(50)),
        sa.UniqueConstraint("isbn13",name="uq_editions_isbn13"))
    op.create_index("ix_editions_work_id","editions",["work_id"])
    op.create_table("work_authors",
        sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),primary_key=True),
        sa.Column("author_id",sa.Integer(),sa.ForeignKey("authors.id",ondelete="CASCADE"),primary_key=True))
    op.create_table("source_records",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("source",sa.String(80),nullable=False),
        sa.Column("source_key",sa.String(300),nullable=False),sa.Column("payload_hash",sa.String(64),nullable=False),
        sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id")),sa.Column("raw_json",sa.Text(),nullable=False),
        sa.Column("imported_at",sa.DateTime(),nullable=False),sa.UniqueConstraint("source","source_key",name="uq_source_record_key"))
    op.create_index("ix_source_records_source","source_records",["source"])
    op.create_table("collections",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("owner_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="CASCADE"),nullable=False),
        sa.Column("name",sa.String(160),nullable=False),sa.Column("is_public",sa.Boolean(),nullable=False))
    op.create_index("ix_collections_owner_id","collections",["owner_id"])
    op.create_table("collection_items",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("collection_id",sa.Integer(),sa.ForeignKey("collections.id",ondelete="CASCADE"),nullable=False),
        sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),nullable=False),sa.Column("position",sa.Integer(),nullable=False),
        sa.UniqueConstraint("collection_id","work_id",name="uq_collection_work"))
    op.create_table("ratings",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("user_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="CASCADE"),nullable=False),
        sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),nullable=False),sa.Column("value",sa.Float(),nullable=False),
        sa.UniqueConstraint("user_id","work_id",name="uq_rating_user_work"))
    op.create_table("reading_progress",
        sa.Column("id",sa.Integer(),primary_key=True),sa.Column("user_id",sa.Integer(),sa.ForeignKey("users.id",ondelete="CASCADE"),nullable=False),
        sa.Column("work_id",sa.Integer(),sa.ForeignKey("works.id",ondelete="CASCADE"),nullable=False),sa.Column("locator",sa.String(500)),
        sa.Column("percent",sa.Float(),nullable=False),sa.Column("updated_at",sa.DateTime(),nullable=False),
        sa.UniqueConstraint("user_id","work_id",name="uq_progress_user_work"))

def downgrade():
    op.drop_table("reading_progress");op.drop_table("ratings");op.drop_table("collection_items")
    op.drop_index("ix_collections_owner_id",table_name="collections");op.drop_table("collections")
    op.drop_index("ix_source_records_source",table_name="source_records");op.drop_table("source_records")
    op.drop_table("work_authors");op.drop_index("ix_editions_work_id",table_name="editions");op.drop_table("editions")
    op.drop_index("ix_authors_name",table_name="authors");op.drop_table("authors")
    op.drop_index("ix_works_normalized_title",table_name="works");op.drop_index("ix_works_title",table_name="works");op.drop_table("works")
    op.drop_index("ix_users_email",table_name="users");op.drop_table("users")
