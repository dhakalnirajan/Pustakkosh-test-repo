"""Regression test for splitting globally deduplicated v1 authors during migration."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_legacy_author_links_are_split_by_tenant(tmp_path):
    backend_dir = Path(__file__).resolve().parents[1]
    database = tmp_path / "legacy-authors.sqlite3"
    env = os.environ.copy()
    env.update({
        "APP_ENV": "development",
        "DATABASE_URL": f"sqlite:///{database}",
        "PYTHONPATH": str(backend_dir),
    })

    # Recreate the pre-author-tenant schema and add a single old-style global author
    # connected to works owned by two tenants.
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0009_sessions_and_jit"],
        cwd=backend_dir, env=env, check=True, capture_output=True, text=True,
    )
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO tenants(id,slug,name,is_active,created_at) "
            "VALUES(2,'tenant-b','Tenant B',1,CURRENT_TIMESTAMP)"
        )
        conn.execute(
            "INSERT INTO works(id,title,normalized_title,tenant_id) "
            "VALUES(100,'Tenant A Work','tenant a work',1),"
            "(200,'Tenant B Work','tenant b work',2)"
        )
        conn.execute("INSERT INTO authors(id,name) VALUES(10,'Shared Legacy Author')")
        conn.execute("INSERT INTO work_authors(work_id,author_id) VALUES(100,10),(200,10)")
        conn.commit()

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=backend_dir, env=env, check=True, capture_output=True, text=True,
    )

    with sqlite3.connect(database) as conn:
        authors = conn.execute(
            "SELECT id,name,tenant_id FROM authors WHERE name='Shared Legacy Author' ORDER BY tenant_id"
        ).fetchall()
        ownership = conn.execute(
            "SELECT wa.work_id,w.tenant_id,a.tenant_id FROM work_authors wa "
            "JOIN works w ON w.id=wa.work_id JOIN authors a ON a.id=wa.author_id "
            "ORDER BY wa.work_id"
        ).fetchall()

    assert [row[2] for row in authors] == [1, 2]
    assert authors[0][0] != authors[1][0]
    assert ownership == [(100, 1, 1), (200, 2, 2)]
