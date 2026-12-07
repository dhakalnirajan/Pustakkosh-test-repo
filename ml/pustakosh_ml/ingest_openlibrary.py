"""Streaming parser for Open Library's tab-separated monthly JSON dumps."""
import gzip, json
from pathlib import Path
from .normalize import normalize_text


def iter_jsonl(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as stream:
        for line in stream:
            line = line.rstrip("\n")
            if not line:
                continue
            try:
                parts = line.split("\t", 4)
                if len(parts) == 5:
                    # type, key, revision, last_modified, JSON payload
                    yield {"type": parts[0], "key": parts[1], "revision": parts[2],
                           "last_modified": parts[3], "data": json.loads(parts[4])}
                else:
                    # Also support JSONL fixtures exported by tests/local tools.
                    yield json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue


def normalize_work(record):
    data = record.get("data", record)
    title = data.get("title")
    if not title:
        return None
    authors = data.get("authors") or []
    languages = data.get("languages") or []
    language = languages[0].get("key", "").split("/")[-1] if languages and isinstance(languages[0], dict) else ""
    description = data.get("description")
    if isinstance(description, dict):
        description = description.get("value")
    return {"source": "openlibrary", "source_key": record.get("key") or data.get("key"),
            "title": title, "normalized_title": normalize_text(title), "description": description,
            "subjects": data.get("subjects", []), "author_keys": [x.get("author", x).get("key") for x in authors if isinstance(x, dict)],
            "language": language, "cover_id": (data.get("covers") or [None])[0]}
