from datetime import datetime, timedelta
import json
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app.db import Base
from app.models import Tenant, OutboxEvent
from scripts import metadata_outbox_dispatcher as dispatcher


class FakeSQS:
    def __init__(self):
        self.messages = []
    def send_message(self, **kwargs):
        self.messages.append(kwargs)


def test_dispatcher_is_explicitly_tenant_scoped_and_recovers_stale_claim(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'outbox.db'}", connect_args={"check_same_thread": False})
    @event.listens_for(engine, "connect")
    def enable_foreign_keys(conn, _record):
        conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    old = datetime.utcnow() - timedelta(minutes=20)
    with Session() as db:
        t1 = Tenant(slug="tenant-a", name="Tenant A", status="active", is_active=True)
        t2 = Tenant(slug="tenant-b", name="Tenant B", status="active", is_active=True)
        db.add_all([t1, t2]); db.flush()
        db.add_all([
            OutboxEvent(tenant_id=t1.id, event_type="metadata_import.requested", aggregate_type="metadata_import_job",
                        aggregate_id="11", payload={"job_id": 11, "tenant_id": t1.id}, status="pending"),
            OutboxEvent(tenant_id=t2.id, event_type="metadata_import.requested", aggregate_type="metadata_import_job",
                        aggregate_id="22", payload={"job_id": 22, "tenant_id": t2.id}, status="pending"),
            OutboxEvent(tenant_id=t1.id, event_type="metadata_import.requested", aggregate_type="metadata_import_job",
                        aggregate_id="12", payload={"job_id": 12, "tenant_id": t1.id}, status="publishing", claimed_at=old),
        ])
        t1_id, t2_id = t1.id, t2.id
        db.commit()
    monkeypatch.setattr(dispatcher, "SessionLocal", Session)
    monkeypatch.setattr(dispatcher.settings, "sqs_metadata_import_queue_url", "https://sqs.example.invalid/queue")
    fake = FakeSQS()
    assert dispatcher.dispatch_batch(t1_id, fake) == 2
    bodies = [json.loads(m["MessageBody"]) for m in fake.messages]
    assert {m["tenant_id"] for m in bodies} == {t1_id}
    assert {m["job_id"] for m in bodies} == {11, 12}
    with Session() as db:
        rows_a = db.scalars(select(OutboxEvent).where(OutboxEvent.tenant_id == t1_id)).all()
        rows_b = db.scalars(select(OutboxEvent).where(OutboxEvent.tenant_id == t2_id)).all()
        assert all(x.status == "published" for x in rows_a)
        assert len(rows_b) == 1 and rows_b[0].status == "pending"
