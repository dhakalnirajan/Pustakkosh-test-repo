#!/usr/bin/env python3
"""Normalize Kaggle Amazon Books data/reviews without retaining reviewer identities.

The Kaggle archive typically contains Books_data.csv and Books_rating.csv. This
script writes a metadata import CSV and a local-only review-training CSV. A second
review import CSV is written only when review_display=true is attested.
Raw datasets and generated review text belong under ignored data/ directories.
"""
from __future__ import annotations
import argparse, csv, hashlib, json, sqlite3, sys
from pathlib import Path
from datetime import date

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from pustakosh_ml.source_adapters import normalize_amazon_book, normalize_amazon_review


def read_attestation(path: Path | None) -> dict:
    if path is None:
        raise SystemExit("Supply --rights-attestation-file after reviewing the Kaggle dataset terms and underlying review rights.")
    payload = json.loads(path.read_text(encoding="utf-8"))
    item = (payload.get("sources") or {}).get("amazon_books_reviews")
    if not isinstance(item, dict) or item.get("metadata_import") is not True:
        raise SystemExit("sources.amazon_books_reviews.metadata_import=true is required")
    if not item.get("approved_by") or str(item.get("approved_by")).startswith("REPLACE_"):
        raise SystemExit("Attestation must name a real approving reviewer in approved_by")
    if not str(item.get("terms_url", "")).startswith("https://") or not item.get("expires_at"):
        raise SystemExit("Attestation must contain an HTTPS terms_url and expires_at")
    try:
        expires = date.fromisoformat(str(item["expires_at"])[:10])
    except ValueError as exc:
        raise SystemExit("Attestation expires_at must be an ISO date") from exc
    if expires < date.today():
        raise SystemExit(f"Attestation expired: {expires.isoformat()}")
    return item


