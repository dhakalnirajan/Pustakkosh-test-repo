"""Fetch targeted book metadata from structured APIs, never book files."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone
import os
from .connectors import OpenLibrary, GoogleBooks, LibraryOfCongress

FIELDS = [
    "source", "source_key", "source_url", "title", "authors", "author", "language", "subjects",
    "description", "year", "isbn", "isbn10", "isbn13", "publisher", "cover_url",
    "external_rating", "rating_count", "review_count", "rating_distribution", "attribution", "data_license", "display_allowed", "training_allowed",
]


def run(queries, output, limit=100, google_key=None, include_google=False, include_loc=True,
        rights_attestation_file=None):
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    rows = []
    ol = OpenLibrary()
    loc = LibraryOfCongress() if include_loc else None
    google_rights = {}
    if include_google:
        from .import_catalog import load_rights_attestation
        google_rights = load_rights_attestation(rights_attestation_file, "google_books")
        if google_rights.get("metadata_import") is not True:
            raise RuntimeError("Google Books metadata import requires metadata_import=true in the reviewed source-rights attestation")
        commercial_mode = os.getenv("PUSTAKOSH_COMMERCIAL_MODE", "1") == "1"
        if commercial_mode and google_rights.get("commercial_use_authorized") is not True:
            raise RuntimeError("Paid/commercial Pustakosh use of Google Books requires separate written authorization recorded in the rights attestation")
    gb = GoogleBooks(
        google_key or os.getenv("GOOGLE_BOOKS_API_KEY"),
        terms_reviewed=os.getenv("GOOGLE_BOOKS_TERMS_REVIEWED") == "1",
        commercial_authorized=(os.getenv("GOOGLE_BOOKS_COMMERCIAL_AUTHORIZED") == "1"
                               and google_rights.get("commercial_use_authorized") is True),
        public_display_authorized=(os.getenv("GOOGLE_BOOKS_PUBLIC_DISPLAY_AUTHORIZED") == "1"
                                   and google_rights.get("public_display") is True),
    ) if include_google else None
    try:
        for query in queries:
            rows.extend(list(ol.search(query, limit))[:limit])
            if loc:
                rows.extend(list(loc.search(query, min(limit, 50)))[:limit])
            if gb:
                rows.extend(list(gb.search(query, min(limit, 40)))[:limit])
    finally:
        ol.client.close()
        if loc: loc.close()
        if gb: gb.client.close()
    dedup = {}
    for row in rows:
        key = (row.get("source"), row.get("source_key"))
        dedup[key] = row
    with open(output, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for row in dedup.values():
            for field in ("authors", "subjects", "rating_distribution"):
                if isinstance(row.get(field), (list, dict)):
                    import json
                    row[field] = json.dumps(row[field], ensure_ascii=False)
            writer.writerow({key: row.get(key) for key in FIELDS})
    digest = hashlib.sha256()
    with open(output, "rb") as check:
        for chunk in iter(lambda: check.read(1024 * 1024), b""):
            digest.update(chunk)
    manifest = {
        "manifest_version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "kind": "targeted_api_metadata_fetch",
        "queries": [str(query)[:200] for query in queries],
        "rows": len(dedup),
        "sources": sorted({row.get("source") for row in dedup.values()}),
        "output": str(output),
        "output_bytes": Path(output).stat().st_size,
        "output_sha256": digest.hexdigest(),
        "content_downloaded": False,
        "rights_attestation": ({
            "source": "google_books",
            "metadata_import": google_rights.get("metadata_import") is True,
            "commercial_use_authorized": google_rights.get("commercial_use_authorized") is True,
            "training_use": google_rights.get("training_use") is True,
            "public_display": google_rights.get("public_display") is True,
            "expires_at": google_rights.get("expires_at"),
        } if include_google else None),
    }
    manifest_path = Path("data/manifests") / f"{Path(output).stem}.api-fetch.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", action="append", required=True)
    parser.add_argument("--output", default="data/raw/api_metadata.csv")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--google-api-key", default=None)
    parser.add_argument("--include-google-books", action="store_true")
    parser.add_argument("--no-loc", action="store_true")
    parser.add_argument("--rights-attestation-file", default=None)
    args = parser.parse_args()
    run(args.query, args.output, args.limit, args.google_api_key,
        include_google=args.include_google_books, include_loc=not args.no_loc,
        rights_attestation_file=args.rights_attestation_file)
