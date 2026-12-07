"""Idempotent tenant-scoped bibliographic metadata importer (never book content)."""
from __future__ import annotations
import argparse, csv, hashlib, json, re, sys
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from sqlalchemy import create_engine, select, or_
from sqlalchemy.orm import Session
from app.models import Tenant, Work, Edition, Author, WorkAuthor, SourceRecord, CommunityBookStats, ExternalBookReview
from app.normalization import normalize_text
from urllib.parse import urlsplit


def clean_cover_url(value):
    if not value:
        return None
    try:
        parsed = urlsplit(str(value).strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        allowed = {"covers.openlibrary.org", "books.google.com", "books.googleusercontent.com",
                   "images-na.ssl-images-amazon.com", "m.media-amazon.com", "tile.loc.gov", "www.loc.gov"}
        if parsed.scheme == "https" and host in allowed and not parsed.username and not parsed.password:
            return str(value).strip()[:1200]
    except ValueError:
        pass
    return None


def clean_source_url(value):
    if not value:
        return None
    allowed = {"goodreads.com", "www.goodreads.com", "openlibrary.org", "www.openlibrary.org",
               "books.google.com", "www.loc.gov", "loc.gov", "www.kaggle.com", "kaggle.com",
               "huggingface.co", "www.huggingface.co", "directory.doabooks.org"}
    try:
        parsed = urlsplit(str(value).strip())
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme == "https" and host in allowed and not parsed.username and not parsed.password:
            return str(value).strip()[:1200]
    except ValueError:
        pass
    return None


def clean_isbn(value):
    if not value: return None
    normalized = re.sub(r"[^0-9Xx]", "", str(value)).upper()
    return normalized if len(normalized) in (10, 13) else None


def parse_subjects(value):
    if not value: return []
    if isinstance(value, list): return [str(item).strip() for item in value if str(item).strip()]
    if str(value).lstrip().startswith("["):
        try: parsed=json.loads(value)
        except json.JSONDecodeError: parsed=[]
        return [str(item).strip() for item in parsed if str(item).strip()] if isinstance(parsed,list) else []
    return [item.strip() for item in str(value).split("|") if item.strip()]


def parse_authors(row):
    values = []
    raw = row.get("authors")
    if isinstance(raw, list): values.extend(raw)
    elif raw:
        try:
            parsed = json.loads(raw) if str(raw).lstrip().startswith("[") else None
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list): values.extend(parsed)
        else: values.extend(re.split(r"\s*[|;]\s*", str(raw)))
    if row.get("author"):
        author = row["author"]
        if isinstance(author, list): values.extend(author)
        else: values.append(author)
    return list(dict.fromkeys(str(x).strip() for x in values if x and str(x).strip()))


def parse_distribution(value):
    if not value: return {}
    if isinstance(value, dict): return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, json.JSONDecodeError):
        return {}


def truthy(value):
    return str(value).strip().lower() in {"true", "1", "yes", "y"}