def iter_csv(path: Path, chunksize: int = 50000):
    import pandas as pd
    for chunk in pd.read_csv(path, chunksize=chunksize, dtype=str, keep_default_na=False, low_memory=False):
        for row in chunk.to_dict(orient="records"):
            yield row


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_rows(path: Path, rows, fields: list[str]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
    return count


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", default="data/raw/amazon_kaggle")
    ap.add_argument("--metadata-file", default=None, help="Defaults to the first *data*.csv")
    ap.add_argument("--reviews-file", default=None, help="Defaults to the first *rating*.csv")
    ap.add_argument("--output-dir", default="data/import/amazon_kaggle")
    ap.add_argument("--rights-attestation-file", required=True)
    ap.add_argument("--chunksize", type=int, default=50000)
    args = ap.parse_args()
    attestation = read_attestation(Path(args.rights_attestation_file))
    source = Path(args.input_dir)
    metadata_file = Path(args.metadata_file) if args.metadata_file else next(iter(sorted(source.glob("*data*.csv"))), None)
    reviews_file = Path(args.reviews_file) if args.reviews_file else next(iter(sorted(source.glob("*rating*.csv"))), None)
    if metadata_file is None or not metadata_file.is_file():
        raise SystemExit("Could not find the book-details CSV. Pass --metadata-file.")
    if reviews_file is None or not reviews_file.is_file():
        raise SystemExit("Could not find the reviews CSV. Pass --reviews-file.")
    output = Path(args.output_dir)
    metadata_fields = ["source", "source_key", "source_url", "title", "authors", "description", "language", "subjects", "isbn", "publisher", "publish_year", "cover_url", "external_rating", "rating_count", "review_count", "rating_distribution", "attribution", "data_license", "display_allowed", "training_allowed"]
    review_fields = ["source", "source_key", "book_source_key", "title", "isbn", "review_text", "review_rating", "review_title", "review_date", "review_url", "attribution", "data_license", "display_allowed"]

    def metadata_rows():
        for raw in iter_csv(metadata_file, args.chunksize):
            item = normalize_amazon_book(raw)
            if not item:
                continue
            item["authors"] = json.dumps(item.get("authors", []), ensure_ascii=False)
            item["subjects"] = json.dumps(item.get("subjects", []), ensure_ascii=False)
            item["display_allowed"] = str(attestation.get("public_display") is True).lower()
            item["training_allowed"] = str(attestation.get("training_use") is True).lower()
            yield item

    # Preserve review text only in the explicitly consented local training dataset.
    def review_rows(display: bool):
        for raw in iter_csv(reviews_file, args.chunksize):
            item = normalize_amazon_review(raw, review_display_rights=display)
            if not item:
                continue
            # The local training file is private and .gitignored. The display-import
            # file is emitted only after a separate public-display attestation.
            yield {
                "source": item["source"], "source_key": item["source_key"],
                "book_source_key": item.get("book_source_key") or "",
                "title": item.get("title") or "", "isbn": item.get("isbn") or "",
                "review_text": item["review_text"], "review_rating": item.get("review_rating"),
                "review_title": item.get("review_title") or "", "review_date": item.get("review_date") or "",
                "review_url": "", "attribution": item["attribution"],
                "data_license": item["data_license"], "display_allowed": str(display).lower(),
            }


    def build_aggregate_csv(path: Path) -> tuple[int, str]:
        """Aggregate Amazon review ratings by book without holding all reviews in RAM."""
        db_path = output / ".review_aggregate_work.sqlite3"
        if db_path.exists():
            db_path.unlink()
        conn = sqlite3.connect(db_path)
        conn.execute("""CREATE TABLE agg (
            book_key TEXT PRIMARY KEY, title TEXT, isbn TEXT, rating_sum REAL NOT NULL DEFAULT 0,
            rating_count INTEGER NOT NULL DEFAULT 0, review_count INTEGER NOT NULL DEFAULT 0,
            s1 INTEGER NOT NULL DEFAULT 0, s2 INTEGER NOT NULL DEFAULT 0,
            s3 INTEGER NOT NULL DEFAULT 0, s4 INTEGER NOT NULL DEFAULT 0, s5 INTEGER NOT NULL DEFAULT 0
        )""")
        for raw in iter_csv(reviews_file, args.chunksize):
            # Rating rows can contain a score even when review text is absent. Include
            # those scores in aggregates, but only non-empty bodies in review exports.
            item = normalize_amazon_review(raw, review_display_rights=False)
            title = str(raw.get("Title") or raw.get("title") or raw.get("Book-Title") or raw.get("book_title") or "").strip()
            isbn = raw.get("ISBN") or raw.get("isbn") or raw.get("isbn13") or raw.get("isbn10") or raw.get("Id") or raw.get("id")
            asin = raw.get("asin") or raw.get("ASIN")
            key = str(asin or isbn or (item.get("book_source_key") if item else None) or title).strip()
            if not key:
                continue
            raw_rating = raw.get("review/score") or raw.get("overall") or raw.get("rating") or raw.get("stars")
            try:
                rating = float(raw_rating)
                valid_rating = 1 <= rating <= 5
            except (TypeError, ValueError):
                rating, valid_rating = 0.0, False
            rounded = int(round(rating)) if valid_rating else None
            review_count_increment = int(bool(item and item.get("review_text")))
            conn.execute("""INSERT INTO agg(book_key,title,isbn,review_count,rating_sum,rating_count,
                s1,s2,s3,s4,s5) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(book_key) DO UPDATE SET
                title=COALESCE(NULLIF(excluded.title,''),agg.title),
                isbn=COALESCE(NULLIF(excluded.isbn,''),agg.isbn),
                review_count=agg.review_count+excluded.review_count,
                rating_sum=agg.rating_sum+excluded.rating_sum,
                rating_count=agg.rating_count+excluded.rating_count,
                s1=agg.s1+excluded.s1,s2=agg.s2+excluded.s2,s3=agg.s3+excluded.s3,
                s4=agg.s4+excluded.s4,s5=agg.s5+excluded.s5""",
                (key[:300], title, str(isbn or ""), review_count_increment,
                 rating if valid_rating else 0.0, int(valid_rating),
                 int(rounded == 1), int(rounded == 2), int(rounded == 3), int(rounded == 4), int(rounded == 5)))
        conn.commit()
        fields = ["source", "source_key", "source_url", "title", "isbn", "external_rating",
                  "rating_count", "review_count", "rating_distribution", "attribution", "data_license", "display_allowed", "training_allowed"]
        count = 0
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            cursor = conn.execute("SELECT book_key,title,isbn,rating_sum,rating_count,review_count,s1,s2,s3,s4,s5 FROM agg ORDER BY book_key")
            for row in cursor:
                book_key,title,isbn,rating_sum,rating_count,review_count,*stars = row
                total = max(int(rating_count), 1)
                distribution = {str(i + 1): {"count": int(n), "percentage": round(100 * int(n) / total, 2)} for i,n in enumerate(stars)}
                writer.writerow({"source": "amazon_books_reviews", "source_key": book_key,
                    "source_url": "https://www.kaggle.com/datasets/mohamedbakhet/amazon-books-reviews",
                    "title": title, "isbn": isbn,
                    "external_rating": round(float(rating_sum) / rating_count, 4) if rating_count else "",
                    "rating_count": int(rating_count), "review_count": int(review_count),
                    "rating_distribution": json.dumps(distribution),
                    "attribution": "Amazon Books Reviews via Kaggle",
                    "data_license": "Kaggle dataset license/provenance must be independently verified",
                    "display_allowed": str(attestation.get("public_display") is True).lower(),
                    "training_allowed": str(attestation.get("training_use") is True).lower()})
                count += 1
        conn.close()
        db_path.unlink(missing_ok=True)
        return count, sha256_file(path)

    metadata_path = output / "amazon_books_metadata.normalized.csv"
    training_path = output / "amazon_reviews_training.local.csv"
    metadata_count = write_rows(metadata_path, metadata_rows(), metadata_fields)
    training_count = 0
    if attestation.get("review_training") is True:
        training_count = write_rows(training_path, review_rows(False), review_fields)
    aggregate_path = output / "amazon_review_aggregates.normalized.csv"
    aggregate_count, aggregate_hash = build_aggregate_csv(aggregate_path)
    display_path = None
    display_count = 0
    if attestation.get("review_display") is True and attestation.get("metadata_import") is True:
        display_path = output / "amazon_reviews_display_approved.normalized.csv"
        display_count = write_rows(display_path, review_rows(True), review_fields)
    manifest = {
        "source": "mohamedbakhet/amazon-books-reviews", "metadata_file": str(metadata_file),
        "metadata_input_sha256": sha256_file(metadata_file),
        "reviews_file": str(reviews_file), "reviews_input_sha256": sha256_file(reviews_file),
        "metadata_output": str(metadata_path), "metadata_output_sha256": sha256_file(metadata_path),
        "metadata_rows": metadata_count, "review_aggregate_output": str(aggregate_path),
        "review_aggregate_sha256": aggregate_hash, "review_aggregate_books": aggregate_count,
        "review_training_output": str(training_path) if attestation.get("review_training") is True else None,
        "review_training_output_sha256": sha256_file(training_path) if training_path.exists() else None,
        "review_training_rows": training_count,
        "review_training_allowed": attestation.get("review_training") is True,
        "metadata_training_allowed": attestation.get("training_use") is True, "display_review_output": str(display_path) if display_path else None,
        "display_review_output_sha256": sha256_file(display_path) if display_path else None,
        "display_review_rows": display_count,
        "reviewer_identifiers": "discarded", "raw_review_text_storage": "local data/ directory only; do not commit",
        "approved_by": attestation.get("approved_by"), "terms_url": attestation.get("terms_url"),
        "attestation_expires_at": attestation.get("expires_at"),
    }
    manifest_path = output / "normalization.manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest_root = Path("data/manifests")
    manifest_root.mkdir(parents=True, exist_ok=True)
    committed_manifest_path = manifest_root / "amazon_kaggle.normalize.json"
    # The committed manifest records relative file roles and hashes, never private raw paths.
    committed_manifest = {**manifest, "metadata_file": metadata_file.name, "reviews_file": reviews_file.name,
                          "metadata_output": metadata_path.name, "review_aggregate_output": aggregate_path.name,
                          "review_training_output": training_path.name if training_path.exists() else None,
                          "display_review_output": display_path.name if display_path else None}
    committed_manifest_path.write_text(json.dumps(committed_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(committed_manifest, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()
