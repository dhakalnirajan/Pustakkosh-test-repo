import csv
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db import Base, get_db
from app.main import app
from app.models import Tenant, Work, CommunityBookStats, ExternalBookReview
from ml.pustakosh_ml.source_adapters import normalize_goodreads, normalize_books_library, normalize_books_dataset
from ml.pustakosh_ml.import_catalog import import_rows, clean_cover_url
from ml.pustakosh_ml.source_adapters import normalize_amazon_book, normalize_amazon_review


def test_goodreads_adapter_maps_aggregate_dictionary_without_inventing_review_text():
    raw = {
        "url": "https://www.goodreads.com/book/show/123-example",
        "id": "123-example", "name": "A Test Book", "author": '["Writer One", "Writer Two"]',
        "star_rating": 4.23, "num_ratings": 1234, "num_reviews": "58",
        "summary": "A short summary", "genres": '["Science", "History"]',
        "first_published": "9/4/2012", "about_author": '{"name":"Writer One","num_books":4}',
        "community_reviews": '{"5_stars":{"reviews_num":320,"reviews_percentage":51},"4_stars":{"reviews_num":164,"reviews_percentage":26},"3_stars":{"reviews_num":106,"reviews_percentage":17},"2_stars":{"reviews_num":28,"reviews_percentage":4},"1_stars":{"reviews_num":5,"reviews_percentage":0}}',
    }
    row = normalize_goodreads(raw, display_rights=True, training_rights=True)
    assert row["title"] == "A Test Book"
    assert row["authors"] == ["Writer One", "Writer Two"]
    assert row["external_rating"] == 4.23
    assert row["rating_count"] == 1234
    assert row["review_count"] == 58
    assert row["rating_distribution"]["5"]["count"] == 320
    assert row["review_text"] is None
    assert row["training_allowed"] is True
    assert row["source_url"].startswith("https://www.goodreads.com/")


def test_other_huggingface_book_dataset_adapters():
    library = normalize_books_library({
        "Title": "A Library Book", "Authors": "By Writer Name", "Description": "Metadata only",
        "Category": "Fiction , General", "Publisher": "Press", "Publish Date (Year)": "1998",
    })
    assert library["title"] == "A Library Book"
    assert library["authors"] == ["Writer Name"]
    assert library["publisher"] == "Press"
    assert library["publish_year"] == 1998
    dataset = normalize_books_dataset({"ISBN": "074322678X", "Book-Title": "A Dataset Book", "Book-Author": "A Writer"})
    assert dataset["isbn"] == "074322678X"
    assert dataset["authors"] == ["A Writer"]


def test_restricted_goodreads_import_requires_attestation_and_stores_source_attributed_stats(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'catalog.db'}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO tenants (slug,name,is_active,status,subscription_tier,created_at) VALUES ('public','Public',1,'active','free','2026-01-01 00:00:00')")
    source = tmp_path / "goodreads.csv"
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["source", "source_key", "title", "authors", "subjects", "external_rating", "rating_count", "review_count", "rating_distribution", "source_url", "attribution", "data_license", "display_allowed", "training_allowed"])
        writer.writeheader()
        writer.writerow({
            "source": "brightdata_goodreads", "source_key": "goodreads-1", "title": "Imported Goodreads Work",
            "authors": '["Author A"]', "subjects": '["Science"]', "external_rating": "4.4",
            "rating_count": "100", "review_count": "20",
            "rating_distribution": '{"5":{"count":50,"percentage":50},"4":{"count":30,"percentage":30}}',
            "source_url": "https://www.goodreads.com/book/show/goodreads-1",
            "attribution": "Goodreads book data via Bright Data", "data_license": "bright-data-master-service-agreement",
            "display_allowed": "true", "training_allowed": "false",
        })
    rights = tmp_path / "rights.json"
    rights.write_text(json.dumps({"sources": {"brightdata_goodreads": {
        "metadata_import": True, "training_use": False, "public_display": True, "approved_by": "Data counsel",
        "terms_url": "https://brightdata.com/legal", "expires_at": "2099-12-31",
    }}}))
    counts = import_rows(source, f"sqlite:///{tmp_path / 'catalog.db'}", rights_attestation_file=str(rights))
    assert counts["inserted"] == 1
    with sessionmaker(bind=engine)() as db:
        stat = db.query(CommunityBookStats).filter(CommunityBookStats.tenant_id == 1).one()
        assert stat.average_rating == 4.4
        assert stat.ratings_count == 100
        assert stat.display_allowed is True
        work = db.query(Work).filter(Work.tenant_id == 1).one()
        assert work.description is None
        from app.models import SourceRecord
        source_record = db.query(SourceRecord).filter(SourceRecord.tenant_id == 1).one()
        assert source_record.training_allowed is False
    # Import permission plus an explicit training-use attestation and a normalized
    # training_allowed marker are both required before the source becomes exportable.
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["source", "source_key", "title", "authors", "subjects", "external_rating", "rating_count", "review_count", "rating_distribution", "source_url", "attribution", "data_license", "display_allowed", "training_allowed"])
        writer.writeheader()
        writer.writerow({"source": "brightdata_goodreads", "source_key": "goodreads-1", "title": "Imported Goodreads Work",
                         "authors": '["Author A"]', "subjects": '["Science"]', "external_rating": "4.4",
                         "rating_count": "100", "review_count": "20", "rating_distribution": '{}',
                         "source_url": "https://www.goodreads.com/book/show/goodreads-1", "attribution": "Goodreads via Bright Data",
                         "data_license": "bright-data-master-service-agreement", "display_allowed": "true", "training_allowed": "true"})
    rights.write_text(json.dumps({"sources": {"brightdata_goodreads": {
        "metadata_import": True, "training_use": True, "public_display": True, "approved_by": "Data counsel",
        "terms_url": "https://brightdata.com/legal", "expires_at": "2099-12-31",
    }}}))
    import_rows(source, f"sqlite:///{tmp_path / 'catalog.db'}", rights_attestation_file=str(rights))
    with sessionmaker(bind=engine)() as db:
        source_record = db.query(SourceRecord).filter(SourceRecord.tenant_id == 1).one()
        assert source_record.training_allowed is True
    engine.dispose()