def parse_external_date(value):
    if value in (None, ""):
        return None
    text = str(value).strip()
    if text.isdigit():
        try:
            return datetime.fromtimestamp(int(text), tz=timezone.utc).replace(tzinfo=None)
        except (ValueError, OSError, OverflowError):
            return None
    for pattern in ("%Y-%m-%d", "%m/%d/%Y", "%m-%d-%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def load_rights_attestation(path, source_key):
    if not path:
        raise ValueError(f"Rights-restricted source {source_key} requires an explicit attestation file")
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    item = (data.get("sources") or {}).get(source_key, {})
    if not isinstance(item, dict):
        raise ValueError(f"Missing rights attestation for {source_key}")
    if (not item.get("approved_by") or str(item.get("approved_by")).startswith("REPLACE_")
            or not str(item.get("terms_url", "")).startswith("https://") or not item.get("expires_at")):
        raise ValueError(f"Rights attestation for {source_key} must include a real approved_by, HTTPS terms_url, and expires_at")
    from datetime import date
    try:
        expires = date.fromisoformat(str(item["expires_at"])[:10])
    except ValueError as exc:
        raise ValueError(f"Invalid expires_at date in rights attestation for {source_key}") from exc
    if expires < date.today():
        raise ValueError(f"Rights attestation expired for {source_key}: {expires.isoformat()}")
    return item


def import_rows(path, database_url, tenant_slug="public", source="csv", dry_run=False, batch_size=500, rights_attestation_file=None):
    engine=create_engine(database_url,pool_pre_ping=True)
    try:
        with Session(engine) as db:
            tenant=db.scalar(select(Tenant).where(Tenant.slug==tenant_slug, Tenant.is_active.is_(True), Tenant.status=="active"))
            if tenant is None:
                raise ValueError(f"Tenant '{tenant_slug}' is not provisioned or is suspended; importer never creates tenants")
            counts={"inserted":0,"updated":0,"skipped":0,"editions_added":0,"source_records":0}
            with open(path,encoding="utf-8-sig",newline="") as stream:
                for row_number,row in enumerate(csv.DictReader(stream),start=2):
                    title=(row.get("title") or "").strip()
                    if not title:
                        counts["skipped"]+=1; continue
                    source_key=(row.get("source_key") or row.get("work_id") or "").strip()
                    if not source_key:
                        source_key=hashlib.sha256((title+"|"+(row.get("author") or "")).encode()).hexdigest()
                    source_name=(row.get("source") or source).strip()[:80]
                    rights = {}
                    restricted_key = {
                        "brightdata_goodreads": "brightdata_goodreads",
                        "hf_buithien_bookslibrary": "books_library",
                        "hf_buithien_booksdataset": "books_dataset",
                        "kaggle_amazon_books_reviews": "amazon_books_reviews",
                        "amazon_books_reviews": "amazon_books_reviews",
                        "google_books": "google_books",
                        "hf_pfaha_goodreads_books": "pfaha_goodreads",
                        "hf_meganariley_open_shelf": "open_shelf",
                        "hf_biglam_doab_metadata": "doab_metadata",
                    }.get(source_name)
                    if restricted_key:
                        rights = load_rights_attestation(rights_attestation_file, restricted_key)
                        if rights.get("metadata_import") is not True:
                            raise ValueError(f"Import of {source_name} requires metadata_import=true in the rights attestation")
                        if restricted_key == "pfaha_goodreads" and rights.get("commercial_use_authorized") is not True:
                            raise ValueError("pfaha Goodreads metadata requires commercial_use_authorized=true before import into this product")
                        if restricted_key == "doab_metadata" and "NC" in str(row.get("data_license") or "").upper() and rights.get("commercial_use_authorized") is not True:
                            raise ValueError("DOAB non-commercial records require commercial_use_authorized=true before import into this product")
                    # Training permission is a separate, source-level gate. The CSV flag
                    # alone is never sufficient for a rights-restricted source.
                    row_training_flag = truthy(row.get("training_allowed"))
                    training_allowed = row_training_flag and (rights.get("training_use") is True if restricted_key else True)
                    # Never persist reviewer identities or review text inside raw source provenance.
                    private_keys = {"reviewtext", "review_text", "review_body", "review/text", "review/summary", "reviewerid", "reviewer_id", "reviewername", "reviewer_name", "profileName".lower(), "user_id", "userid"}
                    safe_row = {k: v for k, v in row.items() if k.lower() not in private_keys}
                    for url_field in ("source_url", "url", "review_url", "infoLink"):
                        if url_field in safe_row:
                            safe_row[url_field] = clean_source_url(safe_row[url_field])
                    payload=json.dumps(safe_row,ensure_ascii=False,sort_keys=True,default=str)
                    digest=hashlib.sha256(payload.encode()).hexdigest()
                    record=db.scalar(select(SourceRecord).where(
                        SourceRecord.tenant_id==tenant.id, SourceRecord.source==source_name, SourceRecord.source_key==source_key
                    ))
                    isbn10=clean_isbn(row.get("isbn10"))
                    isbn13=clean_isbn(row.get("isbn13"))
                    generic=clean_isbn(row.get("isbn"))
                    if generic and len(generic)==10 and not isbn10: isbn10=generic
                    if generic and len(generic)==13 and not isbn13: isbn13=generic
                    isbn_conditions=[]
                    if isbn10: isbn_conditions.append(Edition.isbn10==isbn10)
                    if isbn13: isbn_conditions.append(Edition.isbn13==isbn13)
                    work=db.scalar(select(Work).where(Work.id==record.work_id,Work.tenant_id==tenant.id)) if record and record.work_id else None
                    if work is None and isbn_conditions:
                        work=db.scalar(select(Work).join(Edition, Edition.work_id==Work.id).where(
                            Work.tenant_id==tenant.id, Edition.tenant_id==tenant.id, or_(*isbn_conditions)
                        ))
                    if work is None:
                        work=db.scalar(select(Work).where(Work.tenant_id==tenant.id,Work.normalized_title==normalize_text(title)))
                    if work is None:
                        work=Work(tenant_id=tenant.id,title=title,normalized_title=normalize_text(title),
                            description=(row.get("description") or "").strip() or None,
                            language=(row.get("language") or "").strip() or None,
                            subjects="|".join(parse_subjects(row.get("subjects"))),
                            cover_url=clean_cover_url(row.get("cover_url")))
                        db.add(work); db.flush(); counts["inserted"]+=1
                    else:
                        # Fill missing bibliographic fields but never silently overwrite curated metadata.
                        for field in ("description","language","cover_url"):
                            candidate=(row.get(field) or "").strip()
                            if field == "cover_url":
                                candidate = clean_cover_url(candidate) or ""
                            if not getattr(work,field) and candidate: setattr(work,field,candidate)
                        if not work.subjects and row.get("subjects"):
                            work.subjects="|".join(parse_subjects(row.get("subjects")))
                        counts["updated"]+=1
                    author_values=parse_authors(row)
                    author_source_name = (row.get("author_source_name") or "").strip()
                    for author_name in author_values:
                        author=db.scalar(select(Author).where(Author.tenant_id==tenant.id, Author.name==author_name))
                        if author is None:
                            author=Author(tenant_id=tenant.id,name=author_name);db.add(author);db.flush()
                        if not author.bio and row.get("author_bio") and (not author_source_name or author_source_name.casefold()==author_name.casefold()):
                            author.bio = str(row.get("author_bio"))[:20000]
                        try:
                            if author.external_book_count is None and row.get("author_book_count") not in (None, ""):
                                author.external_book_count = max(0, int(float(row.get("author_book_count"))))
                            if author.external_follower_count is None and row.get("author_follower_count") not in (None, ""):
                                author.external_follower_count = max(0, int(float(row.get("author_follower_count"))))
                        except (TypeError, ValueError):
                            pass
                        link=db.scalar(select(WorkAuthor).join(Work,Work.id==WorkAuthor.work_id).where(
                            Work.tenant_id==tenant.id, WorkAuthor.work_id==work.id, WorkAuthor.author_id==author.id
                        ))
                        if link is None: db.add(WorkAuthor(work_id=work.id,author_id=author.id))
                    if isbn10 or isbn13 or row.get("publisher") or row.get("publish_year") or row.get("year") or row.get("format") or row.get("page_count"):
                        duplicate_conditions=[]
                        if isbn10: duplicate_conditions.append(Edition.isbn10==isbn10)
                        if isbn13: duplicate_conditions.append(Edition.isbn13==isbn13)
                        duplicate=db.scalar(select(Edition).where(
                            Edition.tenant_id==tenant.id, Edition.work_id==work.id,
                            or_(*duplicate_conditions) if duplicate_conditions else Edition.work_id==work.id
                        ))
                        if duplicate is None:
                            year_value=row.get("publish_year") or row.get("year") or ""
                            year=int(year_value) if str(year_value).isdigit() else None
                            page_count = int(row.get("page_count")) if str(row.get("page_count") or "").isdigit() and int(row.get("page_count")) > 0 else None
                            db.add(Edition(tenant_id=tenant.id,work_id=work.id,isbn10=isbn10,isbn13=isbn13,
                                publisher=(row.get("publisher") or "").strip() or None,publish_year=year,
                                page_count=page_count, format=(row.get("format") or "").strip() or None))
                            counts["editions_added"]+=1
                    if record is None:
                        db.add(SourceRecord(tenant_id=tenant.id,source=source_name,source_key=source_key,
                            payload_hash=digest,work_id=work.id,raw_json=payload,training_allowed=bool(training_allowed)));counts["source_records"]+=1
                    else:
                        record.payload_hash=digest;record.work_id=work.id;record.raw_json=payload
                        record.training_allowed = bool(training_allowed)

                    external_rating = row.get("external_rating") or row.get("star_rating")
                    rating_count = row.get("rating_count") or row.get("num_ratings") or 0
                    review_count = row.get("review_count") or row.get("num_reviews") or 0
                    distribution = parse_distribution(row.get("rating_distribution") or row.get("community_reviews"))
                    try: external_rating = float(external_rating) if external_rating not in (None, "") else None
                    except (TypeError, ValueError): external_rating = None
                    try: rating_count = max(0, int(float(rating_count or 0)))
                    except (TypeError, ValueError): rating_count = 0
                    try: review_count = max(0, int(float(review_count or 0)))
                    except (TypeError, ValueError): review_count = 0
                    if external_rating is not None or rating_count or review_count or distribution:
                        stats = db.scalar(select(CommunityBookStats).where(
                            CommunityBookStats.tenant_id == tenant.id,
                            CommunityBookStats.work_id == work.id,
                            CommunityBookStats.source == source_name,
                            CommunityBookStats.source_key == source_key,
                        ))
                        can_display = truthy(row.get("display_allowed"))
                        if restricted_key:
                            can_display = can_display and rights.get("public_display") is True
                        if stats is None:
                            stats = CommunityBookStats(tenant_id=tenant.id, work_id=work.id, source=source_name, source_key=source_key)
                            db.add(stats)
                        stats.average_rating = external_rating
                        stats.ratings_count = rating_count
                        stats.reviews_count = review_count
                        stats.rating_distribution = distribution
                        stats.source_url = clean_source_url(row.get("source_url") or row.get("url"))
                        stats.attribution = (row.get("attribution") or source_name)[:300]
                        stats.data_license = (row.get("data_license") or "unspecified")[:160]
                        stats.display_allowed = bool(can_display)

                    review_text = str(row.get("review_text") or row.get("review_body") or row.get("reviewText") or "").strip()
                    if review_text:
                        if rights.get("review_display") is not True or row.get("display_allowed") not in (True, "true", "True", "1"):
                            raise ValueError(f"Review text import for {source_name} requires review_display=true rights attestation")
                        review_key = str(row.get("source_review_key") or hashlib.sha256((source_name + "|" + source_key + "|" + review_text).encode()).hexdigest())
                        review = db.scalar(select(ExternalBookReview).where(
                            ExternalBookReview.tenant_id == tenant.id,
                            ExternalBookReview.source == source_name,
                            ExternalBookReview.source_review_key == review_key,
                        ))
                        if review is None:
                            review = ExternalBookReview(tenant_id=tenant.id, work_id=work.id, source=source_name,
                                source_review_key=review_key, body=review_text[:20000])
                            db.add(review)
                        review.work_id = work.id
                        try: review.rating = float(row.get("review_rating") or row.get("rating") or row.get("overall"))
                        except (TypeError, ValueError): review.rating = None
                        review.title = (row.get("review_title") or row.get("summary") or "")[:500] or None
                        review.review_date = parse_external_date(row.get("review_date"))
                        review.source_url = clean_source_url(row.get("review_url") or row.get("source_url"))
                        review.attribution = (row.get("attribution") or source_name)[:300]
                        review.data_license = (row.get("data_license") or "attested")[:160]
                        review.display_allowed = True
                        counts["reviews_imported"] = counts.get("reviews_imported", 0) + 1
                    if not dry_run and (row_number % batch_size)==0: db.commit()
            if dry_run: db.rollback()
            else: db.commit()
            return counts
    finally:
        engine.dispose()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--input",required=True);parser.add_argument("--database-url",required=True)
    parser.add_argument("--tenant",default="public");parser.add_argument("--source",default="csv")
    parser.add_argument("--dry-run",action="store_true");parser.add_argument("--batch-size",type=int,default=500)
    parser.add_argument("--rights-attestation-file", default=None)
    args=parser.parse_args();print(import_rows(args.input,args.database_url,args.tenant,args.source,args.dry_run,args.batch_size,args.rights_attestation_file))
