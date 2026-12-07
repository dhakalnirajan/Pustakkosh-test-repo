#!/usr/bin/env python3
"""Fetch licensed/approved external book datasets and normalize them to CSV.

Examples:
  python scripts/fetch_external_datasets.py --source books_library
  python scripts/fetch_external_datasets.py --source books_dataset
  python scripts/fetch_external_datasets.py --source goodreads_brightdata --rights-attestation-file config/source-rights.json --max-download-gb 12
  python scripts/fetch_external_datasets.py --source amazon_kaggle --rights-attestation-file config/source-rights.json

This downloads metadata/review datasets, never ebook/book files. Restricted sources
are blocked unless a source-specific attestation file has been reviewed and supplied.
"""
from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
ML_DIR = ROOT / "ml"
if str(ML_DIR) not in sys.path:
    sys.path.insert(0, str(ML_DIR))

from pustakosh_ml.source_adapters import (  # noqa: E402
    normalize_amazon_book,
    normalize_books_dataset,
    normalize_books_library,
    normalize_doab_metadata,
    normalize_goodreads,
    normalize_open_shelf,
    normalize_pfaha_goodreads,
)

SOURCES = {
    "goodreads_brightdata": {
        "repo": "BrightData/Goodreads-Books",
        "adapter": normalize_goodreads,
        "rights_source": "brightdata_goodreads",
        "license": "bright-data-master-service-agreement",
        "restricted": True,
        "purpose": "metadata_import",
    },
    "books_library": {
        "repo": "buithien/BooksLibrary",
        "adapter": normalize_books_library,
        "rights_source": "books_library",
        "license": "MIT claimed by dataset card; underlying provenance requires verification",
        "restricted": False,
        "purpose": "metadata_import",
    },
    "books_dataset": {
        "repo": "buithien/BooksDataset",
        "adapter": normalize_books_dataset,
        "rights_source": "books_dataset",
        "license": "MIT claimed by dataset card; underlying provenance requires verification",
        "restricted": False,
        "purpose": "metadata_import",
    },
    "pfaha_goodreads": {
        "repo": "pfaha/goodreads-books",
        "adapter": normalize_pfaha_goodreads,
        "rights_source": "pfaha_goodreads",
        "license": "other; Goodreads Terms of Service apply",
        "restricted": True,
        "purpose": "metadata_import",
        "default_file_glob": "raw/books-part*.parquet",
        "commercial_authorization_required": True,
    },
    "open_shelf": {
        "repo": "meganariley/open-shelf",
        "adapter": normalize_open_shelf,
        "rights_source": "open_shelf",
        "license": "ODC-By; seed Goodreads export provenance requires review",
        "restricted": True,
        "purpose": "metadata_import",
        "default_file_glob": "books.parquet",
    },
}

NORMALIZED_FIELDS = [
    "source",
    "source_key",
    "source_url",
    "title",
    "authors",
    "author_bio",
    "author_source_name",
    "author_book_count",
    "author_follower_count",
    "description",
    "language",
    "subjects",
    "isbn",
    "isbn10",
    "isbn13",
    "publisher",
    "publish_year",
    "cover_url",
    "external_rating",
    "rating_count",
    "review_count",
    "rating_distribution",
    "attribution",
    "data_license",
    "display_allowed",
    "training_allowed",
    "review_text",
    "format",
    "page_count",
]


