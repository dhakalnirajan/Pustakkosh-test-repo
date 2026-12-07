"""Tenant-isolated baseline cascade and graceful cold-start recommendations."""
from __future__ import annotations
from collections import defaultdict
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from .models import Work, Rating, Activity, CollectionItem, Collection, Author, WorkAuthor, Edition, RecommendationFeedback


def weighted_rrf(rankings: list[list[int]], weights: list[float] | None = None, k: int = 60) -> list[tuple[int, float]]:
    weights = weights or [1.0] * len(rankings)
    scores: dict[int, float] = {}
    for ranking, weight in zip(rankings, weights):
        for rank, item_id in enumerate(ranking, 1):
            scores[item_id] = scores.get(item_id, 0.0) + weight / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def recommend_for_user(
    db: Session,
    user_id: int,
    tenant_id: int,
    limit: int = 20,
    features: dict | None = None,
    preferences: dict | None = None,
) -> list[dict]:
    """Every catalog and behavior query requires tenant_id as an explicit predicate."""
    if not tenant_id or not user_id:
        raise ValueError("user_id and tenant_id are required; tenant scope is never inferred")
    features = features or {}
    preferences = preferences or {}
    liked = set(db.scalars(select(Rating.work_id).where(
        Rating.tenant_id == tenant_id, Rating.user_id == user_id, Rating.value >= 4
    )).all())
    rated = set(db.scalars(select(Rating.work_id).where(
        Rating.tenant_id == tenant_id, Rating.user_id == user_id
    )).all())
    saved = set(db.scalars(select(CollectionItem.work_id).join(Collection, Collection.id == CollectionItem.collection_id).where(
        CollectionItem.tenant_id == tenant_id, Collection.tenant_id == tenant_id,
        Collection.owner_id == user_id
    )).all())
    user_activity = db.execute(select(Activity.work_id, Activity.event_type, Activity.dwell_seconds)
        .join(Work, (Work.id == Activity.work_id) & (Work.tenant_id == tenant_id))
        .where(Activity.tenant_id == tenant_id, Activity.user_id == user_id)
        .order_by(Activity.created_at.desc(), Activity.id.desc()).limit(2000)).all()
    dismissed = {int(row.work_id) for row in user_activity if row.event_type == "dismiss"}
    recent = []
    for row in user_activity:
        if row.work_id not in recent:
            recent.append(int(row.work_id))
    recent = recent[:50]
    explicit_subjects = {str(x).casefold() for x in preferences.get("favorite_subjects", [])}
    avoided_subjects = {str(x).casefold() for x in preferences.get("avoid_subjects", [])}
    preferred_languages = {str(x).casefold() for x in preferences.get("preferred_languages", [])}
    explicit_authors = {str(x).casefold() for x in preferences.get("favorite_authors", [])}
    subject_affinity = {str(k).casefold(): float(v) for k, v in (features.get("subject_scores") or {}).items()}
    author_affinity = {str(k).casefold(): float(v) for k, v in (features.get("author_scores") or {}).items()}
    positive_seeds = liked | saved | set(recent[:12])
    # Candidate retrieval is tenant bounded and intentionally capped for the baseline path.
    candidates = db.scalars(select(Work).where(Work.tenant_id == tenant_id)
        .order_by(Work.created_at.desc(), Work.id.desc()).limit(5000)).all()
    if not candidates:
        return []
    candidate_ids = {w.id for w in candidates}
    author_rows = db.execute(
        select(WorkAuthor.work_id, Author.name)
        .join(Author, Author.id == WorkAuthor.author_id)
        .join(Work, Work.id == WorkAuthor.work_id)
        .where(Work.tenant_id == tenant_id, Author.tenant_id == tenant_id, Work.id.in_(candidate_ids))
    ).all() if candidate_ids else []
    authors_by_work: dict[int, list[str]] = defaultdict(list)
    for work_id, author_name in author_rows:
        authors_by_work[int(work_id)].append(str(author_name))
    excluded = rated | saved | dismissed
    popularity_rows = db.execute(
        select(Rating.work_id, func.count(Rating.id).label("n"), func.avg(Rating.value).label("avg"))
        .join(Work, (Work.id == Rating.work_id) & (Work.tenant_id == tenant_id))
        .where(Rating.tenant_id == tenant_id)
        .group_by(Rating.work_id)
        .order_by(func.count(Rating.id).desc(), func.avg(Rating.value).desc())
        .limit(2000)
    ).all()
    popularity = [int(r.work_id) for r in popularity_rows if r.work_id in candidate_ids and r.work_id not in excluded]
    if not popularity:
        # Cold-start fallback uses tenant-local catalog recency, not global popularity.
        popularity = [w.id for w in reversed(candidates) if w.id not in excluded]
    seed_works = [seed for seed in candidates if seed.id in positive_seeds]
    seed_terms = {x.strip().casefold() for seed in seed_works for x in (seed.subjects or "").split("|") if x.strip()}
    content_scored = []
    preference_scored = []
    for work in candidates:
        if work.id in excluded:
            continue
        terms = {x.strip().casefold() for x in (work.subjects or "").split("|") if x.strip()}
        avoid = terms & avoided_subjects
        if avoid:
            continue
        affinity = sum(max(-2.0, min(3.0, subject_affinity.get(term, 0.0))) for term in terms)
        names = authors_by_work.get(work.id, [])
        normalized_names = {name.casefold() for name in names}
        author_score = sum(max(-2.0, min(3.0, author_affinity.get(name.casefold(), 0.0))) for name in names)
        if normalized_names & explicit_authors:
            author_score += 3.0 * len(normalized_names & explicit_authors)
        affinity += 0.8 * author_score
        if terms & explicit_subjects:
            affinity += 3.0 * len(terms & explicit_subjects)
        if work.language and work.language.casefold() in preferred_languages:
            affinity += 1.25
        if affinity > 0:
            preference_scored.append((affinity, work.id))
        if positive_seeds:
            union = terms | seed_terms
            jaccard = len(terms & seed_terms) / max(1, len(union))
            if jaccard > 0:
                content_scored.append((jaccard, work.id))
    content_rank = [wid for _, wid in sorted(content_scored, key=lambda x: (-x[0], x[1]))]
    pref_rank = [wid for _, wid in sorted(preference_scored, key=lambda x: (-x[0], x[1]))]
    recent_rank = [w.id for w in candidates if w.id not in excluded]
    fused = weighted_rrf(
        [popularity, content_rank, pref_rank, recent_rank],
        [0.65, 1.2 if positive_seeds else 0.15, 1.65 if preferences or subject_affinity or author_affinity else 0.2, 0.2],
    )
    by_id = {w.id: w for w in candidates}
    # Return only IDs and ranking metadata. The API batch-loads metadata to avoid N+1 queries.
    chosen: list[dict] = []
    seen_subjects: dict[str, int] = defaultdict(int)
    for wid, score in fused:
        work = by_id.get(wid)
        if work is None:
            continue
        subjects = [x.strip() for x in (work.subjects or "").split("|") if x.strip()]
        if subjects and all(seen_subjects[s.casefold()] >= 3 for s in subjects):
            continue
        reason = "Matches your declared reading interests" if wid in pref_rank else (
            "Related to books you recently engaged with" if wid in content_rank else
            "Popular within this catalog" if wid in popularity else "Recently added to this catalog")
        chosen.append({"id": wid, "work_id": wid, "score": round(score, 6), "reason": reason, "tier": "tier-1"})
        for subject in subjects:
            seen_subjects[subject.casefold()] += 1
        if len(chosen) >= limit:
            break
    return chosen
