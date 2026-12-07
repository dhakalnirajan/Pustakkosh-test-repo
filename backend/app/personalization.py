"""Tenant-scoped behavioral feature computation and optional Redis online cache."""
from __future__ import annotations
from collections import defaultdict
import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from .models import Activity, Author, Work, WorkAuthor, Rating, RecommendationFeedback, UserFeatureSnapshot
from .config import settings

EVENT_WEIGHT = {
    "view": 0.15, "click": 0.5, "save": 2.0, "start_reading": 1.2,
    "finish_reading": 3.0, "rate": 1.0, "recommendation_useful": 2.0,
    "recommendation_not_useful": -1.0, "dismiss": -0.8,
}


def tenant_feature_key(tenant_id: int, user_id: int) -> str:
    if not isinstance(tenant_id, int) or tenant_id <= 0 or not isinstance(user_id, int) or user_id <= 0:
        raise ValueError("tenant_id and user_id are mandatory positive integers")
    return f"pustakosh:tenant:{tenant_id}:user:{user_id}:features:v2"


_REDIS_CLIENT = None

def _redis_client():
    global _REDIS_CLIENT
    if not settings.redis_url:
        return None
    if _REDIS_CLIENT is not None:
        return _REDIS_CLIENT
    try:
        import redis
        _REDIS_CLIENT = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.2,
                                             socket_timeout=0.2, decode_responses=True,
                                             health_check_interval=30)
        return _REDIS_CLIENT
    except Exception:
        return None


def _write_cache(tenant_id: int, user_id: int, payload: dict) -> None:
    client = _redis_client()
    if client is None:
        return
    try:
        client.setex(tenant_feature_key(tenant_id, user_id), 300, json.dumps(payload, separators=(",", ":")))
    except Exception:
        # Database snapshot remains the durable fallback if Redis is unavailable.
        pass


def load_cached_features(tenant_id: int, user_id: int) -> dict | None:
    client = _redis_client()
    if client is None:
        return None
    try:
        value = client.get(tenant_feature_key(tenant_id, user_id))
        return json.loads(value) if value else None
    except Exception:
        return None