def load_attestation(path: str | None, source_key: str, purpose: str | None = None) -> dict:
    if not path:
        raise SystemExit(f"{source_key} is rights-restricted. Supply --rights-attestation-file after legal review.")
    attestation_path = Path(path)
    if not attestation_path.is_file():
        raise SystemExit(f"Rights attestation file not found: {attestation_path}")
    try:
        data = json.loads(attestation_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in rights attestation file {attestation_path}: {exc}") from exc

    item = (data.get("sources") or {}).get(source_key)
    if not isinstance(item, dict):
        raise SystemExit(f"No attestation found for sources.{source_key}")

    expires = item.get("expires_at")
    if not item.get("approved_by") or str(item.get("approved_by")).startswith("REPLACE_"):
        raise SystemExit(f"Attestation for {source_key} must name a real approving reviewer in approved_by")
    if not str(item.get("terms_url", "")).startswith("https://") or not expires:
        raise SystemExit(f"Attestation for {source_key} must include an HTTPS terms_url and expires_at")

    try:
        expiration_date = date.fromisoformat(str(expires)[:10])
    except ValueError as exc:
        raise SystemExit(f"Attestation for {source_key} has an invalid expires_at date") from exc

    if expiration_date < date.today():
        raise SystemExit(f"The rights attestation for {source_key} expired on {expires}")
    if purpose and item.get(purpose) is not True:
        raise SystemExit(f"Attestation for {source_key} must set {purpose}=true")
    if source_key == "pfaha_goodreads" and item.get("commercial_use_authorized") is not True:
        raise SystemExit(
            "pfaha Goodreads data requires separate commercial_use_authorized=true approval before use in a commercial product"
        )
    return item


def list_dataset_files(repo_id: str, token: str | None, revision: str = "main") -> tuple[list[tuple[str, int]], str]:
    try:
        from huggingface_hub import HfApi
    except ImportError as exc:
        raise SystemExit("Install huggingface_hub: pip install -r ml/requirements.txt") from exc

    info = HfApi(token=token).repo_info(
        repo_id=repo_id,
        repo_type="dataset",
        revision=revision,
        files_metadata=True,
    )
    result: list[tuple[str, int]] = []
    for sibling in info.siblings or []:
        name = sibling.rfilename
        lower = name.lower()
        if lower.endswith((".csv", ".csv.gz", ".parquet", ".jsonl", ".json")):
            size = getattr(sibling, "size", None) or getattr(getattr(sibling, "lfs", None), "size", None)
            result.append((name, int(size) if size is not None else 0))
    if not result:
        raise SystemExit(f"No CSV/Parquet/JSON dataset files found in {repo_id}")
    resolved_revision = getattr(info, "sha", None) or revision
    return result, resolved_revision


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iter_rows(file_path: Path, batch_rows: int = 25_000) -> Iterable[dict]:
    import pandas as pd

    suffix = file_path.name.lower()
    if suffix.endswith(".parquet"):
        try:
            import pyarrow.parquet as pq

            parquet = pq.ParquetFile(file_path)
            for batch in parquet.iter_batches(batch_size=batch_rows):
                for row in batch.to_pylist():
                    yield row
        except ImportError:
            frame = pd.read_parquet(file_path)
            for row in frame.to_dict(orient="records"):
                yield row
    elif suffix.endswith(".jsonl"):
        with file_path.open(encoding="utf-8") as stream:
            for line in stream:
                if line.strip():
                    yield json.loads(line)
    elif suffix.endswith(".json"):
        data = json.loads(file_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            yield from data
        elif isinstance(data, dict):
            yield data
    else:
        for frame in pd.read_csv(file_path, chunksize=batch_rows, dtype_backend="numpy_nullable", low_memory=False):
            frame = frame.where(frame.notna(), None)
            yield from frame.to_dict(orient="records")


def fetch_huggingface(
    source_name: str,
    output: Path,
    cache_dir: Path,
    file_glob: str | None,
    max_download_gb: float,
    rights_attestation_file: str | None,
    revision: str = "main",
) -> dict:
    source = SOURCES[source_name]
    attestation = None
    if source["restricted"] or rights_attestation_file:
        if source["restricted"] or rights_attestation_file:
            attestation = load_attestation(rights_attestation_file, source["rights_source"], source["purpose"])

    token = os.getenv("HF_TOKEN") or os.getenv("HUGGING_FACE_HUB_TOKEN")
    files, resolved_revision = list_dataset_files(source["repo"], token, revision)

    effective_glob = file_glob or source.get("default_file_glob")
    if effective_glob:
        files = [item for item in files if fnmatch.fnmatch(item[0], effective_glob)]
    if not files:
        raise SystemExit(f"No dataset files match --file-glob={effective_glob!r}")

    total_bytes = sum(size for _, size in files)
    cap = int(max_download_gb * 1024**3)
    if total_bytes > cap:
        raise SystemExit(
            f"Selected files are {total_bytes / 1024**3:.2f} GiB; limit is {max_download_gb:.2f} GiB. "
            "Narrow --file-glob or raise --max-download-gb deliberately."
        )

    try:
        from huggingface_hub import hf_hub_download
    except ImportError as exc:
        raise SystemExit("Install huggingface_hub: pip install -r ml/requirements.txt") from exc

    cache_dir.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)

    counts = {"rows_seen": 0, "metadata_rows": 0, "skipped": 0, "files": []}
    adapter = source["adapter"]
    display_rights = bool(attestation and attestation.get("public_display") is True)
    training_rights = bool(attestation and attestation.get("training_use") is True)
    downloaded_actual_bytes = 0

    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=NORMALIZED_FIELDS, extrasaction="ignore")
        writer.writeheader()
        for filename, _size in files:
            local_path = Path(
                hf_hub_download(
                    repo_id=source["repo"],
                    filename=filename,
                    repo_type="dataset",
                    revision=resolved_revision,
                    cache_dir=str(cache_dir),
                    token=token,
                )
            )
            actual_size = local_path.stat().st_size
            downloaded_actual_bytes += actual_size
            if downloaded_actual_bytes > cap:
                raise SystemExit(
                    f"Downloaded input data exceeds the configured {max_download_gb:.2f} GiB cap; "
                    "increase --max-download-gb deliberately"
                )
            counts["files"].append({
                "name": filename,
                "size_bytes": actual_size,
                "sha256": sha256_file(local_path),
            })
            for row in iter_rows(local_path):
                counts["rows_seen"] += 1
                if source_name in {
                    "goodreads_brightdata",
                    "books_library",
                    "books_dataset",
                    "pfaha_goodreads",
                    "open_shelf",
                }:
                    normalized = adapter(row, display_rights=display_rights, training_rights=training_rights)
                else:
                    normalized = adapter(row)
                if not normalized:
                    counts["skipped"] += 1
                    continue
                normalized["authors"] = json.dumps(normalized.get("authors") or [], ensure_ascii=False)
                normalized["subjects"] = json.dumps(normalized.get("subjects") or [], ensure_ascii=False)
                normalized["rating_distribution"] = json.dumps(
                    normalized.get("rating_distribution") or {},
                    ensure_ascii=False,
                )
                writer.writerow({key: normalized.get(key) for key in NORMALIZED_FIELDS})
                counts["metadata_rows"] += 1

    return {
        "source": source_name,
        "repo": source["repo"],
        "requested_revision": revision,
        "resolved_revision": resolved_revision,
        "license": source["license"],
        "downloaded_bytes": downloaded_actual_bytes,
        "normalized_output": str(output),
        "normalized_output_bytes": output.stat().st_size,
        "normalized_output_sha256": sha256_file(output),
        "rights_attestation": {
            "approved_by": attestation.get("approved_by") if attestation else None,
            "terms_url": attestation.get("terms_url") if attestation else None,
            "expires_at": attestation.get("expires_at") if attestation else None,
            "metadata_import": bool(attestation and attestation.get("metadata_import")),
            "public_display": display_rights,
            "training_use": training_rights,
        },
        **counts,
    }


