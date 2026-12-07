#!/usr/bin/env python3
"""Fetch Open Library's official monthly metadata dumps (works/editions/authors).

Dumps are large (multi-GB compressed). This script resumes partial downloads,
never downloads book contents, and stores source files under data/raw/openlibrary.
See https://openlibrary.org/developers/dumps before running it.
"""
from __future__ import annotations
import argparse, os, re, time
from pathlib import Path
import httpx

BASE = "https://openlibrary.org/data"
KINDS = ("works", "editions", "authors")

def download(kind: str, destination: Path, user_agent: str, retries: int = 4) -> Path:
    if kind not in KINDS:
        raise ValueError(f"Unsupported dump type: {kind}")
    url = f"{BASE}/ol_dump_{kind}_latest.txt.gz"
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    validator_path = destination.with_suffix(destination.suffix + ".part.json")
    headers = {"User-Agent": user_agent, "Accept-Encoding": "identity"}
    timeout = httpx.Timeout(connect=30, read=180, write=30, pool=30)
    with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
        for attempt in range(retries):
            offset = partial.stat().st_size if partial.exists() else 0
            saved_validator = {}
            if offset and validator_path.exists():
                try: saved_validator = __import__("json").loads(validator_path.read_text())
                except Exception: saved_validator = {}
            request_headers = {"Range": f"bytes={offset}-"} if offset else {}
            validator = saved_validator.get("etag") or saved_validator.get("last_modified")
            if offset and validator: request_headers["If-Range"] = validator
            try:
                with client.stream("GET", url, headers=request_headers) as response:
                    if offset and response.status_code != 206:
                        # The host ignored the Range header. Restart, never append a full file.
                        partial.unlink(missing_ok=True)
                        offset = 0
                        response.raise_for_status()
                        mode = "wb"
                    else:
                        response.raise_for_status()
                        mode = "ab" if offset and response.status_code == 206 else "wb"
                    if response.status_code == 206:
                        content_range = response.headers.get("Content-Range", "")
                        if not content_range.startswith(f"bytes {offset}-"):
                            raise IOError(f"Unexpected Content-Range while resuming: {content_range!r}")
                    total = response.headers.get("Content-Length")
                    expected = int(total) + offset if total and total.isdigit() else None
                    validator_path.write_text(__import__("json").dumps({
                        "etag": response.headers.get("ETag"), "last_modified": response.headers.get("Last-Modified"),
                        "url": url
                    }), encoding="utf-8")
                    bytes_written = offset
                    with partial.open(mode) as stream:
                        for chunk in response.iter_bytes(1024 * 1024):
                            if chunk:
                                stream.write(chunk); bytes_written += len(chunk)
                    if expected is not None and bytes_written != expected:
                        raise IOError(f"Truncated download: expected {expected} bytes, got {bytes_written}")
                with partial.open("rb") as f:
                    if f.read(2) != b"\x1f\x8b":
                        raise IOError("Downloaded file does not have a gzip header")
                partial.replace(destination)
                validator_path.unlink(missing_ok=True)
                return destination
            except Exception:
                if attempt + 1 >= retries:
                    raise
                time.sleep(min(60, 2 ** attempt * 3))
    raise RuntimeError("Download loop exited unexpectedly")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kinds", nargs="+", choices=KINDS, default=list(KINDS))
    parser.add_argument("--output", default="data/raw/openlibrary")
    parser.add_argument("--contact", default=os.environ.get("OPENLIBRARY_CONTACT"), help="Contact email for User-Agent identification")
    args = parser.parse_args()
    if not args.contact:
        parser.error("Set OPENLIBRARY_CONTACT or pass --contact; Open Library requests an identifying User-Agent for recurring API use.")
    agent = f"Pustakosh-Metadata-Importer/1.0 ({args.contact})"
    out = Path(args.output)
    results = []
    for kind in args.kinds:
        target = out / f"ol_dump_{kind}_latest.txt.gz"
        path = download(kind, target, agent)
        results.append({"kind": kind, "path": str(path), "size_gib": round(path.stat().st_size / 1024**3, 3)})
    print(results)

if __name__ == "__main__":
    main()
