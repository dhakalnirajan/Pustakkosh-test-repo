import csv
import gzip
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import (Tenant, User, Work, Author, WorkAuthor, Activity, Rating,
                        RecommendationFeedback, SourceRecord)
from pustakosh_ml.export_training_data import export_tenant
from pustakosh_ml.export_openlibrary import export as export_openlibrary
from pustakosh_ml.load_export import load_export


def _gzip_dump(path: Path, rows):
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        for key, data in rows:
            stream.write("/type/record\t" + key + "\t1\t2026-01-01T00:00:00Z\t" + json.dumps(data) + "\n")


def test_openlibrary_dump_joiner_exports_metadata_only(tmp_path):
    works = tmp_path / "works.txt.gz"
    authors = tmp_path / "authors.txt.gz"
    editions = tmp_path / "editions.txt.gz"
    _gzip_dump(works, [("/works/OL1W", {
        "title": "Nepali Science", "authors": [{"author": {"key": "/authors/OL1A"}}],
        "languages": [{"key": "/languages/nep"}], "subjects": ["science", "Nepal"],
        "description": {"value": "Bibliographic description"}, "covers": [123]
    })])
    _gzip_dump(authors, [("/authors/OL1A", {"name": "Test Author"})])
    _gzip_dump(editions, [("/books/OL1M", {
        "works": [{"key": "/works/OL1W"}], "isbn_13": ["9781234567890"],
        "publishers": ["Test Press"], "publish_date": ["2020"]
    })])
    output = tmp_path / "catalog.csv"
    assert export_openlibrary(works, output, authors, editions) == 1
    with output.open(encoding="utf-8", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["title"] == "Nepali Science"
    assert row["authors"] == "Test Author"
    assert row["language"] == "nep"
    assert row["isbn13"] == "9781234567890"
    assert row["publisher"] == "Test Press"
    assert row["cover_url"].endswith("123-M.jpg")
    assert "full_text" not in row and "contents" not in row
    assert row["training_allowed"] == "false"
    authorized_output = tmp_path / "catalog-training-authorized.csv"
    export_openlibrary(works, authorized_output, authors, editions, training_authorized=True)
    with authorized_output.open(encoding="utf-8", newline="") as stream:
        authorized_row = next(csv.DictReader(stream))
    assert authorized_row["training_allowed"] == "true"


def test_export_is_tenant_scoped_pseudonymized_and_deduplicates_feedback(tmp_path, monkeypatch):
    db_path = tmp_path / "source.db"
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        t1 = Tenant(slug="tenant-a", name="Tenant A", is_active=True)
        t2 = Tenant(slug="tenant-b", name="Tenant B", is_active=True)
        db.add_all([t1, t2]); db.flush()
        user1 = User(tenant_id=t1.id, email="a@example.test", password_hash="x", display_name="A")
        user2 = User(tenant_id=t2.id, email="b@example.test", password_hash="x", display_name="B")
        work1 = Work(tenant_id=t1.id, title="Tenant A Book", normalized_title="tenant a book")
        work2 = Work(tenant_id=t2.id, title="Tenant B Book", normalized_title="tenant b book")
        work_without_permission = Work(tenant_id=t1.id, title="No Training Rights Book", normalized_title="no training rights book")
        db.add_all([user1, user2, work1, work2, work_without_permission]); db.flush()
        for tenant_id, work in ((t1.id, work1), (t2.id, work2)):
            payload = json.dumps({"title": work.title, "training_fixture": True})
            import hashlib
            db.add(SourceRecord(tenant_id=tenant_id, source="test_fixture", source_key=f"work:{work.id}",
                                payload_hash=hashlib.sha256(payload.encode()).hexdigest(), work_id=work.id,
                                raw_json=payload, training_allowed=True))
        db.flush()
        db.add(Activity(tenant_id=t1.id, user_id=user1.id, work_id=work1.id, event_type="view", dwell_seconds=30))
        db.add(Activity(tenant_id=t1.id, user_id=user1.id, work_id=work_without_permission.id, event_type="view", dwell_seconds=60))
        # The API mirrors these in activities; export must only source each signal once.
        db.add(Activity(tenant_id=t1.id, user_id=user1.id, work_id=work1.id, event_type="rate", dwell_seconds=0))
        db.add(Rating(tenant_id=t1.id, user_id=user1.id, work_id=work1.id, value=5))
        db.add(Activity(tenant_id=t1.id, user_id=user1.id, work_id=work1.id, event_type="recommendation_useful", dwell_seconds=0))
        db.add(RecommendationFeedback(tenant_id=t1.id, user_id=user1.id, work_id=work1.id,
                                       request_id="request-1", value=1, reason="relevant"))
        db.add(Activity(tenant_id=t2.id, user_id=user2.id, work_id=work2.id, event_type="view", dwell_seconds=50))
        db.commit()
        selected_tenant = t1.id
        raw_ids = {str(t1.id), str(user1.id), str(work1.id)}
    engine.dispose()
    monkeypatch.setenv("DATASET_PSEUDONYMIZATION_KEY", "k" * 48)
    tenant_dir = export_tenant(f"sqlite:///{db_path}", selected_tenant, tmp_path / "exports", version="20261204T120000000000Z")
    catalog = list(csv.DictReader((tenant_dir / "catalog.csv").open(encoding="utf-8", newline="")))
    events = list(csv.DictReader((tenant_dir / "interactions.csv").open(encoding="utf-8", newline="")))
    assert len(catalog) == 1 and catalog[0]["title"] == "Tenant A Book"
    assert all(row["event_type"] != "view" or row["dwell_seconds"] != "60" for row in events)
    assert all("Tenant B" not in str(row) for row in catalog + events)
    event_types = [row["event_type"] for row in events]
    assert sorted(event_types) == ["rate", "recommendation_useful", "view"]
    manifest = json.loads((tenant_dir / "manifest.json").read_text())
    assert manifest["schema_version"] == 3
    assert manifest["tenant_id_redacted"] is True
    assert manifest["includes_recommendation_feedback"] is True
    assert manifest["metadata_training_authorized"] is True
    loaded_catalog, loaded_events, loaded_manifest = load_export(tenant_dir)
    assert len(loaded_catalog) == 1 and len(loaded_events) == 3
    assert loaded_manifest["schema_version"] == 3
    for row in catalog:
        assert row["tenant_id"].startswith("tenant_") and row["work_id"].startswith("work_")
        assert row["tenant_id"] not in raw_ids and row["work_id"] not in raw_ids
    for row in events:
        assert row["tenant_id"].startswith("tenant_") and row["user_id"].startswith("user_") and row["work_id"].startswith("work_")
        assert row["tenant_id"] not in raw_ids and row["user_id"] not in raw_ids and row["work_id"] not in raw_ids
    assert (tenant_dir.parent / "latest").is_symlink()
    # Immutable versions cannot be overwritten.
    import pytest
    with pytest.raises(FileExistsError):
        export_tenant(f"sqlite:///{db_path}", selected_tenant, tmp_path / "exports", version="20261204T120000000000Z")
