"""Normalize third-party book datasets into Pustakosh's metadata-only contract.

No adapters store local files, reviewer identities, or raw Goodreads user data. Review
text is a separate, rights-gated field and is discarded unless an attestation is supplied.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urlparse


def _json_value(value: Any, default: Any = None) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return default
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return value
    return value


def _list(value: Any) -> list[str]:
    value = _json_value(value, [])
    if isinstance(value, list):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]
    if isinstance(value, str):
        # Goodreads sometimes stores JSON arrays; some book tables use "By Author".
        cleaned = re.sub(r"^\s*By\s+", "", value, flags=re.I).strip()
        return [part.strip() for part in re.split(r"\s*[|;]\s*|\s*,\s*(?=[A-Z])", cleaned) if part.strip()]
    return []


def _number(value: Any, integer: bool = False) -> int | float | None:
    if value is None or value == "":
        return None
    try:
        cleaned = re.sub(r"[^0-9.\-]", "", str(value))
        if not cleaned:
            return None
        number = float(cleaned)
        return int(number) if integer else number
    except (TypeError, ValueError):
        return None


def _year(value: Any) -> int | None:
    if value is None:
        return None
    match = re.search(r"(?:18|19|20|21)\d{2}", str(value))
    return int(match.group(0)) if match else None


def _distribution(value: Any) -> dict[str, dict[str, int | float]]:
    parsed = _json_value(value, {})
    if not isinstance(parsed, dict):
        return {}
    result: dict[str, dict[str, int | float]] = {}
    for star in range(1, 6):
        item = parsed.get(f"{star}_stars") or parsed.get(f"{star}_star") or {}
        item = _json_value(item, {})
        if not isinstance(item, dict):
            continue
        count = _number(item.get("reviews_num"), integer=True)
        percent = _number(item.get("reviews_percentage"))
        if count is not None or percent is not None:
            result[str(star)] = {
                "count": int(count or 0),
                "percentage": float(percent or 0),
            }
    return result


def _safe_source_url(value: Any, allowed_hosts: tuple[str, ...]) -> str | None:
    if not value:
        return None
    try:
        parsed = urlparse(str(value).strip())
        if parsed.scheme == "https" and any(parsed.hostname == host or (parsed.hostname or "").endswith("." + host) for host in allowed_hosts):
            return str(value).strip()[:1200]
    except ValueError:
        pass
    return None


def normalize_goodreads(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    title = str(row.get("name") or row.get("title") or "").strip()
    if not title:
        return None
    authors = _list(row.get("author") or row.get("authors"))
    about = _json_value(row.get("about_author"), {})
    author_name = about.get("name") if isinstance(about, dict) else None
    if author_name and author_name not in authors:
        authors.append(str(author_name))
    return {
        "source": "brightdata_goodreads",
        "source_key": str(row.get("id") or row.get("url") or title)[:300],
        "source_url": _safe_source_url(row.get("url"), ("goodreads.com",)),
        "title": title[:500],
        "authors": authors,
        "author_bio": (str(about.get("about") or "").strip() or None) if isinstance(about, dict) else None,
        "author_source_name": str(author_name or "").strip() or None,
        "author_book_count": _number(about.get("num_books"), integer=True) if isinstance(about, dict) else None,
        "author_follower_count": _number(about.get("num_followers"), integer=True) if isinstance(about, dict) else None,
        "description": str(row.get("summary") or "").strip() or None,
        "language": str(row.get("language") or "").strip() or None,
        "subjects": _list(row.get("genres")),
        "publish_year": _year(row.get("first_published")),
        "external_rating": _number(row.get("star_rating")),
        "rating_count": _number(row.get("num_ratings"), integer=True) or 0,
        "review_count": _number(row.get("num_reviews"), integer=True) or 0,
        "rating_distribution": _distribution(row.get("community_reviews")),
        "attribution": "Goodreads book data via Bright Data",
        "data_license": "bright-data-master-service-agreement",
        "display_allowed": bool(display_rights),
        "training_allowed": bool(training_rights),
        "review_text": None,  # This dataset contains counts/distribution, not review bodies.
        "cover_url": None,
    }


def normalize_books_library(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    title = str(row.get("Title") or row.get("title") or "").strip()
    if not title:
        return None
    authors = _list(row.get("Authors") or row.get("authors"))
    category = _list(row.get("Category") or row.get("category"))
    publish_year = _year(row.get("Publish Date (Year)") or row.get("publish_year"))
    return {
        "source": "hf_buithien_bookslibrary",
        "source_key": str(row.get("ISBN") or row.get("isbn") or f"{title}|{'|'.join(authors)}")[:300],
        "title": title[:500], "authors": authors,
        "description": str(row.get("Description") or row.get("description") or "").strip() or None,
        "subjects": category, "publisher": str(row.get("Publisher") or "").strip() or None,
        "cover_url": _safe_source_url(row.get("Image-URL-L") or row.get("Image URL") or row.get("image_url"), ("images-na.ssl-images-amazon.com", "m.media-amazon.com")),
        "publish_year": publish_year,
        "external_rating": None, "rating_count": 0, "review_count": 0,
        "rating_distribution": {}, "attribution": "buithien/BooksLibrary (Hugging Face)",
        "data_license": "MIT (dataset card claim; verify underlying source provenance)",
        "display_allowed": bool(display_rights), "training_allowed": bool(training_rights), "review_text": None,
    }


def normalize_books_dataset(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    title = str(row.get("Book-Title") or row.get("Book Title") or row.get("title") or "").strip()
    if not title:
        return None
    isbn = re.sub(r"[^0-9Xx]", "", str(row.get("ISBN") or row.get("isbn") or "")).upper() or None
    author = str(row.get("Book-Author") or row.get("Book Author") or row.get("author") or "").strip()
    return {
        "source": "hf_buithien_booksdataset", "source_key": isbn or f"{title}|{author}"[:300],
        "title": title[:500], "authors": [author] if author else [], "isbn": isbn,
        "description": None, "subjects": [], "external_rating": None,
        "rating_count": 0, "review_count": 0, "rating_distribution": {},
        "attribution": "buithien/BooksDataset (Hugging Face)",
        "data_license": "MIT (dataset card claim; verify underlying source provenance)",
        "display_allowed": bool(display_rights), "training_allowed": bool(training_rights), "review_text": None,
        "cover_url": _safe_source_url(row.get("Image-URL-L") or row.get("Image-URL-M") or row.get("Image-URL-S"), ("images-na.ssl-images-amazon.com", "m.media-amazon.com")),
    }


def normalize_amazon_book(row: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize the book-details side of Amazon Books Reviews / Kaggle exports."""
    title = str(row.get("Title") or row.get("title") or row.get("Book-Title") or "").strip()
    if not title:
        return None
    authors = _list(row.get("authors") or row.get("Authors") or row.get("Book-Author"))
    isbn = row.get("ISBN") or row.get("isbn") or row.get("Id") or row.get("id")
    asin = row.get("asin") or row.get("ASIN")
    return {
        "source": "kaggle_amazon_books_reviews", "source_key": str(isbn or row.get("asin") or title)[:300],
        "title": title[:500], "authors": authors, "isbn": isbn,
        "description": str(row.get("description") or row.get("Description") or "").strip() or None,
        "subjects": _list(row.get("categories") or row.get("Category")),
        "publisher": str(row.get("publisher") or row.get("Publisher") or "").strip() or None,
        "publish_year": _year(row.get("publishedDate") or row.get("Publish Date")),
        "cover_url": _safe_source_url(row.get("thumbnail") or row.get("image_url") or row.get("image"), ("books.google.com", "books.googleusercontent.com", "images-na.ssl-images-amazon.com", "m.media-amazon.com")),
        "external_rating": None, "rating_count": 0, "review_count": 0,
        "rating_distribution": {}, "attribution": "Amazon Books dataset via Kaggle",
        "data_license": "Kaggle dataset license/provenance must be independently verified",
        "display_allowed": False, "training_allowed": False, "review_text": None,
    }


