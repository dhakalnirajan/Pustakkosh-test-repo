from __future__ import annotations
from app.admin_system_logs import router as admin_system_logs_router

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from pathlib import Path
import json
import uuid
import hashlib
import httpx
from datetime import timedelta

import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, status, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .logging_config import configure_logging
configure_logging()
from .db import SessionLocal, get_db
from .models import (
    Activity, Author, Collection, CollectionItem, Edition, Rating, ReadingProgress,
    RefreshSession, SourceRecord, Tenant, User, Work, WorkAuthor, ReaderProfile,
    RecommendationFeedback, RecommendationImpression, UserFeatureSnapshot, AuditEvent, JITRoleGrant, MetadataImportJob, OutboxEvent,
    CommunityBookStats, ExternalBookReview, UserBookInteraction, UserBookState, UserReview, ReviewComment,
)
from .normalization import normalize_text
from .recommend import recommend_for_user
from .schemas import (
    ActivityIn, CollectionIn, CollectionItemIn, CollectionUpdateIn, EditionIn, LoginIn,
    LogoutIn, PasswordConfirmIn, ProgressIn, RatingIn, RefreshIn, RegisterIn,
    TokenOut, WorkIn, PreferencesIn, RecommendationFeedbackIn, JITGrantIn, MetadataImportJobIn, InteractionBatchIn,
    ReviewCreateIn, ReviewUpdateIn, ReviewCommentIn, ReviewModerationIn,
)
from .security import (
    ALGORITHM, create_access_token, current_user, decode_refresh_token,
    hash_password, issue_refresh_token, utcnow, verify_password, has_effective_role,
)
from .request_context import RequestContextMiddleware
from .personalization import refresh_user_features, get_user_features, collect_author_affinity
from .inference_client import rank_with_model_service, embed_query_with_model_service


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema changes are exclusively handled by the Alembic migration job.
    # This initialization is idempotent and safe across API replicas.
    with SessionLocal() as db:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == "public"))
        if tenant is None:
            db.add(Tenant(slug="public", name="Pustakosh Public Catalog"))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                if db.scalar(select(Tenant).where(Tenant.slug == "public")) is None:
                    raise
    yield


app = FastAPI(
    title="Pustakosh API",
    version="1.3.0",
    description="Metadata-first book discovery, reader collections, reading signals, and recommendations.",
    docs_url="/docs" if settings.app_env.lower() != "production" else None,
    redoc_url="/redoc" if settings.app_env.lower() != "production" else None,
    lifespan=lifespan,
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[x.strip() for x in settings.cors_origins.split(",") if x.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _feedback_prompt_rate(user_feedback_count: int, tenant_feedback_count: int) -> float:
    """Adapt feedback sampling to both reader history and tenant-wide signal volume."""
    user_count = max(0, int(user_feedback_count))
    tenant_count = max(0, int(tenant_feedback_count))

    # Collect aggressively during onboarding, then preserve a small exploration sample.
    if user_count < 5:
        user_rate = 1.0
    elif user_count < 15:
        user_rate = 0.65
    else:
        user_rate = max(0.08, 0.45 * (0.5 ** ((user_count - 15) / 80.0)))

    # Once a tenant has enough readers/signals, reduce prompts for everyone in that tenant.
    if tenant_count < 100:
        tenant_rate = 1.0
    elif tenant_count < 500:
        tenant_rate = 0.80
    elif tenant_count < 2_000:
        tenant_rate = 0.60
    elif tenant_count < 10_000:
        tenant_rate = 0.40
    elif tenant_count < 50_000:
        tenant_rate = 0.25
    else:
        tenant_rate = 0.15

    return round(min(user_rate, tenant_rate), 4)


def _write_audit(db: Session, user: User, action: str, resource_type: str, resource_id: object | None, request: Request | None = None, details: dict | None = None) -> None:
    """Write only allow-listed operational facts; never persist request bodies or secrets."""
    context = getattr(getattr(request, "state", None), "context", {}) if request else {}
    db.add(AuditEvent(tenant_id=user.tenant_id, actor_user_id=user.id, action=action,
                      resource_type=resource_type, resource_id=str(resource_id) if resource_id is not None else None,
                      request_id=str(context.get("request_id") or "")[:64] or None, details=details or {}))


def _public_tenant_id(db: Session) -> int:
    tenant_id = db.scalar(select(Tenant.id).where(Tenant.slug == "public", Tenant.is_active.is_(True), Tenant.status == "active"))
    if tenant_id is None:
        raise HTTPException(503, "Public catalog tenant is unavailable")
    return int(tenant_id)


def _tenant_work(db: Session, tenant_id: int, work_id: int) -> Work | None:
    if not tenant_id:
        raise ValueError("tenant_id is required for every work lookup")
    return db.scalar(select(Work).where(Work.id == work_id, Work.tenant_id == tenant_id))


def _book_payloads(db: Session, tenant_id: int, works: list[Work]) -> list[dict[str, Any]]:
    """Serialize a page with explicit tenant scope and bounded queries (no N+1)."""
    if not tenant_id:
        raise ValueError("tenant_id is required for book serialization")
    if not works:
        return []
    ids = [work.id for work in works]
    if any(int(work.tenant_id) != int(tenant_id) for work in works):
        raise ValueError("Cannot serialize works across tenant boundaries")
    authors_by_work: dict[int, list[str]] = {work_id: [] for work_id in ids}
    author_details_by_work: dict[int, list[dict[str, Any]]] = {work_id: [] for work_id in ids}
    for work_id, author in db.execute(
        select(WorkAuthor.work_id, Author)
        .join(Author, Author.id == WorkAuthor.author_id)
        .join(Work, Work.id == WorkAuthor.work_id)
        .where(Work.tenant_id == tenant_id, Author.tenant_id == tenant_id, WorkAuthor.work_id.in_(ids))
        .order_by(WorkAuthor.work_id, Author.name)
    ):
        authors_by_work[work_id].append(author.name)
        author_details_by_work[work_id].append({
            "name": author.name, "bio": author.bio,
            "external_book_count": author.external_book_count,
            "external_follower_count": author.external_follower_count,
        })
    editions_by_work: dict[int, list[dict[str, Any]]] = {work_id: [] for work_id in ids}
    for edition in db.scalars(
        select(Edition)
        .where(Edition.tenant_id == tenant_id, Edition.work_id.in_(ids))
        .order_by(Edition.work_id, Edition.publish_year.desc().nullslast(), Edition.id)
    ).all():
        editions_by_work[edition.work_id].append({
            "id": edition.id, "isbn10": edition.isbn10, "isbn13": edition.isbn13,
            "publisher": edition.publisher, "publish_year": edition.publish_year,
            "page_count": edition.page_count, "format": edition.format,
        })
    community_by_work: dict[int, list[dict[str, Any]]] = {work_id: [] for work_id in ids}
    for stats in db.scalars(
        select(CommunityBookStats)
        .where(CommunityBookStats.tenant_id == tenant_id,
               CommunityBookStats.work_id.in_(ids),
               CommunityBookStats.display_allowed.is_(True))
        .order_by(CommunityBookStats.ratings_count.desc(), CommunityBookStats.imported_at.desc())
    ).all():
        community_by_work[stats.work_id].append({
            "source": stats.source,
            "average_rating": stats.average_rating,
            "ratings_count": stats.ratings_count,
            "reviews_count": stats.reviews_count,
            "rating_distribution": stats.rating_distribution or {},
            "source_url": stats.source_url,
            "attribution": stats.attribution,
            "data_license": stats.data_license,
        })

    sources_by_work: dict[int, list[dict[str, Any]]] = {work_id: [] for work_id in ids}
    for source in db.scalars(
        select(SourceRecord)
        .where(SourceRecord.tenant_id == tenant_id, SourceRecord.work_id.in_(ids))
        .order_by(SourceRecord.work_id, SourceRecord.imported_at.desc())
    ).all():
        sources_by_work[source.work_id].append({
            "source": source.source,
            "source_key": source.source_key,
            "imported_at": source.imported_at.isoformat(),
        })
    result = []
    for work in works:
        result.append({
            "id": work.id,
            "title": work.title,
            "description": work.description,
            "language": work.language,
            "subjects": [x.strip() for x in (work.subjects or "").split("|") if x.strip()],
            "cover_url": work.cover_url,
            "authors": authors_by_work[work.id],
            "authors_detail": author_details_by_work[work.id],
            "editions": editions_by_work[work.id],
            "sources": sources_by_work[work.id],
            "community_sources": community_by_work[work.id],
            "community": (community_by_work[work.id][0] if community_by_work[work.id] else None),
            "created_at": work.created_at.isoformat() if work.created_at else None,
        })
    return result


def book_payload(db: Session, tenant_id: int, work: Work) -> dict[str, Any]:
    return _book_payloads(db, tenant_id, [work])[0]


def _token_response(db: Session, user: User) -> dict[str, Any]:
    refresh_token = issue_refresh_token(db, user.id, user.tenant_id)
    session_id = decode_refresh_token(refresh_token)["jti"]
    db.commit()
    return {
        "access_token": create_access_token(str(user.id), user.tenant_id, session_id=session_id),
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
    }


def _collection_payloads(db: Session, tenant_id: int, collections: list[Collection], owner_id: int | None = None) -> list[dict[str, Any]]:
    if not tenant_id:
        raise ValueError("tenant_id is required for collection serialization")
    if not collections:
        return []
    if any(int(collection.tenant_id) != int(tenant_id) for collection in collections):
        raise ValueError("Cannot serialize collections across tenant boundaries")
    ids = [collection.id for collection in collections]
    owner_ids = {collection.owner_id for collection in collections}
    counts = {
        collection_id: int(count)
        for collection_id, count in db.execute(
            select(CollectionItem.collection_id, func.count(CollectionItem.id))
            .where(CollectionItem.tenant_id == int(tenant_id), CollectionItem.collection_id.in_(ids))
            .group_by(CollectionItem.collection_id)
        )
    }
    owner_names = dict(db.execute(
        select(User.id, User.display_name).where(User.tenant_id == int(tenant_id), User.id.in_(owner_ids))
    ).all()) if owner_ids else {}
    return [
        {
            "id": collection.id,
            "name": collection.name,
            "is_public": collection.is_public,
            "items_count": counts.get(collection.id, 0),
            "owner_name": owner_names.get(collection.owner_id, "Reader"),
            "created_at": collection.created_at.isoformat() if collection.created_at else None,
            "is_owner": collection.owner_id == owner_id if owner_id is not None else False,
        }
        for collection in collections
    ]


def _collection_payload(db: Session, tenant_id: int, collection: Collection) -> dict[str, Any]:
    return _collection_payloads(db, tenant_id, [collection])[0]


@app.get("/health")
def health():
    return {"status": "ok", "service": "pustakosh-api", "version": app.version}


@app.get("/ready")
def readiness(db: Session = Depends(get_db)):
    try:
        db.execute(select(1))
    except Exception as exc:
        raise HTTPException(503, "Database not ready") from exc
    return {"status": "ready", "database": "ok"}


# Identity and session lifecycle -------------------------------------------------

@app.post("/api/v1/auth/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    if data.tenant_slug != "public":
        raise HTTPException(403, "Joining a private tenant requires an invitation")
    tenant = db.scalar(select(Tenant).where(Tenant.slug == "public", Tenant.is_active.is_(True), Tenant.status == "active"))
    if tenant is None:
        raise HTTPException(404, "Public tenant unavailable")
    user = User(
        tenant_id=tenant.id,
        email=str(data.email).lower(),
        password_hash=hash_password(data.password),
        display_name=data.display_name,
    )
    db.add(user)
    try:
        db.flush()
        payload = _token_response(db, user)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Email already registered") from exc
    return payload


@app.post("/api/v1/auth/login", response_model=TokenOut)
def login(data: LoginIn, tenant_slug: str = Query(default="public", min_length=2, max_length=80), db: Session = Depends(get_db)):
    tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug, Tenant.is_active.is_(True), Tenant.status == "active"))
    user = db.scalar(
        select(User).where(User.tenant_id == tenant.id, User.email == str(data.email).lower())
    ) if tenant else None
    # Keep the public error identical for an unknown email and a bad password.
    if user is None or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password", headers={"WWW-Authenticate": "Bearer"})
    return _token_response(db, user)


@app.post("/api/v1/auth/refresh", response_model=TokenOut)
def refresh(data: RefreshIn, db: Session = Depends(get_db)):
    try:
        payload = decode_refresh_token(data.refresh_token)
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
        tenant_id = int(payload["tenant_id"])
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        raise HTTPException(401, "Invalid or expired refresh token")
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.jti == jti,
            RefreshSession.user_id == user_id,
            RefreshSession.tenant_id == tenant_id,
            RefreshSession.revoked_at.is_(None),
            RefreshSession.expires_at > utcnow(),
        ).with_for_update()
    )
    user = db.scalar(select(User).where(User.id == user_id, User.tenant_id == tenant_id))
    tenant = db.scalar(select(Tenant).where(Tenant.id == tenant_id, Tenant.is_active.is_(True), Tenant.status == "active"))
    if session is None or user is None or not user.is_active or tenant is None:
        raise HTTPException(401, "Refresh token has expired or was already used")
    # Rotation is one transaction: the presented token is invalidated as the next is issued.
    session.revoked_at = utcnow()
    session.last_used_at = utcnow()
    db.add(session)
    new_refresh = issue_refresh_token(db, user.id, user.tenant_id)
    new_session_id = decode_refresh_token(new_refresh)["jti"]
    db.commit()
    return {
        "access_token": create_access_token(str(user.id), user.tenant_id, session_id=new_session_id),
        "refresh_token": new_refresh,
        "token_type": "bearer",
        "expires_in": settings.access_token_minutes * 60,
    }


