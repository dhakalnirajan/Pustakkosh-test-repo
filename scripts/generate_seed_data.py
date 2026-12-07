#!/usr/bin/env python3
"""Generate deterministic, realistic, multi-tenant synthetic Pustakosh seed data.

All inserts carry tenant_id explicitly. Re-running skips tenants whose slug already
exists. No real reader data and no book contents are created.
"""
from __future__ import annotations
import argparse, os, random, sys, json, hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Tenant, User, Work, Edition, Author, WorkAuthor, ReaderProfile, Activity, Rating, Collection, CollectionItem, RecommendationFeedback, RecommendationImpression, SourceRecord
from app.normalization import normalize_text
from app.security import hash_password

SUBJECTS = [
    "Nepali literature", "Hindi literature", "poetry", "history", "philosophy",
    "science", "astronomy", "biology", "computer science", "mystery",
    "romance", "classics", "political thought", "psychology", "translated fiction",
]
LANGS = ["ne", "hi", "en", "bn"]
NAMES = ["Aarav", "Saanvi", "Milan", "Asha", "Prakash", "Nisha", "Kabir", "Ananya", "Bikash", "Sita"]
AUTHORS = ["Laxmi Prasad Devkota", "Parijat", "Buddhisagar", "Amar Neupane", "Munshi Premchand", "Mahadevi Varma", "Carl Sagan", "Ursula K. Le Guin", "Richard Dawkins", "Rabindranath Tagore", "George Orwell", "Mary Shelley"]
TITLE_TEMPLATES = ["The {topic} of {place}", "A Reader's Guide to {topic}", "{topic}: Notes from {place}", "The {adjective} {topic}", "Letters on {topic}"]
TOPICS = ["Memory", "Cosmos", "Monsoon", "Evolution", "Democracy", "Language", "Silence", "The River", "Algorithms", "Existence", "Time", "The Mountain"]
PLACES = ["Kathmandu", "Karnali", "Varanasi", "Pokhara", "the Valley", "the Borderlands", "Tomorrow"]
ADJECTIVES = ["Invisible", "Restless", "Brief", "Unfinished", "Beautiful", "Forgotten", "Ordinary"]
EVENT_WEIGHTS = [("view", 0.34), ("click", 0.23), ("save", 0.15), ("start_reading", 0.13), ("finish_reading", 0.08), ("rate", 0.07)]

