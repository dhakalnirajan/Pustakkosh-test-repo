from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from app.db import Base, get_db, engine as app_engine
from app.main import app
from app.models import Tenant, User


def test_library_overview_returns_only_authenticated_users_shelf_items(tmp_path):
    test_engine = create_engine(
        f"sqlite:///{tmp_path / 'library-overview.db'}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def enable_foreign_keys(connection, _record):
        cursor = connection.cursor()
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

    app.dependency_overrides[get_db] = override_db
    Base.metadata.create_all(app_engine)
    try:
        with TestClient(app) as client:
            first = client.post("/api/v1/auth/register", json={
                "email": "shelf-owner@example.com",
                "password": "A long unique password 2026!",
                "display_name": "Shelf Owner",
                "tenant_slug": "public",
            })
            assert first.status_code == 201, first.text
            first_headers = {"Authorization": f"Bearer {first.json()['access_token']}"}

            with TestingSession() as db:
                owner = db.scalar(select(User).where(User.email == "shelf-owner@example.com"))
                owner.role = "tenant_admin"
                db.commit()

            created = client.post("/api/v1/catalog/works", headers=first_headers, json={
                "title": "The Long Way to a Small, Angry Planet",
                "authors": ["Becky Chambers"],
                "language": "en",
                "subjects": ["science fiction", "space opera"],
            })
            assert created.status_code == 201, created.text
            work_id = created.json()["id"]
            collection = client.post("/api/v1/collections", headers=first_headers, json={
                "name": "Comforting science fiction", "is_public": False,
            })
            assert collection.status_code == 201, collection.text
            assert client.post(
                f"/api/v1/collections/{collection.json()['id']}/items",
                headers=first_headers,
                json={"work_id": work_id},
            ).status_code == 201

            overview = client.get("/api/v1/library/overview", headers=first_headers)
            assert overview.status_code == 200, overview.text
            payload = overview.json()
            assert payload["total_items_returned"] == 1
            assert payload["items"][0]["book"]["id"] == work_id
            assert payload["items"][0]["collection_name"] == "Comforting science fiction"
            assert payload["collections"][0]["items_count"] == 1

            second = client.post("/api/v1/auth/register", json={
                "email": "another-reader@example.com",
                "password": "Another long password 2026!",
                "display_name": "Another Reader",
                "tenant_slug": "public",
            })
            assert second.status_code == 201, second.text
            second_headers = {"Authorization": f"Bearer {second.json()['access_token']}"}
            other_overview = client.get("/api/v1/library/overview", headers=second_headers)
            assert other_overview.status_code == 200, other_overview.text
            assert other_overview.json()["items"] == []
            assert other_overview.json()["collections"] == []
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
