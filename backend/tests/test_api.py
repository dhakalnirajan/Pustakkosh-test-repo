from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from app.main import app
from app.db import Base,get_db,engine as app_engine
from app.models import Tenant,User
from app.security import hash_password
from app.schemas import WorkIn
from pydantic import ValidationError


def test_auth_catalog_and_collection_ownership(tmp_path):
    engine=create_engine(f"sqlite:///{tmp_path/'test.db'}",connect_args={"check_same_thread":False})
    Base.metadata.create_all(engine)
    TestingSession=sessionmaker(bind=engine,autoflush=False,autocommit=False)
    with TestingSession() as db:
        db.add_all([Tenant(slug="public",name="Public"),Tenant(slug="second",name="Second")]);db.commit()
    def override_db():
        db=TestingSession()
        try:yield db
        finally:db.close()
    Base.metadata.create_all(app_engine)
    app.dependency_overrides[get_db]=override_db
    try:
        with TestClient(app) as client:
            reg=client.post("/api/v1/auth/register",json={"email":"reader@example.com","password":"correct horse battery staple","display_name":"Reader","tenant_slug":"public"})
            assert reg.status_code==201,reg.text
            token=reg.json()["access_token"];headers={"Authorization":f"Bearer {token}"}
            me=client.get("/api/v1/auth/me",headers=headers)
            assert me.status_code==200 and me.json()["email"]=="reader@example.com"
            forbidden=client.post("/api/v1/catalog/works",headers=headers,json={"title":"Reader Work"})
            assert forbidden.status_code==403
            with TestingSession() as db:
                reader=db.query(User).filter_by(email="reader@example.com").one();reader.role="catalog_editor";db.commit()
            created=client.post("/api/v1/catalog/works",headers=headers,json={"title":"Test Work","author":"Test Author","language":"en","subjects":["science"]})
            assert created.status_code==201,created.text
            work_id=created.json()["id"]
            collection=client.post("/api/v1/collections",headers=headers,json={"name":"Science"})
            assert collection.status_code==201
            collection_id=collection.json()["id"]
            added=client.post(f"/api/v1/collections/{collection_id}/items",headers=headers,json={"work_id":work_id})
            assert added.status_code==201
            items=client.get(f"/api/v1/collections/{collection_id}/items",headers=headers)
            assert items.status_code==200 and items.json()[0]["id"]==work_id
            login=client.post("/api/v1/auth/login",json={"email":"reader@example.com","password":"correct horse battery staple"})
            assert login.status_code==200
            refresh=client.post("/api/v1/auth/refresh",json={"refresh_token":login.json()["refresh_token"]})
            assert refresh.status_code==200
            assert client.get("/api/v1/recommendations",headers=headers).status_code==200
            with TestingSession() as db:
                second=db.query(Tenant).filter_by(slug="second").one()
                other_user=User(tenant_id=second.id,email="other@example.com",password_hash=hash_password("another secure password 123"),display_name="Other")
                db.add(other_user);db.commit()
            blocked=client.post("/api/v1/auth/register",json={"email":"intruder@example.com","password":"another secure password 123","display_name":"Intruder","tenant_slug":"second"})
            assert blocked.status_code==403
            other=client.post("/api/v1/auth/login?tenant_slug=second",json={"email":"other@example.com","password":"another secure password 123"})
            other_headers={"Authorization":f"Bearer {other.json()['access_token']}"}
            assert client.get("/api/v1/collections",headers=other_headers).json()==[]
            assert client.get(f"/api/v1/collections/{collection_id}/items",headers=other_headers).status_code==404
    finally:
        app.dependency_overrides.clear();Base.metadata.drop_all(engine);engine.dispose()


def test_isbn13_checksum_validation():
    valid=WorkIn(title="ISBN test",isbn13="9780306406157")
    assert valid.isbn13=="9780306406157"
    try: WorkIn(title="ISBN test",isbn13="9780306406158")
    except ValidationError: return
    raise AssertionError("Invalid ISBN-13 checksum was accepted")
