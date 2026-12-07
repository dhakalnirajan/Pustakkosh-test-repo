#!/usr/bin/env python3
"""Publish tenant-scoped transactional outbox rows to the configured SQS queue.

Run one dispatcher per tenant (`--tenant-id` is mandatory). Claims are recoverable
if the process dies; duplicate SQS delivery is safe because the consumer rechecks
and conditionally claims the tenant-owned MetadataImportJob row.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import boto3
from sqlalchemy import and_, or_, select, update
from app.config import settings
from app.db import SessionLocal
from app.models import MetadataImportJob, OutboxEvent


def now_utc() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def dispatch_batch(tenant_id: int, sqs_client, *, batch_size: int = 20,
                   max_attempts: int = 8, stale_minutes: int = 10) -> int:
    """Dispatch one bounded batch for exactly one explicit tenant. Returns successes."""
    if not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("A positive explicit tenant_id is required")
    queue_url = settings.sqs_metadata_import_queue_url
    if not queue_url:
        raise RuntimeError("SQS_METADATA_IMPORT_QUEUE_URL is required")
    now = now_utc()
    stale_before = now - timedelta(minutes=stale_minutes)
    eligible = or_(
        OutboxEvent.status == "pending",
        and_(OutboxEvent.status == "publishing", OutboxEvent.claimed_at < stale_before),
    )
    with SessionLocal() as db:
        event_ids = db.scalars(
            select(OutboxEvent.id)
            .where(OutboxEvent.tenant_id == tenant_id, OutboxEvent.event_type == "metadata_import.requested", eligible)
            .order_by(OutboxEvent.created_at, OutboxEvent.id)
            .limit(max(1, min(batch_size, 100)))
        ).all()

    published = 0
    for event_id in event_ids:
        payload: dict = {}
        attempt_number = 0
        with SessionLocal() as db:
            event = db.scalar(select(OutboxEvent).where(
                OutboxEvent.id == event_id, OutboxEvent.tenant_id == tenant_id
            ))
            if event is None:
                continue
            claim = db.execute(
                update(OutboxEvent)
                .where(OutboxEvent.id == event_id, OutboxEvent.tenant_id == tenant_id, eligible)
                .values(status="publishing", claimed_at=now, attempts=OutboxEvent.attempts + 1)
            )
            if claim.rowcount != 1:
                db.rollback()
                continue
            payload = dict(event.payload or {})
            attempt_number = int(event.attempts or 0) + 1
            db.commit()

        try:
            # Validate the durable envelope again; never accept a tenant supplied by a caller.
            job_id = int(payload.get("job_id", 0))
            payload_tenant_id = int(payload.get("tenant_id", 0))
            if job_id <= 0 or payload_tenant_id != tenant_id:
                raise ValueError("outbox payload does not match dispatcher tenant scope")
            sqs_client.send_message(
                QueueUrl=queue_url,
                MessageBody=json.dumps({"job_id": job_id, "tenant_id": tenant_id}, separators=(",", ":")),
            )
        except Exception as exc:
            terminal = attempt_number >= max_attempts
            with SessionLocal() as db:
                db.execute(update(OutboxEvent).where(
                    OutboxEvent.id == event_id, OutboxEvent.tenant_id == tenant_id,
                    OutboxEvent.status == "publishing",
                ).values(status="dead" if terminal else "pending", claimed_at=None,
                         last_error=f"{type(exc).__name__}: dispatch failed"))
                if terminal and payload.get("job_id"):
                    db.execute(update(MetadataImportJob).where(
                        MetadataImportJob.id == int(payload["job_id"]),
                        MetadataImportJob.tenant_id == tenant_id,
                        MetadataImportJob.status == "queued",
                    ).values(status="failed", error_message="Queue dispatch exhausted retry budget",
                             finished_at=now_utc()))
                db.commit()
            continue

        with SessionLocal() as db:
            db.execute(update(OutboxEvent).where(
                OutboxEvent.id == event_id, OutboxEvent.tenant_id == tenant_id,
                OutboxEvent.status == "publishing",
            ).values(status="published", claimed_at=None, published_at=now_utc(), last_error=None))
            db.commit()
        published += 1
    return published


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant-id", type=int, default=int(os.environ.get("METADATA_IMPORT_TENANT_ID", "0")),
                        help="Required numeric tenant registry ID; each dispatcher is scoped to one tenant")
    parser.add_argument("--once", action="store_true", help="Dispatch a single bounded batch and exit")
    parser.add_argument("--poll-seconds", type=float, default=float(os.environ.get("OUTBOX_POLL_SECONDS", "2")))
    args = parser.parse_args()
    if args.tenant_id <= 0:
        parser.error("--tenant-id (or METADATA_IMPORT_TENANT_ID) is required and must be positive")
    if not settings.sqs_metadata_import_queue_url:
        parser.error("SQS_METADATA_IMPORT_QUEUE_URL is required")
    client = boto3.client("sqs", region_name=settings.aws_region)
    print("Pustakosh transactional outbox dispatcher started", flush=True)
    while True:
        count = dispatch_batch(args.tenant_id, client)
        if count:
            print(f"published {count} outbox message(s)", flush=True)
        if args.once:
            return
        time.sleep(max(0.25, min(args.poll_seconds, 30)))


if __name__ == "__main__":
    main()