def fetch_kaggle(output_dir: Path, rights_file: str | None) -> dict:
    attestation = load_attestation(rights_file, "amazon_books_reviews", "metadata_import")
    # Kaggle credentials must be provisioned through the official CLI environment.
    command = [
        "kaggle",
        "datasets",
        "download",
        "-d",
        "mohamedbakhet/amazon-books-reviews",
        "-p",
        str(output_dir),
        "--unzip",
    ]
    output_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(command, check=True)
    files = []
    for path in sorted(output_dir.rglob("*")):
        if path.is_file():
            files.append({
                "name": str(path.relative_to(output_dir)),
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            })
    return {
        "source": "amazon_kaggle",
        "dataset": "mohamedbakhet/amazon-books-reviews",
        "output_dir": str(output_dir),
        "files": files,
        "rights_attestation": {
            "approved_by": attestation.get("approved_by"),
            "terms_url": attestation.get("terms_url"),
            "expires_at": attestation.get("expires_at"),
            "metadata_import": True,
            "training_use": attestation.get("training_use") is True,
            "review_training": attestation.get("review_training") is True,
            "review_display": attestation.get("review_display") is True,
        },
        "notice": (
            "Raw review text is emitted to a private training file only when review_training=true "
            "and to a display-import file only when review_display=true."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch additional Pustakosh book datasets")
    parser.add_argument("--source", choices=[*SOURCES, "amazon_kaggle"], required=True)
    parser.add_argument("--output", default=None)
    parser.add_argument("--cache-dir", default="data/cache/huggingface")
    parser.add_argument("--output-dir", default="data/raw/amazon_kaggle")
    parser.add_argument("--file-glob", default=None, help="Select files such as data/*.parquet")
    parser.add_argument("--revision", default="main")
    parser.add_argument("--max-download-gb", type=float, default=2.0)
    parser.add_argument("--rights-attestation-file", default=None)
    args = parser.parse_args()

    if args.source == "amazon_kaggle":
        result = fetch_kaggle(Path(args.output_dir), args.rights_attestation_file)
    else:
        default_name = f"{args.source}.normalized.csv"
        output = Path(args.output or (Path("data/import") / default_name))
        result = fetch_huggingface(
            args.source,
            output,
            Path(args.cache_dir),
            args.file_glob,
            args.max_download_gb,
            args.rights_attestation_file,
            args.revision,
        )
        result["output"] = str(output)

    result_path = Path("data/manifests") / f"{args.source}.fetch.json"
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()