@app.post("/api/v1/auth/logout", status_code=204)
def logout(data: LogoutIn, db: Session = Depends(get_db)):
    try:
        payload = decode_refresh_token(data.refresh_token)
        jti = str(payload["jti"])
        tenant_id = int(payload["tenant_id"])
    except (jwt.InvalidTokenError, ValueError, KeyError, TypeError):
        # Logout is idempotent. Invalid/expired tokens are already unusable.
        return None
    session = db.scalar(select(RefreshSession).where(RefreshSession.jti == jti, RefreshSession.tenant_id == tenant_id, RefreshSession.revoked_at.is_(None)))
    if session:
        session.revoked_at = utcnow()
        db.commit()
    return None


@app.get("/api/v1/auth/sessions")
def list_sessions(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(RefreshSession).where(
        RefreshSession.tenant_id == user.tenant_id, RefreshSession.user_id == user.id
    ).order_by(RefreshSession.created_at.desc()).limit(100)).all()
    now = utcnow()
    return [{"id": row.id, "created_at": row.created_at.isoformat(),
             "expires_at": row.expires_at.isoformat(), "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
             "revoked": row.revoked_at is not None, "active": row.revoked_at is None and row.expires_at > now}
            for row in rows]


@app.delete("/api/v1/auth/sessions/{session_id}", status_code=204)
def revoke_session(session_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(RefreshSession).where(
        RefreshSession.id == session_id, RefreshSession.tenant_id == user.tenant_id,
        RefreshSession.user_id == user.id
    ))
    if row is None:
        raise HTTPException(404, "Session not found")
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        db.commit()
    return None


@app.post("/api/v1/auth/logout-all", status_code=204)
def logout_all(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(RefreshSession).where(
        RefreshSession.tenant_id == user.tenant_id, RefreshSession.user_id == user.id,
        RefreshSession.revoked_at.is_(None)
    )).all()
    for row in rows:
        row.revoked_at = utcnow()
    db.commit()
    return None


def _effective_role_label(db: Session, user: User) -> str:
    for role in ("platform_admin", "tenant_admin", "catalog_editor"):
        if has_effective_role(db, user, role):
            return role
    return "reader"


@app.get("/api/v1/auth/me")
def me(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "display_name": user.display_name,
            "tenant_id": user.tenant_id, "role": user.role, "effective_role": _effective_role_label(db, user)}


@app.get("/api/v1/profiles/me")
def profile(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return {"id": user.id, "display_name": user.display_name, "email": user.email,
            "tenant_id": user.tenant_id, "role": user.role, "effective_role": _effective_role_label(db, user),
            "created_at": user.created_at.isoformat() if user.created_at else None}


@app.get("/api/v1/profiles/me/summary")
def profile_summary(db: Session = Depends(get_db), user: User = Depends(current_user)):
    ratings_count = db.scalar(select(func.count()).select_from(Rating).where(Rating.tenant_id == user.tenant_id, Rating.user_id == user.id)) or 0
    collections_count = db.scalar(select(func.count()).select_from(Collection).where(Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id)) or 0
    reading_count = db.scalar(select(func.count()).select_from(ReadingProgress).where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id)) or 0
    completed_count = db.scalar(
        select(func.count()).select_from(ReadingProgress).where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id, ReadingProgress.percent >= 100)
    ) or 0
    saved_count = db.scalar(
        select(func.count()).select_from(CollectionItem).join(Collection).where(CollectionItem.tenant_id == user.tenant_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id)
    ) or 0
    return {
        "ratings": int(ratings_count), "collections": int(collections_count),
        "reading_items": int(reading_count), "completed": int(completed_count),
        "saved_books": int(saved_count),
    }


@app.get("/api/v1/profiles/me/preferences")
def get_preferences(db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(ReaderProfile).where(ReaderProfile.tenant_id == user.tenant_id, ReaderProfile.user_id == user.id))
    return row.preferences if row else {}


@app.put("/api/v1/profiles/me/preferences")
def put_preferences(data: PreferencesIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(ReaderProfile).where(ReaderProfile.tenant_id == user.tenant_id, ReaderProfile.user_id == user.id))
    if row is None:
        row = ReaderProfile(tenant_id=user.tenant_id, user_id=user.id, preferences=data.model_dump())
        db.add(row)
    else:
        row.preferences = data.model_dump()
    db.commit()
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return row.preferences


@app.get("/api/v1/profiles/me/interests")
def profile_interests(db: Session = Depends(get_db), user: User = Depends(current_user)):
    features = get_user_features(db, user.tenant_id, user.id)
    authors = features.get("author_scores") or {}
    pref = db.scalar(select(ReaderProfile).where(ReaderProfile.tenant_id == user.tenant_id, ReaderProfile.user_id == user.id))
    recent_ids = [int(x) for x in features.get("recent_work_ids", [])]
    recent_titles = db.execute(select(Work.id, Work.title).where(Work.tenant_id == user.tenant_id, Work.id.in_(recent_ids))).all() if recent_ids else []
    return {
        "subjects": [{"label": k, "score": v} for k, v in sorted((features.get("subject_scores") or {}).items(), key=lambda x: -float(x[1]))[:12]],
        "authors": [{"label": k, "score": round(v, 4)} for k, v in sorted(authors.items(), key=lambda x: -x[1])[:8]],
        "recent_books": [{"id": wid, "title": title} for wid, title in recent_titles],
        "interaction_count": int(features.get("interaction_count", 0)),
        "preferences": pref.preferences if pref else {},
    }


