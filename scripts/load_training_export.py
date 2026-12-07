#!/usr/bin/env python3
"""Validate and load a versioned tenant pseudonymized export for model experiments."""
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ml"))
from pustakosh_ml.load_export import load_export  # noqa: E402
import argparse, json

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", required=True, help="Immutable version folder or tenant latest symlink")
    args = parser.parse_args()
    catalog, interactions, manifest = load_export(args.path)
    print(json.dumps({"version": manifest["version"], "tenant_pseudonym": manifest["tenant_pseudonym"],
                      "catalog_rows": len(catalog), "interaction_rows": len(interactions),
                      "feedback_rows": int(interactions.event_type.astype(str).str.startswith("recommendation_").sum()),
                      "raw_ids_exported": False}, indent=2))

if __name__ == "__main__": main()