def test_public_community_endpoint_only_returns_rights_cleared_reviews(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'community.db'}", connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor(); cursor.execute("PRAGMA foreign_keys=ON"); cursor.close()
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with TestingSession() as db:
        tenant = Tenant(slug="public", name="Public catalog", is_active=True, status="active")
        db.add(tenant); db.flush()
        work = Work(tenant_id=tenant.id, title="Public Review Work", normalized_title="public review work")
        db.add(work); db.flush()
        db.add(CommunityBookStats(tenant_id=tenant.id, work_id=work.id, source="brightdata_goodreads",
            source_key="1", average_rating=4.2, ratings_count=200, reviews_count=33,
            rating_distribution={"5": {"count": 100, "percentage": 50}},
            attribution="Goodreads via Bright Data", data_license="approved", display_allowed=True))
        db.add(ExternalBookReview(tenant_id=tenant.id, work_id=work.id, source="restricted_source",
            source_review_key="not-cleared", body="Must never show", display_allowed=False))
        db.add(ExternalBookReview(tenant_id=tenant.id, work_id=work.id, source="licensed_source",
            source_review_key="cleared", body="A permitted review excerpt", rating=5, display_allowed=True,
            attribution="Licensed review provider"))
        db.commit(); work_id = work.id

    def override_db():
        db = TestingSession()
        try: yield db
        finally: db.close()
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            response = client.get(f"/api/v1/catalog/works/{work_id}/community")
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload["community_sources"][0]["average_rating"] == 4.2
            assert payload["total"] == 1
            assert [r["body"] for r in payload["reviews"]] == ["A permitted review excerpt"]
    finally:
        app.dependency_overrides.clear(); Base.metadata.drop_all(engine); engine.dispose()


def test_books_library_cover_allowlist_and_amazon_review_privacy():
    allowed = normalize_amazon_book({
        "Title": "The Book", "authors": "Writer",
        "image": "https://m.media-amazon.com/images/I/example.jpg",
    })
    blocked = normalize_amazon_book({
        "Title": "Bad Cover", "image": "http://127.0.0.1:8000/latest/meta-data",
    })
    assert allowed["cover_url"].startswith("https://m.media-amazon.com/")
    assert blocked["cover_url"] is None
    assert clean_cover_url("http://127.0.0.1/internal") is None

    review = normalize_amazon_review({
        "asin": "B001", "reviewerID": "private-user", "profileName": "Private Reader",
        "review/text": "A useful review", "review/score": "5.0", "review/time": "2020-01-01",
    }, review_display_rights=True)
    assert review["review_text"] == "A useful review"
    assert "reviewerID" not in review and "profileName" not in review
