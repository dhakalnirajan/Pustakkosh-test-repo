import csv
import json
import subprocess
import sys
from pathlib import Path

from ml.pustakosh_ml.import_catalog import load_rights_attestation
from ml.pustakosh_ml.source_adapters import normalize_amazon_review

ROOT = Path(__file__).resolve().parents[2]


def test_rights_attestation_requires_named_current_approval(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"sources": {"brightdata_goodreads": {
        "metadata_import": True, "approved_by": "Analyst", "terms_url": "https://provider.example/terms"
    }}}))
    try:
        load_rights_attestation(str(bad), "brightdata_goodreads")
    except ValueError as exc:
        assert "expires_at" in str(exc)
    else:
        raise AssertionError("Missing expiry must be rejected")


def test_amazon_review_normalizer_exposes_book_key_without_reviewer_identity():
    row = normalize_amazon_review({
        "Id": "9781234567890", "Title": "Sample Book", "User_id": "private-user",
        "profileName": "private profile", "review/text": "Useful review", "review/score": "4.0",
        "review/time": "2020-01-01",
    })
    assert row["book_source_key"] == "9781234567890"
    assert row["source"] == "amazon_books_reviews"
    assert "User_id" not in row and "profileName" not in row


def test_kaggle_normalizer_produces_metadata_rating_aggregates_and_private_reviews(tmp_path):
    source = tmp_path / "data/raw/amazon_kaggle"
    output = tmp_path / "data/import/amazon_kaggle"
    source.mkdir(parents=True)
    with (source / "Books_data.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["ISBN", "Title", "authors", "publisher", "publishedDate"])
        writer.writeheader()
        writer.writerow({"ISBN": "9781234567890", "Title": "Sample Book", "authors": "Writer A", "publisher": "Press", "publishedDate": "2020"})
    with (source / "Books_rating.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["Id", "Title", "User_id", "profileName", "review/text", "review/score", "review/time", "review/summary"])
        writer.writeheader()
        writer.writerow({"Id": "9781234567890", "Title": "Sample Book", "User_id": "user-secret", "profileName": "reader-secret", "review/text": "An excellent book", "review/score": "5", "review/time": "2020-01-01", "review/summary": "Wonderful"})
        writer.writerow({"Id": "9781234567890", "Title": "Sample Book", "User_id": "user-secret-2", "profileName": "reader-secret-2", "review/text": "A good book", "review/score": "4", "review/time": "2020-01-02", "review/summary": "Good"})
        writer.writerow({"Id": "9781234567890", "Title": "Sample Book", "User_id": "user-secret-3", "profileName": "reader-secret-3", "review/text": "", "review/score": "3", "review/time": "2020-01-03", "review/summary": ""})
    rights = tmp_path / "rights.json"
    rights.write_text(json.dumps({"sources": {"amazon_books_reviews": {
        "approved_by": "Data counsel", "terms_url": "https://www.kaggle.com/datasets/mohamedbakhet/amazon-books-reviews",
        "expires_at": "2099-12-31", "review_training": True, "metadata_import": True,
        "review_display": False, "public_display": True, "training_use": True,
    }}}))
    manifest_dir = tmp_path / "data/manifests"
    command = [sys.executable, str(ROOT / "scripts/normalize_kaggle_books_reviews.py"),
               "--input-dir", str(source), "--output-dir", str(output),
               "--rights-attestation-file", str(rights)]
    result = subprocess.run(command, cwd=tmp_path, text=True, capture_output=True, check=True)
    manifest = json.loads((manifest_dir / "amazon_kaggle.normalize.json").read_text())
    assert manifest["metadata_rows"] == 1
    assert manifest["review_aggregate_books"] == 1
    assert manifest["review_training_rows"] == 2
    assert manifest["display_review_rows"] == 0
    assert len(manifest["metadata_output_sha256"]) == 64
    with (output / "amazon_review_aggregates.normalized.csv").open(encoding="utf-8") as stream:
        aggregate = next(csv.DictReader(stream))
    assert aggregate["external_rating"] == "4.0"
    assert aggregate["rating_count"] == "3"
    assert aggregate["review_count"] == "2"
    private_text = (output / "amazon_reviews_training.local.csv").read_text(encoding="utf-8")
    assert "reader-secret" not in private_text and "user-secret" not in private_text
    assert "An excellent book" in private_text
    assert "amazon_reviews_display_approved.normalized.csv" not in result.stdout


def test_review_display_permission_does_not_require_review_training(tmp_path):
    source = tmp_path / "data/raw/amazon_kaggle"
    output = tmp_path / "data/import/amazon_kaggle"
    source.mkdir(parents=True)
    with (source / "Books_data.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["ISBN", "Title"])
        writer.writeheader(); writer.writerow({"ISBN": "9780000000001", "Title": "Display-only Book"})
    with (source / "Books_rating.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["Id", "Title", "review/text", "review/score"])
        writer.writeheader(); writer.writerow({"Id": "9780000000001", "Title": "Display-only Book", "review/text": "Public excerpt", "review/score": "4"})
    rights = tmp_path / "rights-display-only.json"
    rights.write_text(json.dumps({"sources": {"amazon_books_reviews": {
        "approved_by": "Data counsel", "terms_url": "https://www.kaggle.com/datasets/mohamedbakhet/amazon-books-reviews",
        "expires_at": "2099-12-31", "metadata_import": True, "training_use": False,
        "review_training": False, "review_display": True, "public_display": True,
    }}}))
    command = [sys.executable, str(ROOT / "scripts/normalize_kaggle_books_reviews.py"),
               "--input-dir", str(source), "--output-dir", str(output),
               "--rights-attestation-file", str(rights)]
    subprocess.run(command, cwd=tmp_path, text=True, capture_output=True, check=True)
    manifest = json.loads((tmp_path / "data/manifests/amazon_kaggle.normalize.json").read_text())
    assert manifest["review_training_allowed"] is False
    assert manifest["review_training_output"] is None
    assert manifest["display_review_rows"] == 1
    assert not (output / "amazon_reviews_training.local.csv").exists()
    display_csv = output / "amazon_reviews_display_approved.normalized.csv"
    assert display_csv.exists()
    assert "Public excerpt" in display_csv.read_text(encoding="utf-8")


def test_pfaha_goodreads_metadata_normalizer_drops_delisted_rows_and_keeps_aggregates():
    from ml.pustakosh_ml.source_adapters import normalize_pfaha_goodreads
    row = normalize_pfaha_goodreads({
        "book_id": "bk-100", "title": "A Book", "first_author": "Author One",
        "contributors": [{"name": "Author One", "role": "author"}],
        "isbn13": "9780306406157", "average_rating": 4.25,
        "ratings_count": 123, "reviews_count": 12, "genres": ["science", "history"],
        "publication_date": "2020-04-01", "pages": 240,
        "url": "https://www.goodreads.com/book/show/100",
    }, display_rights=True, training_rights=False)
    assert row["source"] == "hf_pfaha_goodreads_books"
    assert row["authors"] == ["Author One"]
    assert row["external_rating"] == 4.25 and row["rating_count"] == 123
    assert row["display_allowed"] is True and row["training_allowed"] is False
    assert row["page_count"] == 240 and row["publish_year"] == 2020
    assert normalize_pfaha_goodreads({"catalog_guideline_violation": True, "title": "Delisted"}) is None


def test_open_shelf_normalizer_uses_aggregate_ratings_and_excludes_personal_reader_data():
    from ml.pustakosh_ml.source_adapters import normalize_open_shelf
    row = normalize_open_shelf({
        "isbn13": "9780306406157", "goodreads_id": "gr-1", "title": "Shelf Book",
        "author": "Writer", "additional_authors": "Translator One, Editor Two",
        "community_rating_count": 10, "community_rating_sum": 42,
        "genre_tags": "Fiction, Science", "mood_tags": "Cerebral, Uplifting",
        "goodreads_shelf": "read", "goodreads_rating": 5,
        "date_read": "2020/01/01", "hf_username": "private-contributor",
        "publisher": "Press", "binding": "Paperback", "num_pages": 200,
        "year_published": 2019,
    }, display_rights=True, training_rights=True)
    assert row["external_rating"] == 4.2 and row["rating_count"] == 10
    assert row["authors"] == ["Writer", "Translator One", "Editor Two"]
    assert "mood:Cerebral" in row["subjects"]
    assert "goodreads_shelf" not in row and "hf_username" not in row
    assert row["training_allowed"] is True


def test_doab_normalizer_drops_page_content_and_preserves_record_license():
    from ml.pustakosh_ml.source_adapters import normalize_doab_metadata
    row = normalize_doab_metadata({
        "record_id": "doab-1", "title": "Open Research Book", "authors": ["Writer"],
        "isbn": ["978-3-319-13719-3"], "publisher": "Academic Press",
        "publication_year": "2015", "subjects": ["History"], "language": "eng",
        "url_doab_handle": "https://directory.doabooks.org/handle/20.500.12854/1",
        "license_type": "CC BY-NC", "license_url": "https://creativecommons.org/licenses/by-nc/4.0/",
        "abstract": "An abstract", "url_pdf": "https://example.invalid/book.pdf",
        "page_texts": ["full page text"], "page_images": ["private-image-data"],
    }, display_rights=False, training_rights=False)
    assert row["isbn13"] == "9783319137193"
    assert row["data_license"].startswith("CC BY-NC")
    assert row["display_allowed"] is False and row["training_allowed"] is False
    assert "page_texts" not in row and "url_pdf" not in row


def test_new_huggingface_sources_have_safe_default_file_selection():
    from scripts.fetch_external_datasets import SOURCES
    assert SOURCES["pfaha_goodreads"]["default_file_glob"] == "raw/books-part*.parquet"
    assert SOURCES["open_shelf"]["default_file_glob"] == "books.parquet"
    assert "commercial_authorization_required" in SOURCES["pfaha_goodreads"]


def test_pfaha_goodreads_fetch_requires_separate_commercial_authorization(tmp_path):
    from scripts.fetch_external_datasets import load_attestation as load_fetch_attestation
    rights = tmp_path / "rights-pfaha.json"
    rights.write_text(json.dumps({"sources": {"pfaha_goodreads": {
        "approved_by": "Reviewer", "terms_url": "https://huggingface.co/datasets/pfaha/goodreads-books",
        "metadata_import": True, "expires_at": "2099-12-31",
        "commercial_use_authorized": False,
    }}}))
    try:
        load_fetch_attestation(str(rights), "pfaha_goodreads", "metadata_import")
    except SystemExit as exc:
        assert "commercial_use_authorized" in str(exc)
    else:
        raise AssertionError("Goodreads source must not be enabled for commercial use without explicit authorization")


def test_open_shelf_normalized_import_persists_edition_and_aggregate_without_reader_data(tmp_path):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session
    from backend.app.db import Base
    from backend.app.models import Tenant, Work, Edition, CommunityBookStats, SourceRecord
    from ml.pustakosh_ml.import_catalog import import_rows

    engine = create_engine(f"sqlite:///{tmp_path / 'open-shelf-import.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(slug="public", name="Public catalog")); db.commit()
    csv_path = tmp_path / "open-shelf.normalized.csv"
    fields = ["source", "source_key", "title", "authors", "subjects", "isbn13", "publisher",
              "publish_year", "format", "page_count", "external_rating", "rating_count",
              "review_count", "rating_distribution", "attribution", "data_license",
              "display_allowed", "training_allowed"]
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader()
        writer.writerow({"source": "hf_meganariley_open_shelf", "source_key": "9780306406157",
                         "title": "Open Shelf Book", "authors": json.dumps(["Writer"]),
                         "subjects": json.dumps(["Fiction", "mood:Cerebral"]), "isbn13": "9780306406157",
                         "publisher": "Press", "publish_year": "2019", "format": "Paperback",
                         "page_count": "200", "external_rating": "4.2", "rating_count": "10",
                         "review_count": "0", "rating_distribution": "{}", "attribution": "OpenShelf",
                         "data_license": "ODC-By", "display_allowed": "true", "training_allowed": "true"})
    rights_path = tmp_path / "rights-open-shelf.json"
    rights_path.write_text(json.dumps({"sources": {"open_shelf": {
        "approved_by": "Reviewer", "terms_url": "https://huggingface.co/datasets/meganariley/open-shelf",
        "metadata_import": True, "training_use": True, "public_display": True,
        "expires_at": "2099-12-31",
    }}}))
    result = import_rows(str(csv_path), f"sqlite:///{tmp_path / 'open-shelf-import.db'}",
                         tenant_slug="public", rights_attestation_file=str(rights_path))
    assert result["inserted"] == 1 and result["editions_added"] == 1
    with Session(engine) as db:
        work = db.scalar(select(Work).where(Work.title == "Open Shelf Book"))
        edition = db.scalar(select(Edition).where(Edition.work_id == work.id))
        stats = db.scalar(select(CommunityBookStats).where(CommunityBookStats.work_id == work.id))
        source_record = db.scalar(select(SourceRecord).where(SourceRecord.work_id == work.id))
        assert edition.format == "Paperback" and edition.page_count == 200
        assert stats.average_rating == 4.2 and stats.ratings_count == 10 and stats.display_allowed is True
        assert source_record.training_allowed is True
    engine.dispose()