def weighted_event(rng):
    x = rng.random(); acc = 0
    for event, weight in EVENT_WEIGHTS:
        acc += weight
        if x <= acc: return event
    return "view"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tenants", type=int, default=4)
    parser.add_argument("--users-per-tenant", type=int, default=36)
    parser.add_argument("--books-per-tenant", type=int, default=120)
    parser.add_argument("--events-per-user", type=int, default=30)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--password", default=os.getenv("SEED_DEMO_PASSWORD", ""), help="Optional common password for demo readers; unset means non-login random hashes")
    args = parser.parse_args()
    if min(args.tenants, args.users_per_tenant, args.books_per_tenant, args.events_per_user) <= 0:
        parser.error("all population sizes must be positive")
    rng = random.Random(args.seed)
    password_hash = hash_password(args.password) if args.password else hash_password(os.urandom(32).hex())
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    created = {"tenants": 0, "users": 0, "works": 0, "events": 0, "ratings": 0, "collections": 0, "recommendation_feedback": 0}
    with SessionLocal() as db:
        for ti in range(args.tenants):
            slug = f"synthetic-{ti+1:02d}"
            tenant = db.scalar(select(Tenant).where(Tenant.slug == slug))
            if tenant:
                print(f"skip {slug}: exists (seed script is intentionally non-destructive)")
                continue
            tenant = Tenant(slug=slug, name=f"Pustakosh Synthetic Tenant {ti+1}", is_active=True, status="active", subscription_tier="free")
            db.add(tenant); db.flush(); created["tenants"] += 1
            tenant_id = tenant.id
            tenant_books = []
            for bi in range(args.books_per_tenant):
                language = LANGS[(bi + ti) % len(LANGS)]
                s1, s2 = rng.sample(SUBJECTS, 2)
                if language == "ne":
                    title = f"{rng.choice(['सम्झनाको', 'पहाडको', 'नदीको', 'आकाशको'])} {rng.choice(['कथा', 'यात्रा', 'समय', 'संसार'])} {bi+1}"
                elif language == "hi":
                    title = f"{rng.choice(['समय की', 'नदी के', 'स्मृति के', 'आकाश का'])} {rng.choice(['किस्से', 'सफर', 'रंग', 'सवाल'])} {bi+1}"
                else:
                    title = rng.choice(TITLE_TEMPLATES).format(topic=rng.choice(TOPICS), place=rng.choice(PLACES), adjective=rng.choice(ADJECTIVES)) + f" ({bi+1})"
                norm = normalize_text(title)
                work = Work(tenant_id=tenant_id, title=title, normalized_title=norm,
                            description=f"Synthetic bibliographic description about {s1.lower()} and {s2.lower()}. No book text is included.",
                            language=language, subjects=f"{s1}|{s2}")
                db.add(work); db.flush(); created["works"] += 1
                seed_payload = json.dumps({"title": title, "description": work.description, "language": language,
                                           "subjects": [s1, s2], "synthetic": True}, sort_keys=True, ensure_ascii=False)
                db.add(SourceRecord(tenant_id=tenant_id, source="synthetic_seed", source_key=f"work:{work.id}",
                                    payload_hash=hashlib.sha256(seed_payload.encode()).hexdigest(), work_id=work.id,
                                    raw_json=seed_payload, training_allowed=True))
                author_name = rng.choice(AUTHORS)
                author = db.scalar(select(Author).where(Author.tenant_id == tenant_id, Author.name == author_name))
                if not author:
                    author = Author(tenant_id=tenant_id, name=author_name); db.add(author); db.flush()
                db.add(WorkAuthor(work_id=work.id, author_id=author.id))
                db.add(Edition(tenant_id=tenant_id, work_id=work.id, publisher=rng.choice(["Pustak Press", "Himalayan House", "Riverbend Books", "Sahitya Press"]), publish_year=rng.randint(1950, 2025), page_count=rng.randint(90, 720), format=rng.choice(["paperback", "hardcover", "ebook metadata"])) )
                tenant_books.append((work, {s1, s2}))
            users = []
            for ui in range(args.users_per_tenant):
                name = f"{rng.choice(NAMES)} Reader {ti+1}-{ui+1:03d}"
                email = f"reader{ui+1:03d}@{slug}.example.invalid"
                user = User(tenant_id=tenant_id, email=email, password_hash=password_hash,
                            display_name=name, role="reader", is_active=True)
                db.add(user); db.flush(); users.append(user); created["users"] += 1
                fav = set(rng.sample(SUBJECTS, rng.randint(2, 4)))
                db.add(ReaderProfile(tenant_id=tenant_id, user_id=user.id, preferences={
                    "favorite_subjects": sorted(fav), "preferred_languages": rng.sample(LANGS, rng.randint(1, 2)),
                    "favorite_authors": rng.sample(AUTHORS, 2), "avoid_subjects": [], "prefers_translated_works": rng.choice([True, False]),
                    "reading_pace": rng.choice(["slow", "moderate", "fast"]), "custom": {"seed_persona": rng.choice(["explorer", "deep_reader", "genre_fan"])}
                }))
                coll = Collection(tenant_id=tenant_id, owner_id=user.id, name=rng.choice(["Want to read", "Weekend reading", "Research shelf", "Favorites"]), is_public=(ui % 7 == 0))
                db.add(coll); db.flush(); created["collections"] += 1
                chosen = rng.sample(tenant_books, min(6, len(tenant_books)))
                for pos, (work, subjects) in enumerate(chosen):
                    if fav.intersection(subjects):
                        db.add(CollectionItem(tenant_id=tenant_id, collection_id=coll.id, work_id=work.id, position=pos))
                # Generate a temporally ordered behavior trail with a mild preference tilt.
                pool = sorted(tenant_books, key=lambda x: (len(fav.intersection(x[1])), rng.random()), reverse=True)
                for ei in range(args.events_per_user):
                    window = pool[:max(1, min(len(pool), 12 + ei % 15))]
                    work, _ = rng.choice(window)
                    event = weighted_event(rng)
                    created_at = now - timedelta(days=rng.uniform(0, 120), minutes=ei)
                    db.add(Activity(tenant_id=tenant_id, user_id=user.id, work_id=work.id, event_type=event,
                                    dwell_seconds=rng.randint(5, 1100) if event in ("view", "click", "start_reading", "finish_reading") else 0,
                                    created_at=created_at))
                    created["events"] += 1
                    if event == "rate":
                        exists = db.scalar(select(Rating.id).where(Rating.tenant_id == tenant_id, Rating.user_id == user.id, Rating.work_id == work.id))
                        if not exists:
                            db.add(Rating(tenant_id=tenant_id, user_id=user.id, work_id=work.id, value=rng.choice([2, 3, 4, 4, 5]), updated_at=created_at))
                            created["ratings"] += 1
                # Explicit recommendation feedback exists as a separate supervised signal.
                # A subset of recent events is marked as having appeared in a recommendation shelf.
                feedback_count = max(1, min(5, args.events_per_user // 12))
                for fi in range(feedback_count):
                    work, _ = rng.choice(tenant_books)
                    value = rng.choices([1, -1], weights=[0.78, 0.22], k=1)[0]
                    feedback_time = now - timedelta(days=rng.uniform(0, 30), minutes=fi)
                    request_id = f"seed-{slug}-{ui:04d}-{fi:03d}"
                    db.add(RecommendationImpression(tenant_id=tenant_id, user_id=user.id, work_id=work.id,
                        request_id=request_id, created_at=feedback_time))
                    db.add(RecommendationFeedback(tenant_id=tenant_id, user_id=user.id, work_id=work.id,
                        request_id=request_id, value=value, reason="synthetic_seed", created_at=feedback_time))
                    db.add(Activity(tenant_id=tenant_id, user_id=user.id, work_id=work.id,
                        event_type="recommendation_useful" if value > 0 else "recommendation_not_useful",
                        created_at=feedback_time))
                    created["recommendation_feedback"] += 1
            db.commit()
    print({"created": created, "seed": args.seed, "book_contents_created": False,
           "demo_password_configured": bool(args.password), "tenancy": "explicit tenant_id on all tenant-owned rows"})

if __name__ == "__main__": main()
