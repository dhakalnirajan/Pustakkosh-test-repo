from datetime import datetime, timezone
from sqlalchemy import String, Text, DateTime, ForeignKey, Integer, Float, Boolean, UniqueConstraint, Index, JSON, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

def utcnow(): return datetime.now(timezone.utc).replace(tzinfo=None)

class Tenant(Base):
    __tablename__="tenants"
    id: Mapped[int]=mapped_column(primary_key=True)
    slug: Mapped[str]=mapped_column(String(80),unique=True,index=True)
    name: Mapped[str]=mapped_column(String(160))
    is_active: Mapped[bool]=mapped_column(Boolean,default=True)
    status: Mapped[str] = mapped_column(String(24), default="active", index=True)
    subscription_tier: Mapped[str] = mapped_column(String(32), default="free")
    created_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow)

class User(Base):
    __tablename__="users"
    id: Mapped[int]=mapped_column(primary_key=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True)
    email: Mapped[str]=mapped_column(String(320),index=True)
    password_hash: Mapped[str]=mapped_column(String(255))
    display_name: Mapped[str]=mapped_column(String(100),default="Reader")
    role: Mapped[str]=mapped_column(String(32),default="reader")
    is_active: Mapped[bool]=mapped_column(Boolean,default=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow)
    __table_args__=(UniqueConstraint("tenant_id","email",name="uq_user_tenant_email"),)

class Work(Base):
    __tablename__="works"
    id: Mapped[int]=mapped_column(primary_key=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True)
    title: Mapped[str]=mapped_column(String(500),index=True)
    normalized_title: Mapped[str]=mapped_column(String(500),index=True)
    description: Mapped[str|None]=mapped_column(Text,nullable=True)
    language: Mapped[str|None]=mapped_column(String(16),nullable=True,index=True)
    subjects: Mapped[str|None]=mapped_column(Text,nullable=True)
    cover_url: Mapped[str|None]=mapped_column(String(1000),nullable=True)
    created_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow)
    editions: Mapped[list["Edition"]]=relationship(back_populates="work",cascade="all, delete-orphan")
    __table_args__=(Index("ix_work_tenant_title","tenant_id","normalized_title"),)

class Edition(Base):
    __tablename__="editions"
    __table_args__=(UniqueConstraint("tenant_id","isbn13",name="uq_editions_tenant_isbn13"),UniqueConstraint("tenant_id","isbn10",name="uq_editions_tenant_isbn10"), Index("ix_editions_tenant_work","tenant_id","work_id"))
    id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE"),index=True)
    isbn10: Mapped[str|None]=mapped_column(String(10),nullable=True); isbn13: Mapped[str|None]=mapped_column(String(13),nullable=True)
    publisher: Mapped[str|None]=mapped_column(String(300),nullable=True); publish_year: Mapped[int|None]=mapped_column(Integer,nullable=True)
    page_count: Mapped[int|None]=mapped_column(Integer,nullable=True); format: Mapped[str|None]=mapped_column(String(50),nullable=True)
    work: Mapped[Work]=relationship(back_populates="editions")
class Author(Base):
    __tablename__ = "authors"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_author_tenant_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(300), index=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_book_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    external_follower_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
class WorkAuthor(Base):
    __tablename__="work_authors"; work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE"),primary_key=True); author_id: Mapped[int]=mapped_column(ForeignKey("authors.id",ondelete="CASCADE"),primary_key=True)
class SourceRecord(Base):
    __tablename__="source_records"; __table_args__=(UniqueConstraint("tenant_id","source","source_key",name="uq_source_record_tenant_key"),)
    id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); source: Mapped[str]=mapped_column(String(80),index=True); source_key: Mapped[str]=mapped_column(String(300))
    payload_hash: Mapped[str]=mapped_column(String(64)); work_id: Mapped[int|None]=mapped_column(ForeignKey("works.id"),nullable=True); raw_json: Mapped[str]=mapped_column(Text)
    training_allowed: Mapped[bool]=mapped_column(Boolean,default=False,nullable=False)
    imported_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow)
class Collection(Base):
    __tablename__="collections"; id: Mapped[int]=mapped_column(primary_key=True); owner_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),index=True)
    tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); name: Mapped[str]=mapped_column(String(160)); is_public: Mapped[bool]=mapped_column(Boolean,default=False)
    created_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow)
class CollectionItem(Base):
    __tablename__="collection_items"; __table_args__=(UniqueConstraint("tenant_id","collection_id","work_id",name="uq_collection_tenant_work"),)
    id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); collection_id: Mapped[int]=mapped_column(ForeignKey("collections.id",ondelete="CASCADE")); work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE")); position: Mapped[int]=mapped_column(Integer,default=0)