def normalize_amazon_review(row: dict[str, Any], *, review_display_rights: bool = False) -> dict[str, Any] | None:
    """Normalize a review row without persisting reviewer/account identifiers.

    Supports the common Kaggle Amazon Books Reviews fields (review/text,
    review/score, review/time, review/summary) and simpler aliases.
    """
    body = str(row.get("review/text") or row.get("reviewText") or row.get("review_body") or row.get("review_text") or "").strip()
    if not body:
        return None
    rating = _number(row.get("review/score") or row.get("overall") or row.get("rating") or row.get("stars"))
    title = str(row.get("review/summary") or row.get("summary") or row.get("review_title") or "").strip() or None
    review_date = str(row.get("review/time") or row.get("reviewTime") or row.get("review_date") or "").strip()
    isbn = row.get("ISBN") or row.get("isbn") or row.get("isbn13") or row.get("isbn10") or row.get("Id") or row.get("id")
    asin = row.get("asin") or row.get("ASIN")
    book_title = str(row.get("Title") or row.get("title") or row.get("Book-Title") or row.get("book_title") or "").strip() or None
    # Hashing is only for idempotency. Reviewer IDs, profile names and usernames are not retained.
    import hashlib
    source_key = hashlib.sha256((str(asin or isbn or book_title or "unknown") + "|" + review_date + "|" + body).encode("utf-8")).hexdigest()
    return {
        "source": "amazon_books_reviews", "source_key": source_key,
        "book_source_key": str(asin or isbn or book_title or "unknown")[:300],
        "review_text": body[:20000], "review_rating": rating,
        "review_title": title, "review_date": review_date[:40] or None,
        "review_url": None, "attribution": "Amazon book reviews dataset via Kaggle",
        "data_license": "Kaggle dataset license and underlying review rights require verification",
        "display_allowed": bool(review_display_rights), "isbn": isbn,
        "title": book_title, "source_url": None,
    }


