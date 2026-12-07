#!/usr/bin/env python3
"""Convert Open Library work/edition/author dumps to metadata rows and import them.

This orchestration script writes only bibliographic metadata. It does not fetch,
store, or parse full book contents. Run after fetch_metadata_dumps.py.
"""
from __future__ import annotations
import argparse, os, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from pustakosh_ml.export_openlibrary import export as export_openlibrary
from pustakosh_ml.import_catalog import import_rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--database-url", default=os.environ.get("DATABASE_URL"), required=not bool(os.environ.get("DATABASE_URL")))
    p.add_argument("--tenant", required=True, help="Tenant slug provisioned by an operator")
    p.add_argument("--raw-dir", default="data/raw/openlibrary")
    p.add_argument("--source", default="openlibrary-monthly")
    p.add_argument("--limit", type=int, default=0, help="Optional limit for a small validation import")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--training-authorized", action="store_true", help="Explicitly mark Open Library source rows as trainable after reviewing source terms")
    args = p.parse_args()
    raw = Path(args.raw_dir)
    works = raw / "ol_dump_works_latest.txt.gz"
    editions = raw / "ol_dump_editions_latest.txt.gz"
    authors = raw / "ol_dump_authors_latest.txt.gz"
    missing = [str(x) for x in (works, editions, authors) if not x.exists()]
    if missing:
        p.error("Missing dump files: " + ", ".join(missing) + ". Run scripts/fetch_metadata_dumps.py first.")
    with tempfile.TemporaryDirectory(prefix="pustakosh-openlibrary-csv-") as tmp:
        csv_path = Path(tmp) / "openlibrary-metadata.csv"
        rows = export_openlibrary(works, csv_path, authors, editions, args.limit, args.training_authorized)
        stats = import_rows(csv_path, args.database_url, args.tenant, args.source, args.dry_run)
    print({"dump_works_converted": rows, "database_import": stats, "dry_run": args.dry_run, "book_contents_imported": False})

if __name__ == "__main__":
    main()