class Rating(Base):
    __tablename__="ratings"; __table_args__=(UniqueConstraint("tenant_id","user_id","work_id",name="uq_rating_tenant_user_work"),)
    id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE")); work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE")); value: Mapped[float]=mapped_column(Float)
    updated_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow,onupdate=utcnow)
class ReadingProgress(Base):
    __tablename__="reading_progress"; __table_args__=(UniqueConstraint("tenant_id","user_id","work_id",name="uq_progress_tenant_user_work"),)
    id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True); user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE")); work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE"))
    locator: Mapped[str|None]=mapped_column(String(500),nullable=True); percent: Mapped[float]=mapped_column(Float,default=0); updated_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow,onupdate=utcnow)
class Activity(Base):
    __tablename__="activities"; id: Mapped[int]=mapped_column(primary_key=True); tenant_id: Mapped[int]=mapped_column(ForeignKey("tenants.id"),index=True)
    user_id: Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="CASCADE"),index=True); work_id: Mapped[int]=mapped_column(ForeignKey("works.id",ondelete="CASCADE"),index=True)
    event_type: Mapped[str]=mapped_column(String(32)); dwell_seconds: Mapped[int]=mapped_column(Integer,default=0); created_at: Mapped[datetime]=mapped_column(DateTime,default=utcnow,index=True)