@app.delete("/api/v1/auth/me", status_code=204)
def delete_account(data: PasswordConfirmIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(400, "Password confirmation failed")
    db.delete(user)
    db.commit()
    return None


# Shared bibliographic catalog --------------------------------------------------

@app.get("/api/v1/catalog/filters")
def catalog_filters(db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    languages = db.scalars(select(Work.language).where(Work.tenant_id == tenant_id, Work.language.is_not(None), Work.language != "").distinct().order_by(Work.language)).all()
    # Subject labels are stored as a pipe-separated normalized field; aggregate a bounded sample.
    subjects = db.scalars(select(Work.subjects).where(Work.tenant_id == tenant_id, Work.subjects.is_not(None)).limit(10000)).all()
    label_counts: dict[str, int] = {}
    for row in subjects:
        for label in (row or "").split("|"):
            label = label.strip()
            if label:
                label_counts[label] = label_counts.get(label, 0) + 1
    top_subjects = sorted(label_counts, key=lambda x: (-label_counts[x], x.casefold()))[:80]
    total = db.scalar(select(func.count()).select_from(Work).where(Work.tenant_id == tenant_id)) or 0
    return {"languages": languages, "subjects": top_subjects, "total_works": int(total)}


@app.get("/api/v1/catalog/works")
def list_works(
    q: str = "",
    language: str | None = None,
    subject: str | None = None,
    sort: str = Query(default="title", pattern="^(title|newest|popular)$"),
    limit: int = Query(default=24, ge=1, le=settings.catalog_page_max),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    tenant_id = _public_tenant_id(db)
    stmt = select(Work).where(Work.tenant_id == tenant_id)
    clean_q = q.strip()
    if clean_q:
        escaped = clean_q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        term = f"%{escaped}%"
        author_ids = select(WorkAuthor.work_id).join(Author).join(Work, Work.id == WorkAuthor.work_id).where(Work.tenant_id == tenant_id, Author.tenant_id == tenant_id, Author.name.ilike(term, escape="\\"))
        edition_ids = select(Edition.work_id).where(Edition.tenant_id == tenant_id, or_(Edition.isbn10 == clean_q.upper(), Edition.isbn13 == clean_q))
        stmt = stmt.where(or_(
            Work.title.ilike(term, escape="\\"),
            Work.description.ilike(term, escape="\\"),
            Work.subjects.ilike(term, escape="\\"),
            Work.id.in_(author_ids),
            Work.id.in_(edition_ids),
        ))
    if language:
        stmt = stmt.where(Work.language == language)
    if subject:
        stmt = stmt.where(Work.subjects.ilike(f"%{subject.strip()}%"))
    if sort == "newest":
        stmt = stmt.order_by(Work.created_at.desc(), Work.id.desc())
    elif sort == "popular":
        popularity = (
            select(Rating.work_id.label("work_id"), func.count(Rating.id).label("rating_count"), func.avg(Rating.value).label("mean_rating"))
            .where(Rating.tenant_id == tenant_id).group_by(Rating.work_id).subquery()
        )
        stmt = stmt.outerjoin(popularity, popularity.c.work_id == Work.id).order_by(
            func.coalesce(popularity.c.rating_count, 0).desc(), func.coalesce(popularity.c.mean_rating, 0).desc(), Work.title
        )
    else:
        stmt = stmt.order_by(Work.title, Work.id)
    rows = db.scalars(stmt.offset(offset).limit(limit)).all()
    return _book_payloads(db, tenant_id, rows)


@app.get("/api/v1/catalog/search")
def search_catalog(
    q: str = "", language: str | None = None, subject: str | None = None,
    mode: str = Query(default="lexical", pattern="^(exact|lexical|semantic|hybrid)$"),
    sort: str = Query(default="title", pattern="^(title|newest|popular)$"),
    limit: int = Query(default=24, ge=1, le=settings.catalog_page_max),
    offset: int = Query(default=0, ge=0), db: Session = Depends(get_db),
):
    """Tenant-scoped catalog search. Hybrid uses reciprocal-rank fusion (RRF)."""
    tenant_id = _public_tenant_id(db)
    clean_q = q.strip()[:2000]
    base = select(Work).where(Work.tenant_id == tenant_id)
    if language:
        base = base.where(Work.language == language)
    if subject:
        base = base.where(Work.subjects.ilike(f"%{subject.strip()}%"))

    if not clean_q:
        stmt = base
        if sort == "newest":
            stmt = stmt.order_by(Work.created_at.desc(), Work.id.desc())
        elif sort == "popular":
            popularity = select(Rating.work_id.label("work_id"), func.count(Rating.id).label("rating_count"), func.avg(Rating.value).label("mean_rating")).where(Rating.tenant_id == tenant_id).group_by(Rating.work_id).subquery()
            stmt = stmt.outerjoin(popularity, popularity.c.work_id == Work.id).order_by(func.coalesce(popularity.c.rating_count, 0).desc(), func.coalesce(popularity.c.mean_rating, 0).desc(), Work.title)
        else:
            stmt = stmt.order_by(Work.title, Work.id)
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = db.scalars(stmt.offset(offset).limit(limit)).all()
        return {"items": _book_payloads(db, tenant_id, rows), "total": int(total), "limit": limit, "offset": offset, "mode": "browse"}

    escaped = clean_q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    term = f"%{escaped}%"
    author_ids = select(WorkAuthor.work_id).join(Author).join(Work, Work.id == WorkAuthor.work_id).where(Work.tenant_id == tenant_id, Author.tenant_id == tenant_id, Author.name.ilike(term, escape="\\"))
    edition_ids = select(Edition.work_id).where(Edition.tenant_id == tenant_id, or_(Edition.isbn10 == clean_q.upper(), Edition.isbn13 == clean_q))

    # Exact identifier/title matches are deterministic and do not need embeddings.
    if mode == "exact":
        exact_stmt = base.where(or_(Work.title.ilike(clean_q, escape="\\"), Work.id.in_(edition_ids)))
        rows = db.scalars(exact_stmt.order_by(Work.title, Work.id).limit(500)).all()
        total = len(rows)
        return {"items": _book_payloads(db, tenant_id, rows[offset:offset+limit]), "total": total, "limit": limit, "offset": offset, "mode": "exact"}

    lexical_ids: list[int] = []
    lexical_rank: dict[int, int] = {}
    lexical_stmt = base.where(or_(
        Work.title.ilike(term, escape="\\"), Work.description.ilike(term, escape="\\"),
        Work.subjects.ilike(term, escape="\\"), Work.id.in_(author_ids), Work.id.in_(edition_ids),
    ))
    if db.bind.dialect.name == "postgresql":
        lexical_stmt = base.where(or_(
            text("works.search_tsv @@ websearch_to_tsquery('simple', :search_query)"),
            Work.title.ilike(term, escape="\\"), Work.id.in_(author_ids), Work.id.in_(edition_ids),
        )).params(search_query=clean_q)
        lexical_stmt = lexical_stmt.order_by(text("ts_rank_cd(works.search_tsv, websearch_to_tsquery('simple', :search_query)) DESC"), Work.title, Work.id).params(search_query=clean_q)
    else:
        lexical_stmt = lexical_stmt.order_by(Work.title, Work.id)
    lexical_ids = list(db.scalars(lexical_stmt.limit(100)).all())
    lexical_ids = [w.id for w in lexical_ids]
    lexical_rank = {work_id: rank for rank, work_id in enumerate(lexical_ids, start=1)}

    semantic_rank: dict[int, int] = {}
    semantic_available = False
    if mode in {"semantic", "hybrid"}:
        if db.bind.dialect.name != "postgresql":
            raise HTTPException(503, "Semantic search requires PostgreSQL with pgvector enabled")
        embedded = embed_query_with_model_service(query=clean_q)
        if embedded is None:
            raise HTTPException(503, "Query embedding service is unavailable or returned an incompatible model vector")
        dimension = embedded["dimension"]
        vector_text = "[" + ",".join(f"{x:.8g}" for x in embedded["embedding"]) + "]"
        # The dimension is selected from a strict allowlist, never interpolated from client input.
        vector_type = "vector(384)" if dimension == 384 else "vector(768)"
        semantic_sql = text(f"""SELECT w.id FROM works w
            JOIN book_embeddings e ON e.work_id=w.id AND e.tenant_id=w.tenant_id
            WHERE w.tenant_id=:tenant AND e.tenant_id=:tenant AND e.model_id=:model AND e.dimension=:dimension
              AND (:language IS NULL OR w.language=:language)
              AND (:subject IS NULL OR w.subjects ILIKE :subject_pattern)
            ORDER BY (e.embedding::{vector_type}) <=> CAST(:query_vector AS {vector_type})
            LIMIT 100""")
        semantic_ids = list(db.execute(semantic_sql, {
            "tenant": tenant_id, "model": embedded["model_id"], "dimension": dimension,
            "language": language, "subject": subject,
            "subject_pattern": f"%{subject.strip()}%" if subject else None,
            "query_vector": vector_text,
        }).scalars())
        semantic_rank = {int(work_id): rank for rank, work_id in enumerate(semantic_ids, start=1)}
        semantic_available = True

    if mode == "lexical":
        ordered_ids = lexical_ids
    elif mode == "semantic":
        ordered_ids = list(semantic_rank)
    else:
        # Reciprocal Rank Fusion: rank-only, robust to incompatible score scales.
        all_ids = set(lexical_rank) | set(semantic_rank)
        ordered_ids = sorted(all_ids, key=lambda wid: (
            (1.0 / (60 + lexical_rank[wid]) if wid in lexical_rank else 0.0) +
            (1.0 / (60 + semantic_rank[wid]) if wid in semantic_rank else 0.0),
            -wid,
        ), reverse=True)
    total = len(ordered_ids)
    page_ids = ordered_ids[offset:offset+limit]
    if not page_ids:
        rows = []
    else:
        found = db.scalars(base.where(Work.id.in_(page_ids))).all()
        by_id = {row.id: row for row in found}
        rows = [by_id[wid] for wid in page_ids if wid in by_id]
    return {"items": _book_payloads(db, tenant_id, rows), "total": total, "limit": limit,
            "offset": offset, "mode": mode, "semantic_available": semantic_available}


@app.get("/api/v1/catalog/works/{work_id}")
def get_work(work_id: int, db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    work = _tenant_work(db, tenant_id, work_id)
    if work is None:
        raise HTTPException(404, "Work not found")
    return book_payload(db, tenant_id, work)


@app.post("/api/v1/catalog/works", status_code=201)
def create_work(data: WorkIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "catalog_editor", "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Catalog editor role required")
    normalized = normalize_text(data.title)
    candidates = db.scalars(select(Work).where(Work.tenant_id == user.tenant_id, Work.normalized_title == normalized).limit(10)).all()
    editions = list(data.editions)
    if data.isbn10 or data.isbn13 or data.publisher or data.publish_year:
        from .schemas import EditionIn
        editions.append(EditionIn(isbn10=data.isbn10, isbn13=data.isbn13, publisher=data.publisher, publish_year=data.publish_year))
    isbn_values = []
    for edition in editions:
        if edition.isbn10:
            isbn_values.append(Edition.isbn10 == edition.isbn10.upper())
        if edition.isbn13:
            isbn_values.append(Edition.isbn13 == edition.isbn13)
    if isbn_values:
        isbn_matches = db.scalars(select(Edition).where(Edition.tenant_id == user.tenant_id, or_(*isbn_values))).all()
        candidates.extend(_tenant_work(db, user.tenant_id, edition.work_id) for edition in isbn_matches)
    candidates = list({work.id: work for work in candidates if work is not None}.values())
    if candidates:
        raise HTTPException(409, {"message": "Possible duplicate work or ISBN; review existing records", "candidate_ids": [w.id for w in candidates]})
    cover_url = str(data.cover_url) if data.cover_url else None
    work = Work(
        tenant_id=user.tenant_id, title=data.title, normalized_title=normalized,
        description=data.description, language=(data.language or "").strip() or None,
        cover_url=cover_url,
        subjects="|".join(dict.fromkeys(x.strip() for x in data.subjects if x.strip())),
    )
    db.add(work)
    db.flush()
    authors = list(data.authors)
    if data.author:
        authors.append(data.author)
    for author_name in dict.fromkeys(x.strip() for x in authors if x and x.strip()):
        author = db.scalar(select(Author).where(Author.tenant_id == user.tenant_id, func.lower(Author.name) == author_name.lower()))
        if author is None:
            author = Author(tenant_id=user.tenant_id, name=author_name)
            db.add(author)
            db.flush()
        db.add(WorkAuthor(work_id=work.id, author_id=author.id))
    for edition in editions:
        db.add(Edition(tenant_id=user.tenant_id, work_id=work.id, **edition.model_dump()))
    try:
        db.flush()
        _write_audit(db, user, "catalog.work.create", "work", work.id, request, {"edition_count": len(editions), "author_count": len(authors)})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An edition with one of these ISBNs already exists") from exc
    db.refresh(work)
    return book_payload(db, user.tenant_id, work)


@app.post("/api/v1/catalog/works/{work_id}/editions", status_code=201)
def add_edition(work_id: int, data: EditionIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "catalog_editor", "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Catalog editor role required")
    work = _tenant_work(db, user.tenant_id, work_id)
    if work is None:
        raise HTTPException(404, "Work not found")
    conditions = []
    if data.isbn10: conditions.append(Edition.isbn10 == data.isbn10)
    if data.isbn13: conditions.append(Edition.isbn13 == data.isbn13)
    if conditions and db.scalar(select(Edition).where(Edition.tenant_id == user.tenant_id, or_(*conditions))):
        raise HTTPException(409, "An edition with this ISBN already exists")
    edition = Edition(tenant_id=user.tenant_id, work_id=work.id, **data.model_dump())
    db.add(edition)
    try:
        db.flush()
        _write_audit(db, user, "catalog.edition.create", "work", work.id, request)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "An edition with this ISBN already exists") from exc
    return book_payload(db, user.tenant_id, work)


@app.get("/api/v1/profiles/me/saved-ids")
def saved_work_ids(db: Session = Depends(get_db), user: User = Depends(current_user)):
    ids = db.scalars(select(CollectionItem.work_id).join(Collection).where(CollectionItem.tenant_id == user.tenant_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id).distinct()).all()
    return [int(work_id) for work_id in ids]

@app.get("/api/v1/library/overview")
def library_overview(
    limit: int = Query(default=60, ge=1, le=120),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    """Return a bounded, tenant-scoped view of the signed-in reader's personal shelves."""
    rows = db.execute(
        select(CollectionItem, Collection, Work)
        .join(Collection, Collection.id == CollectionItem.collection_id)
        .join(Work, Work.id == CollectionItem.work_id)
        .where(
            CollectionItem.tenant_id == user.tenant_id,
            Collection.tenant_id == user.tenant_id,
            Collection.owner_id == user.id,
            Work.tenant_id == user.tenant_id,
        )
        .order_by(Collection.created_at.desc(), CollectionItem.position, CollectionItem.id)
        .limit(limit)
    ).all()
    unique_works: dict[int, Work] = {}
    for _item, _collection, work in rows:
        unique_works[work.id] = work
    serialized = _book_payloads(db, user.tenant_id, list(unique_works.values()))
    books_by_id = {item["id"]: item for item in serialized}
    work_ids = list(unique_works)
    progress_by_work = {
        int(work_id): {"percent": float(percent), "locator": locator, "updated_at": updated.isoformat() if updated else None}
        for work_id, percent, locator, updated in db.execute(
            select(ReadingProgress.work_id, ReadingProgress.percent, ReadingProgress.locator, ReadingProgress.updated_at)
            .where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id,
                   ReadingProgress.work_id.in_(work_ids))
        )
    } if work_ids else {}
    ratings_by_work = {
        int(work_id): float(value)
        for work_id, value in db.execute(
            select(Rating.work_id, Rating.value)
            .where(Rating.tenant_id == user.tenant_id, Rating.user_id == user.id, Rating.work_id.in_(work_ids))
        )
    } if work_ids else {}
    items = []
    for item, collection, work in rows:
        items.append({
            "collection_id": collection.id,
            "collection_name": collection.name,
            "position": item.position,
            "book": books_by_id[work.id],
            "progress": progress_by_work.get(work.id),
            "personal_rating": ratings_by_work.get(work.id),
        })
    owned_collections = db.scalars(
        select(Collection).where(Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id)
        .order_by(Collection.created_at.desc(), Collection.id.desc())
    ).all()
    return {
        "items": items,
        "collections": _collection_payloads(db, user.tenant_id, owned_collections, user.id),
        "total_items_returned": len(items),
        "limit": limit,
    }


# Public community collections are readable without an account. Mutation always
# remains owner-authenticated through the /collections routes below.
@app.get("/api/v1/public/collections")
def public_collections(
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    tenant_id = _public_tenant_id(db)
    rows = db.scalars(
        select(Collection)
        .where(Collection.tenant_id == tenant_id, Collection.is_public.is_(True))
        .order_by(Collection.created_at.desc(), Collection.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return _collection_payloads(db, tenant_id, rows)


@app.get("/api/v1/public/collections/{collection_id}/items")
def public_collection_items(collection_id: int, db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    collection = db.scalar(select(Collection).where(Collection.id == collection_id, Collection.tenant_id == tenant_id, Collection.is_public.is_(True)))
    if collection is None:
        raise HTTPException(404, "Public collection not found")
    works = db.scalars(
        select(Work).join(CollectionItem, CollectionItem.work_id == Work.id)
        .where(CollectionItem.tenant_id == tenant_id, CollectionItem.collection_id == collection.id, Work.tenant_id == tenant_id)
        .order_by(CollectionItem.position, CollectionItem.id)
    ).all()
    return _book_payloads(db, tenant_id, works)


# Collections -------------------------------------------------------------------

@app.post("/api/v1/collections", status_code=201)
def create_collection(data: CollectionIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = Collection(owner_id=user.id, tenant_id=user.tenant_id, name=data.name, is_public=data.is_public)
    db.add(collection)
    db.commit()
    db.refresh(collection)
    payload = _collection_payload(db, user.tenant_id, collection)
    payload["is_owner"] = True
    return payload


@app.get("/api/v1/collections")
def list_collections(include_public: bool = False, db: Session = Depends(get_db), user: User = Depends(current_user)):
    stmt = select(Collection).where(Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id)
    if include_public:
        stmt = select(Collection).where(Collection.tenant_id == user.tenant_id, or_(Collection.owner_id == user.id, Collection.is_public.is_(True)))
    rows = db.scalars(stmt.order_by(Collection.created_at.desc(), Collection.id.desc())).all()
    return _collection_payloads(db, user.tenant_id, rows, owner_id=user.id)


@app.get("/api/v1/collections/{collection_id}")
def get_collection(collection_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(
        Collection.id == collection_id, Collection.tenant_id == user.tenant_id,
        or_(Collection.owner_id == user.id, Collection.is_public.is_(True)),
    ))
    if collection is None:
        raise HTTPException(404, "Collection not found")
    payload = _collection_payload(db, user.tenant_id, collection)
    payload["is_owner"] = collection.owner_id == user.id
    return payload


@app.patch("/api/v1/collections/{collection_id}")
def update_collection(collection_id: int, data: CollectionUpdateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(Collection.id == collection_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id))
    if collection is None:
        raise HTTPException(404, "Collection not found")
    for key, value in data.model_dump(exclude_unset=True).items():
        setattr(collection, key, value)
    db.commit()
    db.refresh(collection)
    payload = _collection_payload(db, user.tenant_id, collection)
    payload["is_owner"] = True
    return payload


@app.delete("/api/v1/collections/{collection_id}", status_code=204)
def delete_collection(collection_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(Collection.id == collection_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id))
    if collection is None:
        raise HTTPException(404, "Collection not found")
    db.delete(collection)
    db.commit()
    return None


@app.post("/api/v1/collections/{collection_id}/items", status_code=201)
def add_collection_item(collection_id: int, data: CollectionItemIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(Collection.id == collection_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id))
    work = _tenant_work(db, user.tenant_id, data.work_id)
    if collection is None:
        raise HTTPException(404, "Collection not found")
    if work is None:
        raise HTTPException(404, "Work not found")
    exists = db.scalar(select(CollectionItem).where(CollectionItem.tenant_id == user.tenant_id, CollectionItem.collection_id == collection.id, CollectionItem.work_id == work.id))
    if exists:
        return {"saved": True, "already_saved": True}
    db.add(CollectionItem(tenant_id=user.tenant_id, collection_id=collection.id, work_id=work.id))
    db.add(Activity(tenant_id=user.tenant_id, user_id=user.id, work_id=work.id, event_type="save"))
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work.id,
                               interaction_type="collection_add", payload={"collection_id": collection.id}))
    refresh_user_features(db, user.tenant_id, user.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"saved": True, "already_saved": True}
    return {"saved": True, "already_saved": False}


@app.delete("/api/v1/collections/{collection_id}/items/{work_id}")
def remove_collection_item(collection_id: int, work_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(Collection.id == collection_id, Collection.tenant_id == user.tenant_id, Collection.owner_id == user.id))
    if collection is None:
        raise HTTPException(404, "Collection not found")
    item = db.scalar(select(CollectionItem).where(CollectionItem.tenant_id == user.tenant_id, CollectionItem.collection_id == collection.id, CollectionItem.work_id == work_id))
    if item:
        db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id,
                                   interaction_type="collection_remove", payload={"collection_id": collection.id}))
        db.delete(item)
        db.commit()
    return {"removed": True}


@app.get("/api/v1/collections/{collection_id}/items")
def collection_items(collection_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    collection = db.scalar(select(Collection).where(
        Collection.id == collection_id, Collection.tenant_id == user.tenant_id,
        or_(Collection.owner_id == user.id, Collection.is_public.is_(True)),
    ))
    if collection is None:
        raise HTTPException(404, "Collection not found")
    works = db.scalars(
        select(Work).join(CollectionItem, CollectionItem.work_id == Work.id)
        .where(CollectionItem.tenant_id == user.tenant_id, CollectionItem.collection_id == collection.id, Work.tenant_id == user.tenant_id)
        .order_by(CollectionItem.position, CollectionItem.id)
    ).all()
    return _book_payloads(db, user.tenant_id, works)


# Unified interaction stream ----------------------------------------------------

_STATEFUL_INTERACTIONS = {
    "like", "unlike", "dislike", "undislike", "rating", "rating_clear",
    "wishlist_add", "wishlist_remove", "tbr_add", "tbr_remove",
    "reading_start", "reading_progress", "reading_finish", "dnf",
}


def _get_or_create_book_state(db: Session, user: User, work_id: int) -> UserBookState:
    row = db.scalar(select(UserBookState).where(
        UserBookState.tenant_id == user.tenant_id,
        UserBookState.user_id == user.id,
        UserBookState.work_id == work_id,
    ))
    if row is None:
        row = UserBookState(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id)
        db.add(row)
        db.flush()
    return row


def _apply_interaction_state(state: UserBookState, event) -> None:
    kind = event.interaction_type
    if kind == "like": state.is_liked, state.is_disliked = True, False
    elif kind == "unlike": state.is_liked = False
    elif kind == "dislike": state.is_disliked, state.is_liked = True, False
    elif kind == "undislike": state.is_disliked = False
    elif kind == "rating": state.rating = event.value
    elif kind == "rating_clear": state.rating = None
    elif kind == "wishlist_add": state.in_wishlist = True
    elif kind == "wishlist_remove": state.in_wishlist = False
    elif kind == "tbr_add": state.in_tbr = True
    elif kind == "tbr_remove": state.in_tbr = False
    elif kind == "reading_start": state.reading_status = "reading"
    elif kind == "reading_progress":
        if (getattr(event, "payload", None) or {}).get("action") == "progress_reset":
            state.progress, state.reading_status = 0.0, "none"
        else:
            state.progress, state.reading_status = float(event.value or 0), "reading"
    elif kind == "reading_finish": state.reading_status, state.progress = "finished", 100.0
    elif kind == "dnf": state.reading_status = "dnf"


@app.post("/api/v1/feedback/events", status_code=202)
def write_interaction_events(data: InteractionBatchIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Batch write reader signals; user/tenant identity is always taken from JWT."""
    accepted, duplicates = [], 0
    for event in data.events:
        if _tenant_work(db, user.tenant_id, event.work_id) is None:
            raise HTTPException(404, f"Work {event.work_id} not found")
        if event.interaction_type in {"collection_add", "collection_remove", "collection_reorder"}:
            raise HTTPException(400, "Collection membership must be changed through the collections API")
        if event.interaction_type in {"rec_feedback_pos", "rec_feedback_neg", "rec_dismiss"}:
            if not event.request_id:
                raise HTTPException(422, "Recommendation events require request_id")
            impression = db.scalar(select(RecommendationImpression.id).where(
                RecommendationImpression.tenant_id == user.tenant_id,
                RecommendationImpression.user_id == user.id,
                RecommendationImpression.work_id == event.work_id,
                RecommendationImpression.request_id == event.request_id,
                RecommendationImpression.created_at >= _utcnow() - timedelta(days=30),
            ))
            if impression is None:
                raise HTTPException(404, "Matching recommendation impression not found")
        if event.idempotency_key:
            prior = db.scalar(select(UserBookInteraction.id).where(
                UserBookInteraction.tenant_id == user.tenant_id,
                UserBookInteraction.user_id == user.id,
                UserBookInteraction.idempotency_key == event.idempotency_key,
            ))
            if prior:
                duplicates += 1
                continue
        row = UserBookInteraction(
            tenant_id=user.tenant_id, user_id=user.id, work_id=event.work_id,
            interaction_type=event.interaction_type, value=event.value, payload=event.payload,
            request_id=event.request_id, session_id=event.session_id, surface=event.surface,
            idempotency_key=event.idempotency_key,
        )
        db.add(row)
        db.flush()
        accepted.append(row.id)
        if event.interaction_type in _STATEFUL_INTERACTIONS:
            _apply_interaction_state(_get_or_create_book_state(db, user, event.work_id), event)
        if event.interaction_type in {"rec_feedback_pos", "rec_feedback_neg"}:
            db.add(RecommendationFeedback(
                tenant_id=user.tenant_id, user_id=user.id, work_id=event.work_id,
                request_id=event.request_id, value=1 if event.interaction_type == "rec_feedback_pos" else -1,
                reason=str(event.payload.get("reason", ""))[:80] or None,
            ))
    if accepted:
        refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return {"accepted": len(accepted), "duplicates": duplicates, "event_ids": accepted}


@app.get("/api/v1/catalog/works/{work_id}/state")
def get_user_book_state(work_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(UserBookState).where(
        UserBookState.tenant_id == user.tenant_id,
        UserBookState.user_id == user.id,
        UserBookState.work_id == work_id,
    ))
    if row is None:
        return {"work_id": work_id, "is_liked": False, "is_disliked": False, "rating": None,
                "in_wishlist": False, "in_tbr": False, "reading_status": "none", "progress": 0.0}
    return {"work_id": work_id, "is_liked": row.is_liked, "is_disliked": row.is_disliked,
            "rating": row.rating, "in_wishlist": row.in_wishlist, "in_tbr": row.in_tbr,
            "reading_status": row.reading_status, "progress": row.progress,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None}


# Reader signals ----------------------------------------------------------------

@app.post("/api/v1/reading/{work_id}/progress")
def update_progress(work_id: int, data: ProgressIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(ReadingProgress).where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id, ReadingProgress.work_id == work_id))
    if row is None:
        row = ReadingProgress(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id)
        db.add(row)
    row.locator = data.locator
    row.percent = data.percent
    event_type = "finish_reading" if data.percent >= 100 else "start_reading" if data.percent > 0 else "view"
    db.add(Activity(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id, event_type=event_type))
    interaction_type = "reading_finish" if data.percent >= 100 else "reading_progress" if data.percent > 0 else "reading_start"
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id,
                               interaction_type=interaction_type, value=float(data.percent), payload={"locator_present": bool(data.locator)}))
    state_event = type("ProgressEvent", (), {"interaction_type": interaction_type, "value": data.percent})()
    _apply_interaction_state(_get_or_create_book_state(db, user, work_id), state_event)
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return {"work_id": work_id, "percent": row.percent, "locator": row.locator, "updated_at": row.updated_at.isoformat() if row.updated_at else None}


@app.get("/api/v1/reading/progress")
def reading_progress(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(ReadingProgress).where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id).order_by(ReadingProgress.updated_at.desc())).all()
    works_by_id = {work.id: work for work in db.scalars(select(Work).where(Work.tenant_id == user.tenant_id, Work.id.in_([row.work_id for row in rows]))).all()} if rows else {}
    visible_works = [works_by_id[row.work_id] for row in rows if row.work_id in works_by_id]
    payloads = {item["id"]: item for item in _book_payloads(db, user.tenant_id, visible_works)}
    return [
        {"work": payloads[row.work_id], "percent": row.percent, "locator": row.locator, "updated_at": row.updated_at.isoformat()}
        for row in rows if row.work_id in payloads
    ]


@app.delete("/api/v1/reading/{work_id}/progress", status_code=204)
def delete_progress(work_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(ReadingProgress).where(ReadingProgress.tenant_id == user.tenant_id, ReadingProgress.user_id == user.id, ReadingProgress.work_id == work_id))
    state = db.scalar(select(UserBookState).where(UserBookState.tenant_id == user.tenant_id, UserBookState.user_id == user.id, UserBookState.work_id == work_id))
    if row:
        db.delete(row)
    reset_event = type("ProgressResetEvent", (), {
        "interaction_type": "reading_progress", "value": 0.0, "payload": {"action": "progress_reset"}
    })()
    if state:
        _apply_interaction_state(state, reset_event)
    # A zero-valued progress event with an explicit reset action records the
    # clear without deleting historical interaction events.
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id,
                               interaction_type="reading_progress", value=0.0,
                               payload={"action": "progress_reset"}))
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return None


@app.post("/api/v1/ratings")
def rate_work(data: RatingIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, data.work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(Rating).where(Rating.tenant_id == user.tenant_id, Rating.user_id == user.id, Rating.work_id == data.work_id))
    if row is None:
        row = Rating(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id)
        db.add(row)
    row.value = data.value
    db.add(Activity(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id, event_type="rate"))
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                               interaction_type="rating", value=float(data.value), payload={}))
    _apply_interaction_state(_get_or_create_book_state(db, user, data.work_id), type("RatingEvent", (), {"interaction_type": "rating", "value": data.value})())
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return {"saved": True, "work_id": data.work_id, "value": row.value}


@app.get("/api/v1/ratings/me")
def my_ratings(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(Rating).where(Rating.tenant_id == user.tenant_id, Rating.user_id == user.id).order_by(Rating.updated_at.desc())).all()
    return [{"work_id": row.work_id, "value": row.value, "updated_at": row.updated_at.isoformat()} for row in rows]


@app.delete("/api/v1/ratings/{work_id}", status_code=204)
def delete_rating(work_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(Rating).where(Rating.tenant_id == user.tenant_id, Rating.user_id == user.id, Rating.work_id == work_id))
    state = db.scalar(select(UserBookState).where(UserBookState.tenant_id == user.tenant_id, UserBookState.user_id == user.id, UserBookState.work_id == work_id))
    if row:
        db.delete(row)
    if state:
        state.rating = None
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id,
                               interaction_type="rating_clear", payload={}))
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return None


@app.post("/api/v1/activities", status_code=202)
def track_activity(data: ActivityIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, data.work_id) is None:
        raise HTTPException(404, "Work not found")
    db.add(Activity(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id, event_type=data.event_type, dwell_seconds=data.dwell_seconds))
    mapped = {"view": "click", "dismiss": "rec_dismiss", "save": "save", "rate": "rating", "start_reading": "reading_start", "finish_reading": "reading_finish"}.get(data.event_type, data.event_type)
    from .schemas import INTERACTION_TYPES
    if mapped not in INTERACTION_TYPES or mapped in {"rating", "rating_clear", "reading_progress", "rec_feedback_pos", "rec_feedback_neg", "collection_add", "collection_remove", "collection_reorder"}:
        raise HTTPException(422, "Unsupported legacy activity event type")
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                               interaction_type=mapped, value=float(data.dwell_seconds) if data.dwell_seconds else None,
                               payload={"legacy_activity_type": data.event_type}))
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    return {"accepted": True}


@app.get("/api/v1/activities/me")
def my_activity(limit: int = Query(default=30, ge=1, le=100), db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(Activity).where(Activity.tenant_id == user.tenant_id, Activity.user_id == user.id).order_by(Activity.created_at.desc()).limit(limit)).all()
    work_ids = {row.work_id for row in rows}
    titles = {work.id: work.title for work in db.scalars(select(Work).where(Work.tenant_id == user.tenant_id, Work.id.in_(work_ids))).all()} if work_ids else {}
    return [
        {
            "id": row.id,
            "work": {"id": row.work_id, "title": titles[row.work_id]} if row.work_id in titles else None,
            "event_type": row.event_type,
            "dwell_seconds": row.dwell_seconds,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]


# Just-in-time privilege management -------------------------------------------

@app.post("/api/v1/admin/jit-grants", status_code=201)
def create_jit_grant(data: JITGrantIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Granting authority itself is not delegable through a temporary role.
    if user.role not in {"tenant_admin", "platform_admin"}:
        raise HTTPException(403, "A permanent tenant administrator role is required")
    target = db.scalar(select(User).where(User.id == data.user_id, User.tenant_id == user.tenant_id, User.is_active.is_(True)))
    if target is None:
        raise HTTPException(404, "Target user not found in this tenant")
    expires = utcnow() + timedelta(minutes=data.duration_minutes)
    grant = JITRoleGrant(tenant_id=user.tenant_id, user_id=target.id, role=data.role,
                         granted_by_user_id=user.id, reason=data.reason, expires_at=expires)
    db.add(grant)
    db.flush()
    _write_audit(db, user, "security.jit_grant.create", "jit_role_grant", grant.id,
                 request, {"target_user_id": target.id, "role": data.role, "duration_minutes": data.duration_minutes})
    db.commit()
    return {"id": grant.id, "user_id": grant.user_id, "role": grant.role,
            "reason": grant.reason, "granted_at": grant.granted_at.isoformat(), "expires_at": grant.expires_at.isoformat()}


@app.get("/api/v1/admin/jit-grants")
def list_jit_grants(db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    rows = db.scalars(select(JITRoleGrant).where(JITRoleGrant.tenant_id == user.tenant_id)
                      .order_by(JITRoleGrant.granted_at.desc())
                      .limit(200)).all()
    return [{"id": r.id, "user_id": r.user_id, "role": r.role, "reason": r.reason,
             "granted_by_user_id": r.granted_by_user_id, "granted_at": r.granted_at.isoformat(),
             "expires_at": r.expires_at.isoformat(), "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None}
            for r in rows]


@app.delete("/api/v1/admin/jit-grants/{grant_id}", status_code=204)
def revoke_jit_grant(grant_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if user.role not in {"tenant_admin", "platform_admin"}:
        raise HTTPException(403, "A permanent tenant administrator role is required")
    grant = db.scalar(select(JITRoleGrant).where(JITRoleGrant.id == grant_id, JITRoleGrant.tenant_id == user.tenant_id))
    if grant is None:
        raise HTTPException(404, "JIT grant not found")
    if grant.revoked_at is None:
        grant.revoked_at = utcnow()
        _write_audit(db, user, "security.jit_grant.revoke", "jit_role_grant", grant.id, request,
                     {"target_user_id": grant.user_id, "role": grant.role})
        db.commit()
    return None


# Tenant-scoped administrative audit trail ------------------------------------

@app.get("/api/v1/admin/tenant")
def tenant_registry_entry(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    tenant = db.scalar(select(Tenant).where(Tenant.id == user.tenant_id))
    if tenant is None:
        raise HTTPException(404, "Tenant not found")
    return {"id": tenant.id, "slug": tenant.slug, "name": tenant.name,
            "status": tenant.status, "subscription_tier": tenant.subscription_tier,
            "created_at": tenant.created_at.isoformat() if tenant.created_at else None}


@app.get("/api/v1/admin/audit")
def admin_audit(limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0),
                db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    rows = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == user.tenant_id)
                      .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
                      .offset(offset).limit(limit)).all()
    return [{"id": row.id, "actor_user_id": row.actor_user_id, "action": row.action,
             "resource_type": row.resource_type, "resource_id": row.resource_id,
             "request_id": row.request_id, "details": row.details, "created_at": row.created_at.isoformat()}
            for row in rows]


@app.post("/api/v1/admin/import-jobs", status_code=202)
def create_metadata_import_job(data: MetadataImportJobIn, request: Request,
                               db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "catalog_editor", "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Catalog editor role required")
    tenant = db.scalar(select(Tenant).where(Tenant.id == user.tenant_id, Tenant.status == "active", Tenant.is_active.is_(True)))
    if tenant is None:
        raise HTTPException(403, "Tenant is unavailable")
    required_prefix = f"tenants/{tenant.slug}/imports/"
    if not data.s3_key.startswith(required_prefix):
        raise HTTPException(403, "Import objects must be inside this tenant's assigned S3 prefix")
    if not settings.sqs_metadata_import_queue_url or not settings.metadata_import_bucket:
        raise HTTPException(503, "Asynchronous metadata import queue is not configured")
    job = MetadataImportJob(tenant_id=user.tenant_id, requested_by_user_id=user.id,
                            s3_key=data.s3_key, source=data.source, status="queued")
    db.add(job)
    try:
        db.flush()
        _write_audit(db, user, "metadata_import.queued", "metadata_import_job", job.id, request,
                     {"source": data.source})
        # The job and outbox row are committed atomically. A separate dispatcher
        # publishes the SQS message and can recover stale claims after crashes.
        db.add(OutboxEvent(tenant_id=user.tenant_id, event_type="metadata_import.requested",
                           aggregate_type="metadata_import_job", aggregate_id=str(job.id),
                           payload={"job_id": int(job.id), "tenant_id": int(user.tenant_id)}, status="pending"))
        db.commit()
        return {"id": job.id, "status": "queued", "source": data.source,
                "created_at": job.created_at.isoformat(), "dispatch": "outbox_pending"}
    except Exception as exc:
        db.rollback()
        raise HTTPException(503, "Could not persist metadata import job and dispatch event") from exc


@app.post("/api/v1/admin/import-jobs/{job_id}/retry", status_code=202)
def retry_metadata_import_job(job_id: int, request: Request,
                              db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "catalog_editor", "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Catalog editor role required")
    job = db.scalar(select(MetadataImportJob).where(
        MetadataImportJob.id == job_id, MetadataImportJob.tenant_id == user.tenant_id
    ))
    if job is None:
        raise HTTPException(404, "Import job not found")
    if job.status != "failed":
        raise HTTPException(409, "Only failed import jobs can be retried")
    if not settings.sqs_metadata_import_queue_url or not settings.metadata_import_bucket:
        raise HTTPException(503, "Asynchronous metadata import queue is not configured")
    job.status = "queued"
    job.error_message = None
    job.finished_at = None
    job.started_at = None
    job.processed_rows = 0
    job.result = {}
    _write_audit(db, user, "metadata_import.retry_requested", "metadata_import_job", job.id, request, {})
    db.add(OutboxEvent(tenant_id=user.tenant_id, event_type="metadata_import.requested",
                       aggregate_type="metadata_import_job", aggregate_id=str(job.id),
                       payload={"job_id": int(job.id), "tenant_id": int(user.tenant_id)}, status="pending"))
    db.commit()
    return {"id": job.id, "status": "queued", "source": job.source, "dispatch": "outbox_pending"}


@app.get("/api/v1/admin/import-jobs")
def list_metadata_import_jobs(limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0),
                              db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "catalog_editor", "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Catalog editor role required")
    jobs = db.scalars(select(MetadataImportJob).where(MetadataImportJob.tenant_id == user.tenant_id)
                      .order_by(MetadataImportJob.created_at.desc(), MetadataImportJob.id.desc())
                      .offset(offset).limit(limit)).all()
    return [{"id": x.id, "source": x.source, "status": x.status, "processed_rows": x.processed_rows,
             "result": x.result or {}, "error_message": x.error_message,
             "created_at": x.created_at.isoformat(),
             "started_at": x.started_at.isoformat() if x.started_at else None,
             "finished_at": x.finished_at.isoformat() if x.finished_at else None} for x in jobs]


# Recommendations and metadata graph ------------------------------------------

@app.get("/api/v1/recommendations")
def recommendations(request: Request, limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db), user: User = Depends(current_user)):
    request_context = getattr(request.state, "context", {})
    request_id = str(request_context.get("request_id") or uuid.uuid4())
    pref_row = db.scalar(select(ReaderProfile).where(ReaderProfile.tenant_id == user.tenant_id, ReaderProfile.user_id == user.id))
    preferences = pref_row.preferences if pref_row else {}
    features = get_user_features(db, user.tenant_id, user.id)
    candidate_pool = min(1000, max(300, limit * 25))
    ranked = recommend_for_user(db, user.id, user.tenant_id, candidate_pool, features=features, preferences=preferences)
    # Tier-2 GPU/CPU inference is optional. Failure or cold-start missing artifacts fall back to Tier-1.
    candidates = []
    if ranked:
        work_ids = [int(item["work_id"]) for item in ranked]
        work_rows = db.scalars(select(Work).where(Work.tenant_id == user.tenant_id, Work.id.in_(work_ids))).all()
        work_author_rows = db.execute(
            select(WorkAuthor.work_id, Author.name)
            .join(Author, Author.id == WorkAuthor.author_id)
            .join(Work, Work.id == WorkAuthor.work_id)
            .where(Work.tenant_id == user.tenant_id, Author.tenant_id == user.tenant_id, Work.id.in_(work_ids))
        ).all()
        authors_by_work: dict[int, list[str]] = {}
        for work_id, author_name in work_author_rows:
            authors_by_work.setdefault(int(work_id), []).append(str(author_name))
        candidates = [{"work_id": w.id, "title": w.title, "authors": authors_by_work.get(w.id, []),
                       "subjects": [x.strip() for x in (w.subjects or "").split("|") if x.strip()],
                       "language": w.language, "description": (w.description or "")[:3000]}
                      for w in work_rows]
    model_result = rank_with_model_service(
        tenant_id=user.tenant_id, user_id=user.id, request_id=request_id,
        request_context={"tenant_id": user.tenant_id, "user_id": user.id, "request_type": "recommendation",
                         "catalog_scope": "tenant", "timestamp": request_context.get("timestamp")},
        features=features, preferences=preferences, candidates=candidates, limit=limit,
    )
    if model_result:
        score_by_id = {int(item["work_id"]): float(item.get("score", 0.0)) for item in model_result.get("items", []) if "work_id" in item}
        ranked.sort(key=lambda item: (0 if int(item["work_id"]) in score_by_id else 1, -score_by_id.get(int(item["work_id"]), 0.0)))
        for item in ranked:
            if int(item["work_id"]) in score_by_id:
                item["score"] = score_by_id[int(item["work_id"])]
                item["tier"] = model_result.get("tier", "tier-1")
    ranked = ranked[:limit]
    work_ids = [int(item["work_id"]) for item in ranked]
    works_by_id = {work.id: work for work in db.scalars(select(Work).where(Work.tenant_id == user.tenant_id, Work.id.in_(work_ids))).all()} if work_ids else {}
    ordered_works = [works_by_id[work_id] for work_id in work_ids if work_id in works_by_id]
    payload_by_id = {item["id"]: item for item in _book_payloads(db, user.tenant_id, ordered_works)}
    result = []
    feedback_window_start = _utcnow() - timedelta(days=30)
    feedback_count = int(db.scalar(
        select(func.count()).select_from(RecommendationFeedback).where(
            RecommendationFeedback.tenant_id == user.tenant_id,
            RecommendationFeedback.user_id == user.id,
            RecommendationFeedback.created_at >= feedback_window_start,
        )
    ) or 0)
    tenant_feedback_count = int(db.scalar(
        select(func.count()).select_from(RecommendationFeedback).where(
            RecommendationFeedback.tenant_id == user.tenant_id,
            RecommendationFeedback.created_at >= feedback_window_start,
        )
    ) or 0)
    # Persist exact item exposures, then prompt on at most one item per response.
    # Sampling adapts to both this reader and the tenant's aggregate feedback volume.
    prompt_rate = _feedback_prompt_rate(feedback_count, tenant_feedback_count)
    prompt_draw = int(hashlib.sha256(f"{request_id}:feedback-request".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    prompt_index = (int(hashlib.sha256(f"{request_id}:feedback-item".encode()).hexdigest()[:8], 16) % max(1, len(ranked))) if ranked and prompt_draw < prompt_rate else -1
    for rank_position, item in enumerate(ranked):
        work_id = int(item["work_id"])
        payload = payload_by_id.get(work_id)
        if payload is None:
            continue
        db.add(RecommendationImpression(tenant_id=user.tenant_id, user_id=user.id,
                                        work_id=work_id, request_id=request_id))
        db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=work_id,
                                   interaction_type="impression", request_id=request_id,
                                   surface="for_you", payload={"rank_position": rank_position + 1}))
        payload.update({"work_id": work_id, "score": item.get("score"), "reason": item.get("reason"),
                        "tier": item.get("tier", "tier-1"), "recommendation_request_id": request_id,
                        "feedback_prompt": rank_position == prompt_index, "feedback_prompt_rate": round(prompt_rate, 3)})
        result.append(payload)
    db.commit()
    return result


@app.post("/api/v1/recommendations/feedback", status_code=201)
def recommendation_feedback(data: RecommendationFeedbackIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    impression = db.scalar(select(RecommendationImpression).where(
        RecommendationImpression.tenant_id == user.tenant_id,
        RecommendationImpression.user_id == user.id,
        RecommendationImpression.work_id == data.work_id,
        RecommendationImpression.request_id == data.request_id,
        RecommendationImpression.created_at >= _utcnow() - timedelta(days=30),
    ))
    if impression is None:
        raise HTTPException(404, "This item was not recently recommended to this account")
    row = RecommendationFeedback(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                                 request_id=data.request_id, value=data.value, reason=data.reason)
    db.add(row)
    db.add(Activity(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                    event_type="recommendation_useful" if data.value > 0 else "recommendation_not_useful"))
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                               interaction_type="rec_feedback_pos" if data.value > 0 else "rec_feedback_neg",
                               request_id=data.request_id, payload={"reason": data.reason} if data.reason else {}))
    try:
        db.flush()
        refresh_user_features(db, user.tenant_id, user.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Feedback for this recommendation was already recorded")
    return {"accepted": True, "feedback_id": row.id}


@app.get("/api/v1/catalog/works/{work_id}/community")
def community_reviews(
    work_id: int,
    limit: int = Query(default=10, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    rating: int | None = Query(default=None, ge=1, le=5),
    db: Session = Depends(get_db),
):
    """Public, source-attributed review snippets; only rows with explicit display rights."""
    tenant_id = _public_tenant_id(db)
    if _tenant_work(db, tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    stats = db.scalars(select(CommunityBookStats).where(
        CommunityBookStats.tenant_id == tenant_id,
        CommunityBookStats.work_id == work_id,
        CommunityBookStats.display_allowed.is_(True),
    ).order_by(CommunityBookStats.ratings_count.desc())).all()
    query = select(ExternalBookReview).where(
        ExternalBookReview.tenant_id == tenant_id,
        ExternalBookReview.work_id == work_id,
        ExternalBookReview.display_allowed.is_(True),
    )
    if rating is not None:
        query = query.where(ExternalBookReview.rating >= rating - 0.5,
                            ExternalBookReview.rating < rating + 0.5)
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    reviews = db.scalars(query.order_by(ExternalBookReview.review_date.desc().nullslast(),
                                       ExternalBookReview.id.desc()).offset(offset).limit(limit)).all()
    return {
        "community_sources": [{
            "source": row.source, "average_rating": row.average_rating,
            "ratings_count": row.ratings_count, "reviews_count": row.reviews_count,
            "rating_distribution": row.rating_distribution or {}, "source_url": row.source_url,
            "attribution": row.attribution, "data_license": row.data_license,
        } for row in stats],
        "reviews": [{
            "id": row.id, "rating": row.rating, "title": row.title, "body": row.body,
            "review_date": row.review_date.isoformat() if row.review_date else None,
            "source": row.source, "source_url": row.source_url, "attribution": row.attribution,
        } for row in reviews],
        "total": total,
    }


# First-party reviews and comments --------------------------------------------

def _review_payload(row: UserReview, author: User) -> dict[str, Any]:
    return {
        "id": row.id, "work_id": row.work_id, "user_id": row.user_id,
        "display_name": author.display_name, "title": row.title, "body": row.body,
        "rating": row.rating, "contains_spoilers": row.contains_spoilers,
        "moderation_status": row.moderation_status,
        "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat(),
    }


@app.post("/api/v1/reviews", status_code=201)
def create_or_update_review(data: ReviewCreateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if _tenant_work(db, user.tenant_id, data.work_id) is None:
        raise HTTPException(404, "Work not found")
    row = db.scalar(select(UserReview).where(
        UserReview.tenant_id == user.tenant_id, UserReview.user_id == user.id,
        UserReview.work_id == data.work_id,
    ))
    if row is None:
        row = UserReview(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id)
        db.add(row)
    row.title, row.body = data.title, data.body
    if "rating" in data.model_fields_set:
        row.rating = data.rating
    row.contains_spoilers = data.contains_spoilers
    row.moderation_status, row.moderation_reason, row.deleted_at = "pending", None, None
    db.flush()
    db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                               interaction_type="save", payload={"source": "user_review", "review_id": row.id}))
    if "rating" in data.model_fields_set:
        rating_row = db.scalar(select(Rating).where(Rating.tenant_id == user.tenant_id,
                                                    Rating.user_id == user.id, Rating.work_id == data.work_id))
        state = _get_or_create_book_state(db, user, data.work_id)
        if data.rating is None:
            if rating_row is not None:
                db.delete(rating_row)
            state.rating = None
            db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                                       interaction_type="rating_clear", payload={"source": "user_review", "review_id": row.id}))
        else:
            if rating_row is None:
                rating_row = Rating(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id)
                db.add(rating_row)
            rating_row.value = data.rating
            state.rating = data.rating
            db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=data.work_id,
                                       interaction_type="rating", value=float(data.rating),
                                       payload={"source": "user_review", "review_id": row.id}))
    author = db.scalar(select(User).where(User.id == user.id, User.tenant_id == user.tenant_id))
    refresh_user_features(db, user.tenant_id, user.id)
    db.commit()
    db.refresh(row)
    return {**_review_payload(row, author), "message": "Review submitted for moderation"}


@app.get("/api/v1/catalog/works/{work_id}/reviews")
def list_work_reviews(work_id: int, limit: int = Query(default=20, ge=1, le=50),
                      offset: int = Query(default=0, ge=0), db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    if _tenant_work(db, tenant_id, work_id) is None:
        raise HTTPException(404, "Work not found")
    query = select(UserReview, User).join(User, User.id == UserReview.user_id).where(
        UserReview.tenant_id == tenant_id, UserReview.work_id == work_id,
        UserReview.moderation_status == "approved", UserReview.deleted_at.is_(None),
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rating_stats = db.execute(select(func.avg(UserReview.rating), func.count(UserReview.rating)).where(
        UserReview.tenant_id == tenant_id, UserReview.work_id == work_id,
        UserReview.moderation_status == "approved", UserReview.deleted_at.is_(None),
        UserReview.rating.is_not(None),
    )).one()
    rows = db.execute(query.order_by(UserReview.created_at.desc(), UserReview.id.desc()).offset(offset).limit(limit)).all()
    return {"items": [_review_payload(review, author) for review, author in rows], "total": int(total),
            "average_rating": round(float(rating_stats[0]), 2) if rating_stats[0] is not None else None,
            "rating_count": int(rating_stats[1] or 0), "limit": limit, "offset": offset}


@app.get("/api/v1/reviews/me")
def my_reviews(db: Session = Depends(get_db), user: User = Depends(current_user)):
    rows = db.scalars(select(UserReview).where(
        UserReview.tenant_id == user.tenant_id, UserReview.user_id == user.id,
        UserReview.deleted_at.is_(None),
    ).order_by(UserReview.updated_at.desc())).all()
    return [{"id": row.id, "work_id": row.work_id, "title": row.title, "body": row.body,
             "rating": row.rating, "contains_spoilers": row.contains_spoilers,
             "moderation_status": row.moderation_status, "moderation_reason": row.moderation_reason,
             "created_at": row.created_at.isoformat(), "updated_at": row.updated_at.isoformat()} for row in rows]


@app.patch("/api/v1/reviews/{review_id}")
def update_review(review_id: int, data: ReviewUpdateIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(UserReview).where(
        UserReview.id == review_id, UserReview.tenant_id == user.tenant_id,
        UserReview.user_id == user.id, UserReview.deleted_at.is_(None),
    ))
    if row is None:
        raise HTTPException(404, "Review not found")
    for field in data.model_fields_set:
        setattr(row, field, getattr(data, field))
    if "rating" in data.model_fields_set:
        rating_row = db.scalar(select(Rating).where(Rating.tenant_id == user.tenant_id,
                                                    Rating.user_id == user.id, Rating.work_id == row.work_id))
        state = _get_or_create_book_state(db, user, row.work_id)
        if data.rating is None:
            if rating_row is not None:
                db.delete(rating_row)
            state.rating = None
            db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=row.work_id,
                                       interaction_type="rating_clear", payload={"source": "user_review", "review_id": row.id}))
        else:
            if rating_row is None:
                rating_row = Rating(tenant_id=user.tenant_id, user_id=user.id, work_id=row.work_id)
                db.add(rating_row)
            rating_row.value = data.rating
            state.rating = data.rating
            db.add(UserBookInteraction(tenant_id=user.tenant_id, user_id=user.id, work_id=row.work_id,
                                       interaction_type="rating", value=float(data.rating),
                                       payload={"source": "user_review", "review_id": row.id}))
        refresh_user_features(db, user.tenant_id, user.id)
    row.moderation_status, row.moderation_reason = "pending", None
    db.commit()
    return {"id": row.id, "moderation_status": row.moderation_status, "message": "Updated review submitted for moderation"}


@app.delete("/api/v1/reviews/{review_id}", status_code=204)
def delete_review(review_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(UserReview).where(
        UserReview.id == review_id, UserReview.tenant_id == user.tenant_id,
        UserReview.user_id == user.id, UserReview.deleted_at.is_(None),
    ))
    if row is None:
        raise HTTPException(404, "Review not found")
    row.deleted_at, row.moderation_status = utcnow(), "hidden"
    db.commit()
    return None


@app.post("/api/v1/reviews/{review_id}/comments", status_code=201)
def create_review_comment(review_id: int, data: ReviewCommentIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    review = db.scalar(select(UserReview).where(
        UserReview.id == review_id, UserReview.tenant_id == user.tenant_id,
        UserReview.moderation_status == "approved", UserReview.deleted_at.is_(None),
    ))
    if review is None:
        raise HTTPException(404, "Review not found")
    row = ReviewComment(tenant_id=user.tenant_id, review_id=review.id, user_id=user.id, body=data.body)
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": row.id, "review_id": row.review_id, "body": row.body,
            "moderation_status": row.moderation_status, "created_at": row.created_at.isoformat()}


@app.get("/api/v1/reviews/{review_id}/comments")
def list_review_comments(review_id: int, limit: int = Query(default=30, ge=1, le=100),
                         offset: int = Query(default=0, ge=0), db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    review = db.scalar(select(UserReview.id).where(
        UserReview.id == review_id, UserReview.tenant_id == tenant_id,
        UserReview.moderation_status == "approved", UserReview.deleted_at.is_(None),
    ))
    if review is None:
        raise HTTPException(404, "Review not found")
    query = select(ReviewComment, User).join(User, User.id == ReviewComment.user_id).where(
        ReviewComment.tenant_id == tenant_id, ReviewComment.review_id == review_id,
        ReviewComment.moderation_status == "approved", ReviewComment.deleted_at.is_(None),
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(ReviewComment.created_at.asc(), ReviewComment.id.asc()).offset(offset).limit(limit)).all()
    return {"items": [{"id": comment.id, "review_id": review_id, "user_id": comment.user_id,
                        "display_name": author.display_name, "body": comment.body,
                        "created_at": comment.created_at.isoformat()} for comment, author in rows],
            "total": int(total), "limit": limit, "offset": offset}


@app.delete("/api/v1/review-comments/{comment_id}", status_code=204)
def delete_review_comment(comment_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    row = db.scalar(select(ReviewComment).where(
        ReviewComment.id == comment_id, ReviewComment.tenant_id == user.tenant_id,
        ReviewComment.user_id == user.id, ReviewComment.deleted_at.is_(None),
    ))
    if row is None:
        raise HTTPException(404, "Comment not found")
    row.deleted_at, row.moderation_status = utcnow(), "hidden"
    db.commit()
    return None


@app.get("/api/v1/admin/reviews")
def admin_review_queue(moderation_status: str = Query(default="pending", pattern="^(pending|approved|rejected|hidden)$"),
                       limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
                       db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    query = select(UserReview, User).join(User, User.id == UserReview.user_id).where(
        UserReview.tenant_id == user.tenant_id, UserReview.moderation_status == moderation_status,
        UserReview.deleted_at.is_(None),
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(UserReview.created_at.asc(), UserReview.id.asc()).offset(offset).limit(limit)).all()
    return {"items": [_review_payload(review, author) for review, author in rows],
            "total": int(total), "limit": limit, "offset": offset, "moderation_status": moderation_status}


@app.get("/api/v1/admin/review-comments")
def admin_review_comment_queue(moderation_status: str = Query(default="pending", pattern="^(pending|approved|rejected|hidden)$"),
                               limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
                               db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    query = select(ReviewComment, User).join(User, User.id == ReviewComment.user_id).where(
        ReviewComment.tenant_id == user.tenant_id, ReviewComment.moderation_status == moderation_status,
        ReviewComment.deleted_at.is_(None),
    )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(query.order_by(ReviewComment.created_at.asc(), ReviewComment.id.asc()).offset(offset).limit(limit)).all()
    return {"items": [{"id": comment.id, "review_id": comment.review_id, "user_id": comment.user_id,
                        "display_name": author.display_name, "body": comment.body,
                        "moderation_status": comment.moderation_status,
                        "created_at": comment.created_at.isoformat()} for comment, author in rows],
            "total": int(total), "limit": limit, "offset": offset, "moderation_status": moderation_status}


@app.patch("/api/v1/admin/reviews/{review_id}/moderation")
def moderate_review(review_id: int, data: ReviewModerationIn, request: Request,
                    db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    row = db.scalar(select(UserReview).where(UserReview.id == review_id, UserReview.tenant_id == user.tenant_id,
                                             UserReview.deleted_at.is_(None)))
    if row is None:
        raise HTTPException(404, "Review not found")
    row.moderation_status, row.moderation_reason = data.moderation_status, data.reason
    _write_audit(db, user, "content.review.moderate", "user_review", row.id, request,
                 {"status": data.moderation_status, "reason": data.reason})
    db.commit()
    return {"id": row.id, "moderation_status": row.moderation_status}


@app.patch("/api/v1/admin/review-comments/{comment_id}/moderation")
def moderate_review_comment(comment_id: int, data: ReviewModerationIn, request: Request,
                            db: Session = Depends(get_db), user: User = Depends(current_user)):
    if not has_effective_role(db, user, "tenant_admin", "platform_admin"):
        raise HTTPException(403, "Tenant administrator role required")
    row = db.scalar(select(ReviewComment).where(ReviewComment.id == comment_id,
                                                ReviewComment.tenant_id == user.tenant_id,
                                                ReviewComment.deleted_at.is_(None)))
    if row is None:
        raise HTTPException(404, "Comment not found")
    row.moderation_status, row.moderation_reason = data.moderation_status, data.reason
    _write_audit(db, user, "content.review_comment.moderate", "review_comment", row.id, request,
                 {"status": data.moderation_status, "reason": data.reason})
    db.commit()
    return {"id": row.id, "moderation_status": row.moderation_status}


@app.get("/api/v1/graph/works/{work_id}")
def graph_neighbors(work_id: int, limit: int = Query(default=12, ge=1, le=50), db: Session = Depends(get_db)):
    tenant_id = _public_tenant_id(db)
    center = _tenant_work(db, tenant_id, work_id)
    if center is None:
        raise HTTPException(404, "Work not found")
    rows = db.scalars(select(Work).where(Work.tenant_id == tenant_id, Work.id != work_id).order_by(Work.title).limit(5000)).all()
    center_terms = {x.strip().casefold() for x in (center.subjects or "").split("|") if x.strip()}
    ranked = []
    for work in rows:
        terms = {x.strip().casefold() for x in (work.subjects or "").split("|") if x.strip()}
        intersection = center_terms & terms
        union = center_terms | terms
        subject_score = len(intersection) / max(1, len(union))
        language_score = 0.05 if center.language and work.language == center.language else 0.0
        score = min(1.0, subject_score + language_score)
        if score > 0:
            reason = "Shared subjects" if intersection else "Same language"
            ranked.append((score, work, reason, sorted(intersection)))
    ranked.sort(key=lambda x: (-x[0], x[1].title.casefold()))
    selected = ranked[:limit]
    selected_ids = [work.id for _, work, _, _ in selected]

    # Batch-load authors for the bounded result set. The public graph is a hot,
    # unauthenticated endpoint; an author query per node creates an avoidable N+1.
    authors_by_work: dict[int, list[str]] = {work_id: [] for work_id in selected_ids}
    if selected_ids:
        author_rows = db.execute(
            select(WorkAuthor.work_id, Author.name)
            .join(Author, Author.id == WorkAuthor.author_id)
            .join(Work, Work.id == WorkAuthor.work_id)
            .where(
                Work.tenant_id == tenant_id,
                Author.tenant_id == tenant_id,
                WorkAuthor.work_id.in_(selected_ids),
            )
            .order_by(WorkAuthor.work_id, Author.name)
        ).all()
        for related_work_id, author_name in author_rows:
            authors_by_work.setdefault(related_work_id, []).append(author_name)

    return {
        "center": {"id": center.id, "title": center.title},
        "neighbors": [
            {"id": work.id, "title": work.title, "authors": authors_by_work.get(work.id, []),
             "cover_url": work.cover_url, "similarity": round(score, 4), "relation": reason, "shared_subjects": subjects}
            for score, work, reason, subjects in selected
        ],
        "method": "Jaccard subject overlap with a small same-language bonus; this is a transparent metadata heuristic, not a learned embedding distance.",
    }


# Non-Docker production mode can serve the built Vite SPA from the same origin.
# Docker deployments keep the dedicated frontend container and reverse proxy.
_LOCAL_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if settings.app_env.lower() == "production" and (_LOCAL_FRONTEND_DIST / "index.html").is_file():
    assets_dir = _LOCAL_FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/", include_in_schema=False)
    def frontend_root():
        return FileResponse(_LOCAL_FRONTEND_DIST / "index.html")

    @app.get("/{frontend_path:path}", include_in_schema=False)
    def frontend_fallback(frontend_path: str):
        if frontend_path.startswith(("api/", "health", "ready", "docs", "redoc", "openapi.json")):
            raise HTTPException(404, "Not found")
        candidate = (_LOCAL_FRONTEND_DIST / frontend_path).resolve()
        if candidate.is_file() and _LOCAL_FRONTEND_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(_LOCAL_FRONTEND_DIST / "index.html")

app.include_router(admin_system_logs_router)
