"""Official/structured catalog connectors. No HTML scraping is implemented here."""
from __future__ import annotations

import os
import time
from typing import Iterator
import httpx
from urllib.parse import urlsplit


def _safe_cover_url(value: str | None) -> str | None:
    if not value:
        return None
    try:
        parsed = urlsplit(str(value).strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        allowed = {"covers.openlibrary.org", "books.google.com", "books.googleusercontent.com",
                   "tile.loc.gov", "www.loc.gov"}
        if parsed.scheme == "https" and host in allowed and not parsed.username and not parsed.password:
            return str(value).strip()[:1200]
    except ValueError:
        pass
    return None


def _user_agent() -> str:
    contact = os.getenv("OPENLIBRARY_CONTACT", "")
    if not contact:
        raise RuntimeError("Set OPENLIBRARY_CONTACT to an email/contact address before using Open Library APIs")
    return f"PustakoshMetadataIngestion/1.2 ({contact})"


class OpenLibrary:
    """Open Library human-request API; use monthly dumps for bulk catalog imports."""
    def __init__(self, timeout: int = 20, min_interval: float = 1 / 3):
        self.client = httpx.Client(timeout=timeout, headers={"User-Agent": _user_agent()})
        self.min_interval = max(1 / 3, float(min_interval))
        self._last_request = 0.0

    def _get(self, url: str, **kwargs):
        wait = self.min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        response = self.client.get(url, **kwargs)
        self._last_request = time.monotonic()
        response.raise_for_status()
        return response

    def search(self, query: str, limit: int = 100) -> Iterator[dict]:
        response = self._get("https://openlibrary.org/search.json", params={"q": query, "limit": min(limit, 100)})
        for doc in response.json().get("docs", []):
            isbn_values = [str(x) for x in (doc.get("isbn") or [])]
            yield {
                "source": "openlibrary", "source_key": doc.get("key"),
                "source_url": f"https://openlibrary.org{doc.get('key')}" if doc.get("key") else None,
                "title": doc.get("title"), "authors": doc.get("author_name") or [],
                "year": doc.get("first_publish_year"),
                "language": (doc.get("language") or [None])[0],
                "subjects": (doc.get("subject") or [])[:40],
                "isbn10": next((x for x in isbn_values if len(x) == 10), None),
                "isbn13": next((x for x in isbn_values if len(x) == 13), None),
                "cover_url": f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg" if doc.get("cover_i") else None,
                "attribution": "Open Library", "data_license": "Open Library catalog data; verify field-specific terms",
                "training_allowed": os.getenv("OPENLIBRARY_TRAINING_AUTHORIZED") == "1",
            }


class GoogleBooks:
    """Google Books API connector. Production/commercial use needs terms review."""
    def __init__(self, api_key: str | None = None, timeout: int = 20,
                 terms_reviewed: bool = False, commercial_authorized: bool = False,
                 public_display_authorized: bool = False, commercial_mode: bool | None = None):
        self.api_key = api_key
        self.terms_reviewed = terms_reviewed
        self.commercial_authorized = commercial_authorized
        self.public_display_authorized = public_display_authorized
        # Fail closed: SaaS/commercial mode is the default. Local free-only testing
        # must opt out explicitly with PUSTAKOSH_COMMERCIAL_MODE=0.
        self.commercial_mode = (os.getenv("PUSTAKOSH_COMMERCIAL_MODE", "1") == "1"
                                if commercial_mode is None else bool(commercial_mode))
        self.client = httpx.Client(timeout=timeout, headers={"User-Agent": "PustakoshMetadataIngestion/1.2"})

    def search(self, query: str, limit: int = 40) -> Iterator[dict]:
        if not self.terms_reviewed:
            raise RuntimeError("Set GOOGLE_BOOKS_TERMS_REVIEWED=1 after reviewing Google's Books API terms")
        if self.commercial_mode and not self.commercial_authorized:
            raise RuntimeError("Google Books API commercial use requires separate written authorization; obtain it before setting GOOGLE_BOOKS_COMMERCIAL_AUTHORIZED=1")
        params = {"q": query, "maxResults": min(limit, 40)}
        if self.api_key:
            params["key"] = self.api_key
        response = self.client.get("https://www.googleapis.com/books/v1/volumes", params=params)
        response.raise_for_status()
        for item in response.json().get("items", []):
            info = item.get("volumeInfo", {})
            identifiers = {x.get("type"): x.get("identifier") for x in info.get("industryIdentifiers", [])}
            yield {
                "source": "google_books", "source_key": item.get("id"),
                "source_url": info.get("infoLink"), "title": info.get("title"),
                "authors": info.get("authors") or [],
                "year": (info.get("publishedDate") or "")[:4],
                "isbn13": identifiers.get("ISBN_13"), "isbn10": identifiers.get("ISBN_10"),
                "description": info.get("description"), "language": info.get("language"),
                "subjects": info.get("categories") or [], "publisher": info.get("publisher"),
                "cover_url": _safe_cover_url((info.get("imageLinks") or {}).get("thumbnail")),
                "external_rating": info.get("averageRating"),
                "rating_count": info.get("ratingsCount", 0),
                "review_count": info.get("ratingsCount", 0),
                "attribution": "Google Books", "data_license": "Google Books API Terms of Service",
                "display_allowed": self.public_display_authorized,
                "training_allowed": os.getenv("GOOGLE_BOOKS_TRAINING_AUTHORIZED") == "1",
            }


class LibraryOfCongress:
    """Library of Congress JSON API for additional bibliographic discovery."""
    def __init__(self, timeout: int = 20):
        contact = os.getenv("OPENLIBRARY_CONTACT", "")
        self.client = httpx.Client(timeout=timeout, headers={
            "User-Agent": f"PustakoshMetadataIngestion/1.2 ({contact or 'metadata-contact-required'})"
        })

    def search(self, query: str, limit: int = 50) -> Iterator[dict]:
        response = self.client.get("https://www.loc.gov/books/", params={
            "q": query, "fo": "json", "c": min(limit, 100),
        })
        response.raise_for_status()
        payload = response.json()
        for item in payload.get("results", []):
            title = item.get("title") or item.get("item")
            if not title:
                continue
            image = item.get("image_url")
            if isinstance(image, list): image = image[0] if image else None
            image = _safe_cover_url(image)
            yield {
                "source": "library_of_congress", "source_key": str(item.get("id") or item.get("url") or title)[:300],
                "source_url": item.get("url") if str(item.get("url") or "").startswith("https://www.loc.gov/") else None, "title": str(title).strip(),
                "authors": item.get("contributor") or item.get("contributors") or [],
                "year": item.get("date"), "description": item.get("description"),
                "language": None, "subjects": item.get("subject") or [],
                "cover_url": image, "attribution": "Library of Congress",
                "data_license": "Verify record-specific rights/terms and image rights",
                "training_allowed": os.getenv("LOC_TRAINING_AUTHORIZED") == "1",
            }

    def close(self):
        self.client.close()
