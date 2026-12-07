#!/usr/bin/env python3
"""Create a checksum manifest for an immutable training output directory."""
from __future__ import annotations
import argparse
import hashlib
import re
import json
from datetime import datetime, timezone
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-dir", required=True, type=Path)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--catalog", type=Path)
    parser.add_argument("--interactions", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", args.release_id):
        raise SystemExit("Invalid release ID")
    root = args.release_dir.resolve()
    if not root.is_dir():
        raise SystemExit(f"Release directory does not exist: {root}")
    if (root / "manifest.json").exists():
        raise SystemExit("manifest.json already exists; release directories are immutable")
    files = sorted(p for p in root.rglob("*") if p.is_file())
    if not files:
        raise SystemExit("No model artifacts found")
    artifact_list = [
        {"path": p.relative_to(root).as_posix(), "size_bytes": p.stat().st_size, "sha256": sha256(p)}
        for p in files
    ]
    manifest = {
        "schema_version": 1,
        "release_id": args.release_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "artifacts": artifact_list,
        "inputs": {
            "catalog_sha256": sha256(args.catalog) if args.catalog else None,
            "interactions_sha256": sha256(args.interactions) if args.interactions else None,
        },
    }
    target = root / "manifest.json"
    target.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {target} with {len(artifact_list)} artifact checksums")


if __name__ == "__main__":
    main()