def refresh_user_features(db: Session, tenant_id: int, user_id: int, recent_q: int = 50) -> dict:
    """Compute feature snapshot strictly within explicit tenant + user scope."""
    if not tenant_id or not user_id:
        raise ValueError("tenant_id and user_id must be explicit")
    activity_rows = db.execute(
        select(Activity.event_type, Activity.work_id, Work.subjects, Activity.created_at)
        .join(Work, (Work.id == Activity.work_id) & (Work.tenant_id == tenant_id))
        .where(Activity.tenant_id == tenant_id, Activity.user_id == user_id,
               ~Activity.event_type.in_(["rate", "recommendation_useful", "recommendation_not_useful"]))
        .order_by(Activity.created_at.desc(), Activity.id.desc())
        .limit(5000)
    ).all()
    subject_scores: dict[str, float] = defaultdict(float)
    recent_signals = [(created_at, int(work_id)) for _, work_id, _, created_at in activity_rows]
    for event_type, work_id, subjects, _ in activity_rows:
        weight = EVENT_WEIGHT.get(event_type, 0.0)
        for term in (subjects or "").split("|"):
            label = term.strip()
            if label:
                subject_scores[label] += weight
    # Ratings only attach to books in this tenant; user/tenant predicates are both required.
    rating_rows = db.execute(
        select(Work.subjects, Rating.value, Rating.work_id, Rating.updated_at)
        .join(Work, (Work.id == Rating.work_id) & (Work.tenant_id == tenant_id))
        .where(Rating.tenant_id == tenant_id, Rating.user_id == user_id)
    ).all()
    for subjects, value, work_id, updated_at in rating_rows:
        recent_signals.append((updated_at, int(work_id)))
        weight = (float(value) - 3.0) * 0.8
        for term in (subjects or "").split("|"):
            label = term.strip()
            if label:
                subject_scores[label] += weight
    feedback_rows = db.execute(
        select(Work.subjects, RecommendationFeedback.value, RecommendationFeedback.work_id, RecommendationFeedback.created_at)
        .join(Work, (Work.id == RecommendationFeedback.work_id) & (Work.tenant_id == tenant_id))
        .where(RecommendationFeedback.tenant_id == tenant_id, RecommendationFeedback.user_id == user_id)
        .order_by(RecommendationFeedback.created_at.desc())
        .limit(1000)
    ).all()
    for subjects, value, work_id, created_at in feedback_rows:
        recent_signals.append((created_at, int(work_id)))
        for term in (subjects or "").split("|"):
            label = term.strip()
            if label:
                subject_scores[label] += float(value) * 1.5
    # Author features are derived only through tenant-owned works. Recommendation feedback is
    # counted once from its dedicated table (not again from the mirrored activity event).
    author_scores: dict[str, float] = defaultdict(float)
    author_activity = db.execute(
        select(Author.name, Activity.event_type)
        .join(WorkAuthor, WorkAuthor.author_id == Author.id)
        .join(Work, (Work.id == WorkAuthor.work_id) & (Work.tenant_id == tenant_id))
        .where(Author.tenant_id == tenant_id)
        .join(Activity, (Activity.work_id == Work.id) & (Activity.tenant_id == tenant_id))
        .where(Activity.tenant_id == tenant_id, Activity.user_id == user_id,
               ~Activity.event_type.in_(["recommendation_useful", "recommendation_not_useful"]))
        .limit(5000)
    ).all()
    for author_name, event_type in author_activity:
        author_scores[author_name] += EVENT_WEIGHT.get(event_type, 0.0)
    author_ratings = db.execute(
        select(Author.name, Rating.value)
        .join(WorkAuthor, WorkAuthor.author_id == Author.id)
        .join(Work, (Work.id == WorkAuthor.work_id) & (Work.tenant_id == tenant_id))
        .where(Author.tenant_id == tenant_id)
        .join(Rating, (Rating.work_id == Work.id) & (Rating.tenant_id == tenant_id))
        .where(Rating.tenant_id == tenant_id, Rating.user_id == user_id)
    ).all()
    for author_name, value in author_ratings:
        author_scores[author_name] += (float(value) - 3.0) * 0.8
    author_feedback = db.execute(
        select(Author.name, RecommendationFeedback.value)
        .join(WorkAuthor, WorkAuthor.author_id == Author.id)
        .join(Work, (Work.id == WorkAuthor.work_id) & (Work.tenant_id == tenant_id))
        .where(Author.tenant_id == tenant_id)
        .join(RecommendationFeedback, (RecommendationFeedback.work_id == Work.id) & (RecommendationFeedback.tenant_id == tenant_id))
        .where(RecommendationFeedback.tenant_id == tenant_id, RecommendationFeedback.user_id == user_id)
    ).all()
    for author_name, value in author_feedback:
        author_scores[author_name] += float(value) * 1.5
    clean_scores = {k: round(v, 5) for k, v in sorted(subject_scores.items(), key=lambda x: (-x[1], x[0].casefold()))[:100]}
    clean_author_scores = {k: round(v, 5) for k, v in sorted(author_scores.items(), key=lambda x: (-x[1], x[0].casefold()))[:100]}
    recent_ids = []
    for _, work_id in sorted(recent_signals, key=lambda pair: pair[0] or 0, reverse=True):
        if work_id not in recent_ids:
            recent_ids.append(work_id)
    payload = {"tenant_id": tenant_id, "user_id": user_id, "subject_scores": clean_scores,
               "author_scores": clean_author_scores, "recent_work_ids": recent_ids[:recent_q],
               "interaction_count": len(activity_rows) + len(rating_rows) + len(feedback_rows),
               "feature_version": 2}
    row = db.scalar(select(UserFeatureSnapshot).where(UserFeatureSnapshot.tenant_id == tenant_id, UserFeatureSnapshot.user_id == user_id))
    if row is None:
        row = UserFeatureSnapshot(tenant_id=tenant_id, user_id=user_id)
        db.add(row)
    row.subject_scores = clean_scores
    row.author_scores = clean_author_scores
    row.recent_work_ids = recent_ids[:recent_q]
    row.interaction_count = len(activity_rows) + len(rating_rows) + len(feedback_rows)
    db.flush()
    _write_cache(tenant_id, user_id, payload)
    return payload


def get_user_features(db: Session, tenant_id: int, user_id: int) -> dict:
    cached = load_cached_features(tenant_id, user_id)
    if cached is not None:
        return cached
    row = db.scalar(select(UserFeatureSnapshot).where(
        UserFeatureSnapshot.tenant_id == tenant_id, UserFeatureSnapshot.user_id == user_id
    ))
    if row is None:
        return refresh_user_features(db, tenant_id, user_id)
    payload = {"tenant_id": tenant_id, "user_id": user_id, "subject_scores": row.subject_scores or {},
               "author_scores": row.author_scores or {}, "recent_work_ids": row.recent_work_ids or [],
               "interaction_count": row.interaction_count, "feature_version": 2}
    _write_cache(tenant_id, user_id, payload)
    return payload


def collect_author_affinity(db: Session, tenant_id: int, user_id: int) -> dict[str, float]:
    rows = db.execute(
        select(Author.name, Activity.event_type)
        .join(WorkAuthor, WorkAuthor.author_id == Author.id)
        .join(Work, (Work.id == WorkAuthor.work_id) & (Work.tenant_id == tenant_id))
        .where(Author.tenant_id == tenant_id)
        .join(Activity, (Activity.work_id == Work.id) & (Activity.tenant_id == tenant_id))
        .where(Activity.tenant_id == tenant_id, Activity.user_id == user_id)
        .limit(5000)
    ).all()
    result: dict[str, float] = defaultdict(float)
    for author, event in rows:
        result[author] += EVENT_WEIGHT.get(event, 0.0)
    return dict(result)
