"""Add metadata embeddings and pgvector HNSW indexes (PostgreSQL only)."""
from alembic import op
import sqlalchemy as sa

revision = "0019_pgvector_embeddings"
down_revision = "0018_user_book_interactions"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        # SQLite remains the lightweight local/test database. Dense retrieval is
        # enabled only on PostgreSQL with pgvector installed.
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("ALTER TABLE works ADD COLUMN search_tsv tsvector")
    op.execute("""UPDATE works SET search_tsv = to_tsvector('simple',
        coalesce(title, '') || ' ' || coalesce(description, '') || ' ' || coalesce(subjects, ''))""")
    op.execute("CREATE INDEX ix_works_search_tsv ON works USING GIN (search_tsv)")
    op.execute("""CREATE FUNCTION pustakosh_works_search_tsv_update() RETURNS trigger AS $$
        BEGIN
          NEW.search_tsv := to_tsvector('simple', coalesce(NEW.title, '') || ' ' ||
            coalesce(NEW.description, '') || ' ' || coalesce(NEW.subjects, ''));
          RETURN NEW;
        END
        $$ LANGUAGE plpgsql""")
    op.execute("""CREATE TRIGGER trg_works_search_tsv_update BEFORE INSERT OR UPDATE OF title, description, subjects
        ON works FOR EACH ROW EXECUTE FUNCTION pustakosh_works_search_tsv_update()""")
    op.create_table(
        "book_embeddings",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("work_id", sa.Integer(), sa.ForeignKey("works.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_id", sa.String(160), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column("embedding", sa.Text(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("normalized", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("tenant_id", "work_id", "model_id", name="uq_book_embedding_model"),
        sa.CheckConstraint("dimension > 0 AND dimension <= 2000", name="ck_book_embedding_dimension"),
    )
    # pgvector's unbounded `vector` column allows multiple model dimensions.
    op.execute("ALTER TABLE book_embeddings ALTER COLUMN embedding TYPE vector USING embedding::vector")
    op.create_index("ix_book_embeddings_tenant_model", "book_embeddings", ["tenant_id", "model_id"])
    op.create_index("ix_book_embeddings_tenant_work", "book_embeddings", ["tenant_id", "work_id"])
    # HNSW indexes are dimension-specific expression indexes. Add another
    # dimension-specific index only after benchmarking a model family at scale.
    op.execute("""CREATE INDEX ix_book_embeddings_hnsw_384 ON book_embeddings
        USING hnsw ((embedding::vector(384)) vector_cosine_ops)
        WITH (m = 16, ef_construction = 64) WHERE dimension = 384""")
    op.execute("""CREATE INDEX ix_book_embeddings_hnsw_768 ON book_embeddings
        USING hnsw ((embedding::vector(768)) vector_cosine_ops)
        WITH (m = 16, ef_construction = 64) WHERE dimension = 768""")


def downgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.drop_table("book_embeddings")
        op.execute("DROP TRIGGER IF EXISTS trg_works_search_tsv_update ON works")
        op.execute("DROP FUNCTION IF EXISTS pustakosh_works_search_tsv_update()")
        op.execute("DROP INDEX IF EXISTS ix_works_search_tsv")
        op.execute("ALTER TABLE works DROP COLUMN IF EXISTS search_tsv")
        # Do not drop the shared vector extension; other application schemas may use it.
