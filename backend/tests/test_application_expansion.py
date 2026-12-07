from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.db import Base, get_db, engine as app_engine
from app.main import app
from app.models import Tenant, User, RefreshSession, MetadataImportJob, OutboxEvent
from app.config import settings


def test_reader_lifecycle_catalog_signals_and_collection_management(tmp_path, monkeypatch):
    test_engine = create_engine(f"sqlite:///{tmp_path / 'expanded.db'}", connect_args={"check_same_thread": False})
    @event.listens_for(test_engine, "connect")
    def enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    Base.metadata.create_all(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    with TestingSession() as db:
        db.add(Tenant(slug="public", name="Public catalog"))
        db.commit()

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    Base.metadata.create_all(app_engine)
    app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app) as client:
            created = client.post("/api/v1/auth/register", json={
                "email": "expanded@example.com",
                "password": "a secure password with 2026",
                "display_name": "Expanded Reader",
                "tenant_slug": "public",
            })
            assert created.status_code == 201, created.text
            tokens = created.json()
            headers = {"Authorization": f"Bearer {tokens['access_token']}"}

            # A refresh token is single-use; refreshing rotates the active credential.
            rotated = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
            assert rotated.status_code == 200, rotated.text
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
            replay = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
            assert replay.status_code == 401
            headers = {"Authorization": f"Bearer {rotated.json()['access_token']}"}

            # Refresh-token sessions are tenant-bound, listable, and individually revocable.
            sessions = client.get("/api/v1/auth/sessions", headers=headers)
            assert sessions.status_code == 200
            assert len(sessions.json()) >= 2
            assert any(item["revoked"] for item in sessions.json())

            with TestingSession() as db:
                reader = db.scalar(select(User).where(User.email == "expanded@example.com"))
                assert reader is not None
                reader_id = reader.id
                reader.role = "tenant_admin"
                db.commit()

            # The job and outbox event are committed atomically; an independent dispatcher publishes SQS.
            monkeypatch.setattr(settings, "sqs_metadata_import_queue_url", "https://sqs.example.invalid/queue")
            monkeypatch.setattr(settings, "metadata_import_bucket", "metadata-bucket")
            queued = client.post("/api/v1/admin/import-jobs", headers=headers, json={
                "s3_key": "tenants/public/imports/catalog.csv", "source": "openlibrary"
            })
            assert queued.status_code == 202, queued.text
            assert queued.json()["dispatch"] == "outbox_pending"
            assert client.get("/api/v1/admin/import-jobs", headers=headers).json()[0]["id"] == queued.json()["id"]
            with TestingSession() as db:
                import_job = db.scalar(select(MetadataImportJob).where(MetadataImportJob.id == queued.json()["id"], MetadataImportJob.tenant_id == 1))
                outbox = db.scalar(select(OutboxEvent).where(OutboxEvent.aggregate_id == str(queued.json()["id"]), OutboxEvent.tenant_id == 1))
                assert import_job is not None and import_job.status == "queued"
                assert outbox is not None and outbox.status == "pending"
            from scripts.metadata_outbox_dispatcher import dispatch_batch
            class FakeSQS:
                sent = []
                def send_message(self, **kwargs): self.sent.append(kwargs)
            fake_sqs = FakeSQS()
            monkeypatch.setattr("scripts.metadata_outbox_dispatcher.SessionLocal", TestingSession)
            assert dispatch_batch(1, fake_sqs) == 1
            assert len(fake_sqs.sent) == 1
            with TestingSession() as db:
                outbox = db.scalar(select(OutboxEvent).where(OutboxEvent.aggregate_id == str(queued.json()["id"]), OutboxEvent.tenant_id == 1))
                assert outbox.status == "published"

            second = client.post("/api/v1/auth/register", json={
                "email": "jit-reader@example.com", "password": "another secure password 2026", 
                "display_name": "JIT Reader", "tenant_slug": "public",
            })
            assert second.status_code == 201, second.text
            second_headers = {"Authorization": f"Bearer {second.json()['access_token']}"}
            grant = client.post("/api/v1/admin/jit-grants", headers=headers, json={
                "user_id": 2, "role": "catalog_editor", "duration_minutes": 30,
                "reason": "Temporary metadata correction task",
            })
            assert grant.status_code == 201, grant.text
            assert client.get("/api/v1/admin/jit-grants", headers=headers).status_code == 200
            effective_identity = client.get("/api/v1/auth/me", headers=second_headers)
            assert effective_identity.status_code == 200
            assert effective_identity.json()["role"] == "reader"
            assert effective_identity.json()["effective_role"] == "catalog_editor"
            jit_work = client.post("/api/v1/catalog/works", headers=second_headers, json={"title": "JIT Granted Work"})
            assert jit_work.status_code == 201, jit_work.text
            assert client.delete(f"/api/v1/admin/jit-grants/{grant.json()['id']}", headers=headers).status_code == 204
            denied_after_revoke = client.post("/api/v1/catalog/works", headers=second_headers, json={"title": "No Longer Authorized"})
            assert denied_after_revoke.status_code == 403

            work = client.post("/api/v1/catalog/works", headers=headers, json={
                "title": "The Structure of Scientific Revolutions",
                "authors": ["Thomas S. Kuhn"],
                "language": "en",
                "subjects": ["science", "history of science"],
                "editions": [{"publisher": "University Press", "publish_year": 1962, "page_count": 264}],
            })
            assert work.status_code == 201, work.text
            work_id = work.json()["id"]
            graph_neighbor = client.post("/api/v1/catalog/works", headers=headers, json={
                "title": "Science and the Structure of Knowledge",
                "authors": ["A. Researcher"],
                "language": "en",
                "subjects": ["science", "history of science"],
            })
            assert graph_neighbor.status_code == 201, graph_neighbor.text
            graph_neighbor_id = graph_neighbor.json()["id"]
            edition = client.post(f"/api/v1/catalog/works/{work_id}/editions", headers=headers, json={
                "isbn13": "9780306406157", "publisher": "University Press", "publish_year": 1962,
            })
            assert edition.status_code == 201, edition.text
            assert any(item["isbn13"] == "9780306406157" for item in edition.json()["editions"])
            duplicate_edition = client.post(f"/api/v1/catalog/works/{work_id}/editions", headers=headers, json={"isbn13": "9780306406157"})
            assert duplicate_edition.status_code == 409

            search = client.get("/api/v1/catalog/search?q=Kuhn&language=en&limit=10")
            assert search.status_code == 200, search.text
            assert search.json()["total"] == 1
            assert search.json()["items"][0]["authors"] == ["Thomas S. Kuhn"]
            assert "science" in search.json()["items"][0]["subjects"]

            # Search modes have explicit contracts: exact ISBN lookup works
            # without an embedding service; dense modes fail clearly on SQLite.
            author_search = client.get("/api/v1/catalog/search?q=Thomas&mode=lexical")
            assert author_search.status_code == 200, author_search.text
            assert author_search.json()["items"][0]["id"] == work_id
            exact_isbn = client.get("/api/v1/catalog/search?q=9780306406157&mode=exact")
            assert exact_isbn.status_code == 200, exact_isbn.text
            assert exact_isbn.json()["total"] == 1
            assert exact_isbn.json()["items"][0]["id"] == work_id
            semantic_unavailable = client.get("/api/v1/catalog/search?q=space+science&mode=semantic")
            assert semantic_unavailable.status_code == 503
            hybrid_unavailable = client.get("/api/v1/catalog/search?q=space+science&mode=hybrid")
            assert hybrid_unavailable.status_code == 503
            invalid_mode = client.get("/api/v1/catalog/search?q=Kuhn&mode=magical")
            assert invalid_mode.status_code == 422

            collection = client.post("/api/v1/collections", headers=headers, json={"name": "Science and method"})
            assert collection.status_code == 201
            collection_id = collection.json()["id"]
            add = client.post(f"/api/v1/collections/{collection_id}/items", headers=headers, json={"work_id": work_id})
            assert add.status_code == 201
            assert client.get("/api/v1/profiles/me/saved-ids", headers=headers).json() == [work_id]

            updated = client.patch(f"/api/v1/collections/{collection_id}", headers=headers, json={
                "name": "Science and history", "is_public": True,
            })
            assert updated.status_code == 200
            assert updated.json()["name"] == "Science and history"
            assert updated.json()["is_public"] is True
            public_lists = client.get("/api/v1/public/collections")
            assert public_lists.status_code == 200
            assert any(item["id"] == collection_id for item in public_lists.json())
            public_items = client.get(f"/api/v1/public/collections/{collection_id}/items")
            assert public_items.status_code == 200
            assert public_items.json()[0]["id"] == work_id

            assert client.post("/api/v1/ratings", headers=headers, json={"work_id": work_id, "value": 4.5}).status_code == 200
            assert client.get("/api/v1/ratings/me", headers=headers).json()[0]["value"] == 4.5
            progress = client.post(f"/api/v1/reading/{work_id}/progress", headers=headers, json={"percent": 35, "locator": "Page 92"})
            assert progress.status_code == 200
            assert client.get("/api/v1/reading/progress", headers=headers).json()[0]["percent"] == 35
            assert client.get("/api/v1/activities/me", headers=headers).status_code == 200

            # Unified interaction event stream updates an isolated current-state projection.
            like_event = {"work_id": work_id, "interaction_type": "like", "surface": "detail",
                          "idempotency_key": "test-like-event-key-0001"}
            accepted = client.post("/api/v1/feedback/events", headers=headers, json={"events": [like_event]})
            assert accepted.status_code == 202, accepted.text
            duplicate = client.post("/api/v1/feedback/events", headers=headers, json={"events": [like_event]})
            assert duplicate.status_code == 202 and duplicate.json()["duplicates"] == 1
            state = client.get(f"/api/v1/catalog/works/{work_id}/state", headers=headers)
            assert state.status_code == 200 and state.json()["is_liked"] is True
            assert state.json()["rating"] == 4.5
            # Clearing a rating and resetting progress must update the state
            # projection as well as append auditable events.
            assert client.delete(f"/api/v1/ratings/{work_id}", headers=headers).status_code == 204
            assert client.delete(f"/api/v1/reading/{work_id}/progress", headers=headers).status_code == 204
            cleared_state = client.get(f"/api/v1/catalog/works/{work_id}/state", headers=headers).json()
            assert cleared_state["rating"] is None
            assert cleared_state["progress"] == 0
            assert cleared_state["reading_status"] == "none"
            with TestingSession() as db:
                from app.models import UserBookInteraction, UserBookState
                assert db.query(UserBookInteraction).filter_by(user_id=reader_id, work_id=work_id, interaction_type="like").count() == 1
                assert db.query(UserBookState).filter_by(user_id=reader_id, work_id=work_id).count() == 1

            summary = client.get("/api/v1/profiles/me/summary", headers=headers)
            assert summary.json()["ratings"] == 0
            assert summary.json()["saved_books"] == 1
            assert summary.json()["reading_items"] == 0

            # Feedback must be tied to an actual, recent recommendation impression for this user.
            recommendations = client.get("/api/v1/recommendations", headers=headers)
            assert recommendations.status_code == 200, recommendations.text
            assert recommendations.json(), "A second tenant-local catalog item should be recommendable"
            recommended = recommendations.json()[0]
            forged = client.post("/api/v1/recommendations/feedback", headers=headers, json={
                "work_id": recommended["id"], "request_id": "forged-request-id", "value": 1, "reason": "useful",
            })
            assert forged.status_code == 404
            feedback = client.post("/api/v1/recommendations/feedback", headers=headers, json={
                "work_id": recommended["id"], "request_id": recommended["recommendation_request_id"],
                "value": 1, "reason": "useful",
            })
            assert feedback.status_code == 201, feedback.text
            duplicate_feedback = client.post("/api/v1/recommendations/feedback", headers=headers, json={
                "work_id": recommended["id"], "request_id": recommended["recommendation_request_id"],
                "value": 1, "reason": "useful",
            })
            assert duplicate_feedback.status_code == 409

            graph = client.get(f"/api/v1/graph/works/{work_id}")
            assert graph.status_code == 200  # public graph is guest-accessible
            assert graph.json()["center"]["id"] == work_id
            graph_item = next(item for item in graph.json()["neighbors"] if item["id"] == graph_neighbor_id)
            assert graph_item["authors"] == ["A. Researcher"]

            # First-party reviews and comments are tenant-scoped and invisible
            # publicly until a tenant moderator explicitly approves them.
            from app.schemas import ReviewCreateIn, ReviewUpdateIn
            assert ReviewCreateIn(work_id=work_id, title="Good", body="A useful review with enough detail.").title == "Good"
            try:
                ReviewCreateIn(work_id=work_id, body="          ")
                raise AssertionError("Whitespace-only reviews must be rejected")
            except Exception as exc:
                assert "Review" in str(exc) or "blank" in str(exc)
            try:
                ReviewUpdateIn(body=None)
                raise AssertionError("A review body cannot be cleared")
            except Exception as exc:
                assert "cannot be cleared" in str(exc)
            submitted_review = client.post("/api/v1/reviews", headers=headers, json={
                "work_id": work_id, "title": "A foundational text",
                "body": "A useful and influential account of scientific change.",
                "rating": 4.5, "contains_spoilers": False,
            })
            assert submitted_review.status_code == 201, submitted_review.text
            review_id = submitted_review.json()["id"]
            assert submitted_review.json()["moderation_status"] == "pending"
            assert client.get(f"/api/v1/catalog/works/{work_id}/state", headers=headers).json()["rating"] == 4.5
            assert client.get(f"/api/v1/catalog/works/{work_id}/reviews").json()["total"] == 0
            assert client.get("/api/v1/reviews/me", headers=headers).json()[0]["id"] == review_id
            assert client.get("/api/v1/admin/reviews", headers=second_headers).status_code == 403
            review_queue = client.get("/api/v1/admin/reviews", headers=headers)
            assert review_queue.status_code == 200 and review_queue.json()["total"] == 1
            approved_review = client.patch(f"/api/v1/admin/reviews/{review_id}/moderation", headers=headers,
                                           json={"moderation_status": "approved", "reason": "Meets publication policy"})
            assert approved_review.status_code == 200, approved_review.text
            public_reviews = client.get(f"/api/v1/catalog/works/{work_id}/reviews")
            assert public_reviews.status_code == 200 and public_reviews.json()["total"] == 1
            assert public_reviews.json()["average_rating"] == 4.5 and public_reviews.json()["rating_count"] == 1
            review_comment = client.post(f"/api/v1/reviews/{review_id}/comments", headers=second_headers,
                                         json={"body": "I found the historical context especially useful."})
            assert review_comment.status_code == 201, review_comment.text
            comment_id = review_comment.json()["id"]
            assert client.get(f"/api/v1/reviews/{review_id}/comments").json()["total"] == 0
            comment_queue = client.get("/api/v1/admin/review-comments", headers=headers)
            assert comment_queue.status_code == 200 and comment_queue.json()["total"] == 1
            approved_comment = client.patch(f"/api/v1/admin/review-comments/{comment_id}/moderation", headers=headers,
                                             json={"moderation_status": "approved"})
            assert approved_comment.status_code == 200, approved_comment.text
            public_comments = client.get(f"/api/v1/reviews/{review_id}/comments")
            assert public_comments.status_code == 200 and public_comments.json()["total"] == 1
            assert public_comments.json()["items"][0]["display_name"] == "JIT Reader"
            assert client.patch(f"/api/v1/reviews/{review_id}", headers=second_headers,
                                json={"body": "Trying to edit another reader's review."}).status_code == 404
            edited_review = client.patch(f"/api/v1/reviews/{review_id}", headers=headers,
                                         json={"body": "An updated and still useful account of scientific change.", "rating": None})
            assert edited_review.status_code == 200 and edited_review.json()["moderation_status"] == "pending"
            assert client.get(f"/api/v1/catalog/works/{work_id}/state", headers=headers).json()["rating"] is None
            assert client.get(f"/api/v1/catalog/works/{work_id}/reviews").json()["total"] == 0
            assert client.patch(f"/api/v1/admin/reviews/{review_id}/moderation", headers=headers,
                                json={"moderation_status": "approved"}).status_code == 200
            assert client.delete(f"/api/v1/review-comments/{comment_id}", headers=second_headers).status_code == 204
            assert client.get(f"/api/v1/reviews/{review_id}/comments").json()["total"] == 0
            assert client.delete(f"/api/v1/reviews/{review_id}", headers=headers).status_code == 204
            assert client.get(f"/api/v1/catalog/works/{work_id}/reviews").json()["total"] == 0

            assert client.delete(f"/api/v1/collections/{collection_id}", headers=headers).status_code == 204

            # Access tokens are bound to their refresh-session JTI; revoking a
            # session or logging out all sessions invalidates access immediately.
            second_sessions = client.get("/api/v1/auth/sessions", headers=second_headers)
            active_second_session = next(item for item in second_sessions.json() if item["active"])
            assert client.delete(f"/api/v1/auth/sessions/{active_second_session['id']}", headers=second_headers).status_code == 204
            assert client.get("/api/v1/auth/me", headers=second_headers).status_code == 401
            second_login = client.post("/api/v1/auth/login?tenant_slug=public", json={
                "email": "jit-reader@example.com", "password": "another secure password 2026",
            })
            assert second_login.status_code == 200
            second_reauthenticated_headers = {"Authorization": f"Bearer {second_login.json()['access_token']}"}
            assert client.post("/api/v1/auth/logout-all", headers=second_reauthenticated_headers).status_code == 204
            assert client.get("/api/v1/auth/me", headers=second_reauthenticated_headers).status_code == 401

            logout = client.post("/api/v1/auth/logout", headers=headers, json={"refresh_token": rotated.json()["refresh_token"]})
            assert logout.status_code == 204
            revoked = client.post("/api/v1/auth/refresh", json={"refresh_token": rotated.json()["refresh_token"]})
            assert revoked.status_code == 401
            relogin = client.post("/api/v1/auth/login?tenant_slug=public", json={
                "email": "expanded@example.com", "password": "a secure password with 2026",
            })
            assert relogin.status_code == 200
            reauthenticated_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}

            deleted = client.request("DELETE", "/api/v1/auth/me", headers=reauthenticated_headers, json={"password": "a secure password with 2026"})
            assert deleted.status_code == 204
            with TestingSession() as db:
                assert db.scalar(select(User).where(User.email == "expanded@example.com")) is None
                assert db.scalars(select(RefreshSession).where(RefreshSession.user_id == reader_id)).all() == []
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(test_engine)
        test_engine.dispose()