class RefreshSession(Base):
    """Server-side refresh-token registry enabling rotation and logout revocation."""
    __tablename__ = "refresh_sessions"
    __table_args__ = (UniqueConstraint("jti", name="uq_refresh_sessions_jti"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    jti: Mapped[str] = mapped_column(String(96), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class JITRoleGrant(Base):
    """Time-boxed privilege elevation. Permanent role assignments remain on User."""
    __tablename__ = "jit_role_grants"
    __table_args__ = (Index("ix_jit_tenant_user_expiry", "tenant_id", "user_id", "expires_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    granted_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reason: Mapped[str] = mapped_column(String(240))
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReaderProfile(Base):
    """Long-lived, user-editable preferences; behavioral features live separately."""
    __tablename__ = "reader_profiles"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_reader_profile_tenant_user"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    preferences: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class RecommendationImpression(Base):
    """A tenant/user/request-bound item exposure; feedback must reference a real impression."""
    __tablename__ = "recommendation_impressions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "request_id", "work_id", name="uq_impression_request_item"),
        Index("ix_impression_tenant_created", "tenant_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class RecommendationFeedback(Base):
    """Explicit recommendation-level feedback, separated from passive activity."""
    __tablename__ = "recommendation_feedback"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "request_id", "work_id", name="uq_feedback_request_item"), Index("ix_feedback_tenant_created", "tenant_id", "created_at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    request_id: Mapped[str] = mapped_column(String(64))
    value: Mapped[int] = mapped_column(Integer)  # +1 useful, -1 not useful
    reason: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class UserFeatureSnapshot(Base):
    """Materialized personalization features, not the source of truth for profile settings."""
    __tablename__ = "user_feature_snapshots"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_user_features_tenant_user"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    subject_scores: Mapped[dict] = mapped_column(JSON, default=dict)
    author_scores: Mapped[dict] = mapped_column(JSON, default=dict)
    recent_work_ids: Mapped[list] = mapped_column(JSON, default=list)
    interaction_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class UserBookInteraction(Base):
    """Append-only, tenant-scoped event stream for reader/book behavior."""
    __tablename__ = "user_book_interactions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "idempotency_key", name="uq_interaction_idempotency"),
        CheckConstraint("interaction_type IN ('impression','click','dwell','like','unlike','dislike','undislike','rating','rating_clear','wishlist_add','wishlist_remove','tbr_add','tbr_remove','reading_start','reading_progress','reading_finish','dnf','share','orbit_center','orbit_open','search_click','rec_click','rec_dismiss','rec_feedback_pos','rec_feedback_neg','explain_open','save','collection_add','collection_remove','collection_reorder')", name="ck_interaction_type"),
        CheckConstraint("interaction_type != 'rating' OR (value IS NOT NULL AND value >= 1 AND value <= 5)", name="ck_interaction_rating_value"),
        CheckConstraint("interaction_type != 'reading_progress' OR (value IS NOT NULL AND value >= 0 AND value <= 100)", name="ck_interaction_progress_value"),
        Index("ix_interaction_user_created", "tenant_id", "user_id", "created_at"),
        Index("ix_interaction_work_type_created", "tenant_id", "work_id", "interaction_type", "created_at"),
        Index("ix_interaction_request", "request_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    interaction_type: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    surface: Mapped[str | None] = mapped_column(String(40), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(96), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class UserBookState(Base):
    """Fast current-state projection; event stream remains the audit/ML source."""
    __tablename__ = "user_book_state"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "work_id", name="uq_user_book_state"),
        Index("ix_user_book_state_user", "tenant_id", "user_id", "updated_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    is_liked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_disliked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    in_wishlist: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    in_tbr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    reading_status: Mapped[str] = mapped_column(String(20), default="none", nullable=False)
    progress: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class AuditEvent(Base):
    """Tenant-scoped, append-only security/audit trail. Never stores credentials or raw bodies."""
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_tenant_created", "tenant_id", "created_at"),
                      Index("ix_audit_tenant_action", "tenant_id", "action"))
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    resource_type: Mapped[str] = mapped_column(String(80))
    resource_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class MetadataImportJob(Base):
    """Tenant-scoped asynchronous metadata import state; the queue contains only a job reference."""
    __tablename__ = "metadata_import_jobs"
    __table_args__ = (Index("ix_metadata_import_tenant_created", "tenant_id", "created_at"),
                      Index("ix_metadata_import_tenant_status", "tenant_id", "status"))
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    s3_key: Mapped[str] = mapped_column(String(1024))
    source: Mapped[str] = mapped_column(String(80), default="metadata-csv")
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    processed_rows: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class OutboxEvent(Base):
    """Tenant-scoped transactional outbox for durable async dispatch."""
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_tenant_status_created", "tenant_id", "status", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(80))
    aggregate_type: Mapped[str] = mapped_column(String(80))
    aggregate_id: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

class UserReview(Base):
    """First-party review authored by a tenant user; public only after moderation."""
    __tablename__ = "user_reviews"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "work_id", name="uq_user_review_tenant_user_work"),
        CheckConstraint("rating IS NULL OR (rating >= 1 AND rating <= 5)", name="ck_user_review_rating"),
        CheckConstraint("moderation_status IN ('pending','approved','rejected','hidden')", name="ck_user_review_moderation_status"),
        Index("ix_user_reviews_public", "tenant_id", "work_id", "moderation_status", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    title: Mapped[str | None] = mapped_column(String(240), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    contains_spoilers: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    moderation_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    moderation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReviewComment(Base):
    """Moderated comment attached to a first-party review."""
    __tablename__ = "review_comments"
    __table_args__ = (
        CheckConstraint("moderation_status IN ('pending','approved','rejected','hidden')", name="ck_review_comment_moderation_status"),
        Index("ix_review_comments_public", "tenant_id", "review_id", "moderation_status", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("user_reviews.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    body: Mapped[str] = mapped_column(Text)
    moderation_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    moderation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class CommunityBookStats(Base):
    """External aggregate book signals with provenance and tenant isolation."""
    __tablename__ = "community_book_stats"
    __table_args__ = (
        UniqueConstraint("tenant_id", "work_id", "source", "source_key", name="uq_community_stats_source"),
        Index("ix_community_stats_tenant_work", "tenant_id", "work_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(80), index=True)
    source_key: Mapped[str] = mapped_column(String(300))
    average_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    ratings_count: Mapped[int] = mapped_column(Integer, default=0)
    reviews_count: Mapped[int] = mapped_column(Integer, default=0)
    rating_distribution: Mapped[dict] = mapped_column(JSON, default=dict)
    source_url: Mapped[str | None] = mapped_column(String(1200), nullable=True)
    attribution: Mapped[str | None] = mapped_column(String(300), nullable=True)
    data_license: Mapped[str | None] = mapped_column(String(160), nullable=True)
    display_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ExternalBookReview(Base):
    """Review text is stored only after source-specific display rights are attested."""
    __tablename__ = "external_book_reviews"
    __table_args__ = (
        UniqueConstraint("tenant_id", "source", "source_review_key", name="uq_external_review_source"),
        Index("ix_external_reviews_tenant_work", "tenant_id", "work_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    work_id: Mapped[int] = mapped_column(ForeignKey("works.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(80), index=True)
    source_review_key: Mapped[str] = mapped_column(String(64))
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    review_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1200), nullable=True)
    attribution: Mapped[str | None] = mapped_column(String(300), nullable=True)
    data_license: Mapped[str | None] = mapped_column(String(160), nullable=True)
    display_allowed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
