"""Stream Open Library works/editions/authors dumps into a metadata-only CSV.

The temporary SQLite indexes keep the full dump out of RAM. Rows represent a work
plus one edition. The importer deduplicates the work by source key and stores each
edition separately. No book contents or page text are read.
"""
from __future__ import annotations

import argparse
import csv
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from .ingest_openlibrary import iter_jsonl

FIELDS = [
    "source", "source_key", "title", "authors", "author", "language", "subjects",
    "description", "publish_year", "publisher", "cover_url", "isbn10", "isbn13", "training_allowed",
]


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _text(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("value", "")
    if isinstance(value, list):
        return " | ".join(str(x).strip() for x in value if str(x).strip())
    return str(value or "").strip()


def _language(data: dict) -> str:
    for item in _as_list(data.get("languages")):
        key = item.get("key", "") if isinstance(item, dict) else ""
        code = str(key).rstrip("/").split("/")[-1]
        if code:
            return code[:16]
    return ""


def _cover_url(cover_id: Any) -> str:
    try:
        numeric = int(cover_id)
    except (TypeError, ValueError):
        return ""
    return f"https://covers.openlibrary.org/b/id/{numeric}-M.jpg"


def _isbn(value: Any, length: int) -> str:
    for raw in _as_list(value):
        token = "".join(ch for ch in str(raw).upper() if ch.isdigit() or ch == "X")
        if len(token) == length:
            return token
    return ""


def _configure(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA journal_mode=OFF")
    db.execute("PRAGMA synchronous=OFF")
    db.execute("PRAGMA temp_store=FILE")
    db.execute("PRAGMA cache_size=-65536")  # 64 MiB page cache


def build_author_index(path: str | Path, db: sqlite3.Connection, batch_size: int = 20_000) -> int:
    db.execute("CREATE TABLE author_index (key TEXT PRIMARY KEY, name TEXT NOT NULL)")
    batch: list[tuple[str, str]] = []
    count = 0
    for rec in iter_jsonl(path):
        data = rec.get("data", rec)
        key = str(rec.get("key") or data.get("key") or "")
        name = _text(data.get("name"))
        if key and name:
            batch.append((key, name[:300]))
        if len(batch) >= batch_size:
            db.executemany("INSERT OR REPLACE INTO author_index(key,name) VALUES (?,?)", batch)
            db.commit(); count += len(batch); batch.clear()
    if batch:
        db.executemany("INSERT OR REPLACE INTO author_index(key,name) VALUES (?,?)", batch)
        db.commit(); count += len(batch)
    return count


def build_edition_index(path: str | Path, db: sqlite3.Connection, batch_size: int = 30_000) -> int:
    db.execute("""CREATE TABLE edition_index (
        work_key TEXT NOT NULL, edition_key TEXT, isbn10 TEXT, isbn13 TEXT,
        publisher TEXT, publish_year INTEGER, cover_id INTEGER
    )""")
    batch: list[tuple] = []
    count = 0
    for rec in iter_jsonl(path):
        data = rec.get("data", rec)
        edition_key = rec.get("key") or data.get("key")
        if not edition_key:
            continue
        publishers = _as_list(data.get("publishers"))
        publish_dates = _as_list(data.get("publish_date"))
        date = str(publish_dates[0] if publish_dates else "")
        year = int(date[:4]) if date[:4].isdigit() else None
        covers = _as_list(data.get("covers"))
        cover = covers[0] if covers else None
        isbn10 = _isbn(data.get("isbn_10"), 10) or None
        isbn13 = _isbn(data.get("isbn_13"), 13) or None
        publisher = _text(publishers[0]) if publishers else ""
        for link in _as_list(data.get("works")):
            work_key = link.get("key") if isinstance(link, dict) else None
            if work_key:
                batch.append((str(work_key), str(edition_key), isbn10, isbn13, publisher[:300], year, cover))
        if len(batch) >= batch_size:
            db.executemany("INSERT INTO edition_index VALUES (?,?,?,?,?,?,?)", batch)
            db.commit(); count += len(batch); batch.clear()
    if batch:
        db.executemany("INSERT INTO edition_index VALUES (?,?,?,?,?,?,?)", batch)
        db.commit(); count += len(batch)
    db.execute("CREATE INDEX ix_edition_index_work ON edition_index(work_key)")
    db.commit()
    return count


def export(works: str | Path, output: str | Path, authors: str | Path | None = None,
           editions: str | Path | None = None, limit: int = 0, training_authorized: bool = False) -> int:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pustakosh-openlibrary-index-") as tmp:
        db = sqlite3.connect(Path(tmp) / "metadata-index.sqlite")
        try:
            _configure(db)
            if authors:
                build_author_index(authors, db)
            if editions:
                build_edition_index(editions, db)
            author_available = bool(authors)
            edition_available = bool(editions)
            count = 0
            with output.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS)
                writer.writeheader()
                for rec in iter_jsonl(works):
                    data = rec.get("data", rec)
                    title = _text(data.get("title"))
                    key = str(rec.get("key") or data.get("key") or "")
                    if not title or not key:
                        continue
                    author_names: list[str] = []
                    for item in _as_list(data.get("authors")):
                        raw_author = item.get("author", item) if isinstance(item, dict) else {}
                        author_key = raw_author.get("key") if isinstance(raw_author, dict) else None
                        if author_key and author_available:
                            found = db.execute("SELECT name FROM author_index WHERE key=?", (author_key,)).fetchone()
                            if found and found[0] and found[0] not in author_names:
                                author_names.append(found[0])
                    edition_rows = []
                    if edition_available:
                        edition_rows = db.execute(
                            "SELECT isbn10,isbn13,publisher,publish_year,cover_id FROM edition_index WHERE work_key=? ORDER BY COALESCE(publish_year,0) DESC, edition_key",
                            (key,),
                        ).fetchall()
                    if not edition_rows:
                        work_cover = (_as_list(data.get("covers")) or [None])[0]
                        edition_rows = [(None, None, "", None, work_cover)]
                    description = _text(data.get("description"))
                    subjects = "|".join(_text(x) for x in _as_list(data.get("subjects")) if _text(x))
                    for isbn10, isbn13, publisher, year, edition_cover in edition_rows:
                        work_cover = (_as_list(data.get("covers")) or [None])[0]
                        cover_url = _cover_url(work_cover or edition_cover)
                        writer.writerow({
                            "source": "openlibrary_dump", "source_key": key, "title": title,
                            "authors": " | ".join(author_names), "author": author_names[0] if author_names else "",
                            "language": _language(data), "subjects": subjects[:8000],
                            "description": description[:20000], "publish_year": year or "",
                            "publisher": publisher or "", "cover_url": cover_url,
                            "isbn10": isbn10 or "", "isbn13": isbn13 or "",
                            "training_allowed": str(bool(training_authorized)).lower(),
                        })
                        count += 1
                    if limit and count >= limit:
                        break
            return count
        finally:
            db.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--works", required=True)
    p.add_argument("--authors")
    p.add_argument("--editions")
    p.add_argument("--output", required=True)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--training-authorized", action="store_true", help="Explicitly allow Open Library metadata in model training after a source-rights review")
    args = p.parse_args()
    rows = export(args.works, args.output, args.authors, args.editions, args.limit, args.training_authorized)
    print({"output": str(Path(args.output).resolve()), "rows_written": rows,
           "book_contents_imported": False, "metadata_only": True})


if __name__ == "__main__":
    main()
