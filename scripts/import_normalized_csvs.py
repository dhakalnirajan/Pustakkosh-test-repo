#!/usr/bin/env python3
"""Import normalized external book CSV files into the catalog database."""
from __future__ import annotations

import argparse
import csv
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ML_DIR = ROOT / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from pustakosh_ml.import_catalog import import_rows  # noqa: E402


def has_data_rows(csv_path: Path) -> bool:
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if not header:
            return False
        for row in reader:
            if any(cell.strip() for cell in row):
                return True
    return False


def main() -> None:
    default_db_url = os.environ.get("DATABASE_URL") or f"sqlite:///{ROOT / 'backend' / 'pustakosh.db'}"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=default_db_url)
    parser.add_argument("--tenant", required=True, help="Existing tenant slug in the database")
    parser.add_argument(
        "--files",
        nargs="+",
        default=[
            "data/import/books_dataset.normalized.csv",
            "data/import/books_library.normalized.csv",
            "data/import/goodreads_brightdata.normalized.csv",
        ],
    )
    parser.add_argument("--rights-attestation-file", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    results = []
    for raw_path in args.files:
        csv_path = Path(raw_path)
        if not csv_path.exists():
            print({"file": str(csv_path), "status": "missing"})
            continue
        if not has_data_rows(csv_path):
            print({"file": str(csv_path), "status": "skipped_empty"})
            continue

        source_name = csv_path.name.removesuffix(".normalized.csv")
        stats = import_rows(
            csv_path,
            args.database_url,
            args.tenant,
            source_name,
            args.dry_run,
            rights_attestation_file=args.rights_attestation_file,
        )
        entry = {
            "file": str(csv_path),
            "source": source_name,
            "dry_run": args.dry_run,
            "stats": stats,
        }
        results.append(entry)
        print(entry)

    if not results:
        raise SystemExit("No non-empty CSV files were imported.")


if __name__ == "__main__":
    main()