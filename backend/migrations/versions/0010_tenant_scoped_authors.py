"""Tenant-scope author rows and split formerly global author links by tenant.

The old schema enforced global UNIQUE(name). Remove that constraint before creating
separate tenant-local author records. PostgreSQL uses ALTER TABLE in-place so the
referencing work_authors foreign key is never dropped/recreated; SQLite uses Alembic's
batch table rebuild because SQLite cannot drop a table-level UNIQUE constraint.
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_tenant_scoped_authors"
down_revision = "0009_sessions_and_jit"
branch_labels = None
depends_on = None


def _split_authors_by_work_tenant(conn, authors, works, links, tenant_ids):
    """Repoint legacy work-author links to an author row owned by that work tenant."""
    for author_id, author_name in conn.execute(sa.select(authors.c.id, authors.c.name)).all():
        linked_tenants = [row[0] for row in conn.execute(
            sa.select(works.c.tenant_id)
            .select_from(links.join(works, links.c.work_id == works.c.id))
            .where(links.c.author_id == author_id)
            .distinct().order_by(works.c.tenant_id)
        ).all()]
        if not linked_tenants:
            linked_tenants = [tenant_ids[0]]

        conn.execute(authors.update().where(authors.c.id == author_id).values(tenant_id=linked_tenants[0]))
        for tenant_id in linked_tenants[1:]:
            conn.execute(sa.insert(authors).values(name=author_name, tenant_id=tenant_id))
            new_author_id = conn.execute(
                sa.select(authors.c.id).where(
                    authors.c.name == author_name, authors.c.tenant_id == tenant_id
                )
            ).scalar_one()
            tenant_work_ids = sa.select(works.c.id).where(works.c.tenant_id == tenant_id)
            conn.execute(
                links.update()
                .where(links.c.author_id == author_id, links.c.work_id.in_(tenant_work_ids))
                .values(author_id=new_author_id)
            )


def upgrade():
    conn = op.get_bind()
    op.add_column("authors", sa.Column("tenant_id", sa.Integer(), nullable=True))

    tenants = sa.table("tenants", sa.column("id", sa.Integer()))
    tenant_ids = [row[0] for row in conn.execute(sa.select(tenants.c.id).order_by(tenants.c.id)).all()]
    authors = sa.table(
        "authors", sa.column("id", sa.Integer()), sa.column("name", sa.String()),
        sa.column("tenant_id", sa.Integer()),
    )
    works = sa.table("works", sa.column("id", sa.Integer()), sa.column("tenant_id", sa.Integer()))
    links = sa.table("work_authors", sa.column("work_id", sa.Integer()), sa.column("author_id", sa.Integer()))

    author_count = conn.execute(sa.select(sa.func.count()).select_from(authors)).scalar_one()
    if author_count and not tenant_ids:
        raise RuntimeError("Cannot migrate existing author rows without at least one tenant")
    if author_count:
        conn.execute(authors.update().values(tenant_id=tenant_ids[0]))

    if conn.dialect.name == "sqlite":
        # SQLite cannot drop UNIQUE(name) independently; rebuild this parent table.
        metadata = sa.MetaData()
        sa.Table("tenants", metadata, sa.Column("id", sa.Integer(), primary_key=True))
        replacement = sa.Table(
            "authors", metadata,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("name", sa.String(300), nullable=False),
            sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False),
            sa.UniqueConstraint("tenant_id", "name", name="uq_author_tenant_name"),
        )
        with op.batch_alter_table("authors", recreate="always", copy_from=replacement):
            pass
    elif conn.dialect.name == "postgresql":
        # Migration 0001 creates both a column-level unique constraint and an
        # explicitly named unique index on authors.name. Discover their names rather
        # than hard-coding a PostgreSQL-generated constraint name.
        inspector = sa.inspect(conn)
        for index in inspector.get_indexes("authors"):
            if index.get("unique") and index.get("column_names") == ["name"]:
                op.drop_index(index["name"], table_name="authors")
        for constraint in inspector.get_unique_constraints("authors"):
            if constraint.get("column_names") == ["name"] and constraint.get("name"):
                op.drop_constraint(constraint["name"], "authors", type_="unique")
        op.create_foreign_key(
            "fk_authors_tenant_id_tenants", "authors", "tenants",
            ["tenant_id"], ["id"], ondelete="CASCADE",
        )
        op.alter_column("authors", "tenant_id", existing_type=sa.Integer(), nullable=False)
        op.create_unique_constraint("uq_author_tenant_name", "authors", ["tenant_id", "name"])
    else:
        raise RuntimeError(f"Migration 0010 does not support dialect {conn.dialect.name!r}")

    # Refresh SQLAlchemy table metadata after SQLite's table rebuild. The lightweight
    # table constructs intentionally carry only the columns used in this migration.
    authors = sa.table(
        "authors", sa.column("id", sa.Integer()), sa.column("name", sa.String()),
        sa.column("tenant_id", sa.Integer()),
    )
    _split_authors_by_work_tenant(conn, authors, works, links, tenant_ids)

    op.create_index("ix_authors_name", "authors", ["name"])
    op.create_index("ix_authors_tenant_id", "authors", ["tenant_id"])


def downgrade():
    # Tenant-local duplicate author rows cannot be merged losslessly into the old
    # globally unique schema without rewriting WorkAuthor links. Refuse silently
    # destructive downgrade; restore from backup or write a deliberate merge.
    raise RuntimeError(
        "Migration 0010 is intentionally irreversible: tenant-scoped author rows "
        "may contain duplicate names across tenants. Restore a pre-migration backup to downgrade."
    )