def normalize_pfaha_goodreads(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    """Normalize pfaha/goodreads-books book-level metadata and aggregate ratings."""
    if row.get("catalog_guideline_violation") in (True, 1, "true", "True", "1"):
        return None
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    contributors = _json_value(row.get("contributors"), [])
    authors: list[str] = []
    if isinstance(contributors, list):
        authors = [str(item.get("name") or "").strip() for item in contributors if isinstance(item, dict) and str(item.get("name") or "").strip()]
    if not authors and row.get("first_author"):
        authors = [str(row["first_author"]).strip()]
    return {
        "source": "hf_pfaha_goodreads_books",
        "source_key": str(row.get("book_id") or row.get("work_id") or row.get("isbn13") or title)[:300],
        "source_url": _safe_source_url(row.get("url"), ("goodreads.com",)),
        "title": title[:500], "authors": authors,
        "description": str(row.get("description") or "").strip() or None,
        "subjects": _list(row.get("genres")), "language": str(row.get("language") or "").strip() or None,
        "isbn10": re.sub(r"[^0-9Xx]", "", str(row.get("isbn10") or "")).upper() or None,
        "isbn13": re.sub(r"[^0-9]", "", str(row.get("isbn13") or "")) or None,
        "publisher": str(row.get("publisher") or "").strip() or None,
        "publish_year": _year(row.get("publication_date")),
        "format": str(row.get("format") or "").strip() or None,
        "page_count": _number(row.get("pages"), integer=True),
        "external_rating": _number(row.get("average_rating")),
        "rating_count": _number(row.get("ratings_count"), integer=True) or 0,
        "review_count": _number(row.get("reviews_count"), integer=True) or 0,
        "rating_distribution": {}, "attribution": "pfaha/goodreads-books (Hugging Face)",
        "data_license": "other; Goodreads Terms of Service apply; commercial use requires separate review",
        "display_allowed": bool(display_rights), "training_allowed": bool(training_rights),
        "review_text": None,
    }


def normalize_open_shelf(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    """Normalize OpenShelf book rows; never transfer personal shelves or contributor IDs."""
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    authors = [str(row.get("author") or "").strip()] if str(row.get("author") or "").strip() else []
    authors.extend(_list(row.get("additional_authors")))
    count = int(_number(row.get("community_rating_count"), integer=True) or 0)
    rating_sum = _number(row.get("community_rating_sum")) or 0.0
    average = rating_sum / count if count > 0 else None
    subjects = _list(row.get("genre_tags")) + [f"mood:{tag}" for tag in _list(row.get("mood_tags"))]
    isbn13 = re.sub(r"[^0-9]", "", str(row.get("isbn13") or "")) or None
    return {
        "source": "hf_meganariley_open_shelf",
        "source_key": str(row.get("isbn13") or row.get("goodreads_id") or f"{title}|{'|'.join(authors)}")[:300],
        "title": title[:500], "authors": list(dict.fromkeys(authors)),
        "subjects": subjects, "publisher": str(row.get("publisher") or "").strip() or None,
        "isbn13": isbn13, "publish_year": _year(row.get("year_published")),
        "format": str(row.get("binding") or "").strip() or None,
        "page_count": _number(row.get("num_pages"), integer=True),
        "external_rating": average, "rating_count": count, "review_count": 0,
        "rating_distribution": {}, "attribution": "meganariley/open-shelf (Hugging Face)",
        "data_license": "ODC-By; seed data originates from a personal Goodreads export; review provenance before commercial reuse",
        "display_allowed": bool(display_rights), "training_allowed": bool(training_rights),
        "review_text": None,
        # goodreads_shelf, goodreads_rating, date_read, date_added and hf_username
        # are deliberately excluded: they are individual reader/account data.
    }


def normalize_doab_metadata(row: dict[str, Any], *, display_rights: bool = False, training_rights: bool = False) -> dict[str, Any] | None:
    """Extract bibliographic fields only; deliberately ignore PDF/page-image content."""
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    authors = _list(row.get("authors"))
    isbn_values = _list(row.get("isbn"))
    isbn13 = next((re.sub(r"[^0-9]", "", item) for item in isbn_values if len(re.sub(r"[^0-9]", "", item)) == 13), None)
    isbn10 = next((re.sub(r"[^0-9Xx]", "", item).upper() for item in isbn_values if len(re.sub(r"[^0-9Xx]", "", item)) == 10), None)
    handle = _safe_source_url(row.get("url_doab_handle"), ("directory.doabooks.org",))
    license_type = str(row.get("license_type") or "unspecified").strip()
    license_url = _safe_source_url(row.get("license_url"), ("creativecommons.org",))
    return {
        "source": "hf_biglam_doab_metadata", "source_key": str(row.get("record_id") or isbn13 or title)[:300],
        "source_url": handle, "title": title[:500], "authors": authors,
        "description": str(row.get("abstract") or "").strip() or None,
        "subjects": _list(row.get("subjects")), "language": str(row.get("language") or "").strip() or None,
        "isbn10": isbn10, "isbn13": isbn13,
        "publisher": str(row.get("publisher") or "").strip() or None,
        "publish_year": _year(row.get("publication_year")),
        "page_count": _number(row.get("num_pages"), integer=True),
        "external_rating": None, "rating_count": 0, "review_count": 0,
        "rating_distribution": {}, "attribution": "BigLAM DOAB metadata extraction (Hugging Face)",
        "data_license": f"{license_type}; {license_url or 'license URL not provided'}",
        "display_allowed": bool(display_rights), "training_allowed": bool(training_rights),
        "review_text": None,
        # url_pdf, pdf_path, page_texts, page_images and raw_marc are not retained.
    }
