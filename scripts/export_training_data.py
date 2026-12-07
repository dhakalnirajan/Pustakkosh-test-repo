#!/usr/bin/env python3
"""CLI wrapper for the single tenant-scoped, pseudonymized export adapter."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from pustakosh_ml.export_training_data import export_tenant  # noqa: E402
import argparse, json, os

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"))
    parser.add_argument("--tenant-id", type=int, required=True)
    parser.add_argument("--output-root", default=str(ROOT / "ml/notebooks/datasets"))
    parser.add_argument("--version", default=None)
    args = parser.parse_args()
    if not args.database_url:
        parser.error("Set DATABASE_URL or pass --database-url")
    path = export_tenant(args.database_url, args.tenant_id, args.output_root, args.version)
    print(json.dumps({"export_path": str(path), "manifest": str(path / "manifest.json"),
                      "latest": str(path.parent / "latest"), "raw_ids_exported": False}, indent=2))

if __name__ == "__main__": main()
