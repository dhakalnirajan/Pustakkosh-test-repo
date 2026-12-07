#!/usr/bin/env python3
"""SQS worker for tenant-owned metadata CSV imports from a configured S3 bucket.

IAM permissions should be limited to Receive/Delete/Get queue messages and s3:GetObject
on the configured bucket's tenants/*/imports/* key prefix. The API sends only a durable
job ID and tenant ID; this worker re-checks both against PostgreSQL before touching S3.
"""
from __future__ import annotations
import json, os, sys, tempfile, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "ml"))

import boto3
from sqlalchemy import or_, select, update
from app.config import settings
from app.db import SessionLocal
from app.models import MetadataImportJob, Tenant
from pustakosh_ml.import_catalog import import_rows

QUEUE_URL = os.environ.get("SQS_METADATA_IMPORT_QUEUE_URL", "")
BUCKET = os.environ.get("METADATA_IMPORT_BUCKET", "")
REGION = os.environ.get("AWS_REGION", settings.aws_region)
MAX_BYTES = int(os.environ.get("METADATA_IMPORT_MAX_BYTES", str(512 * 1024 * 1024)))
MAX_RECEIVES = int(os.environ.get("METADATA_IMPORT_MAX_RECEIVES", "5"))
POLL_SECONDS = min(20, max(1, int(os.environ.get("SQS_WAIT_SECONDS", "20"))))


def now_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def process_message(s3, body: dict, receive_count: int) -> bool:
    """Process one job. Return True to delete the SQS message, False to retry it."""
    try:
        job_id = int(body["job_id"])
        tenant_id = int(body["tenant_id"])
        if job_id <= 0 or tenant_id <= 0:
            raise ValueError("invalid job envelope")
    except (KeyError, ValueError, TypeError) as exc:
        print(f"discarding malformed metadata job envelope: {exc}", flush=True)
        return True

    with SessionLocal() as db:
        job = db.scalar(select(MetadataImportJob).where(
            MetadataImportJob.id == job_id,
            MetadataImportJob.tenant_id == tenant_id,
        ))
        if job is None:
            print(f"discarding missing/cross-tenant metadata job id={job_id}", flush=True)
            return True
        if job.status == "completed":
            return True
        tenant = db.scalar(select(Tenant).where(
            Tenant.id == tenant_id, Tenant.is_active.is_(True), Tenant.status == "active"
        ))
        if tenant is None:
            job.status = "failed"
            job.error_message = "Tenant is inactive or suspended"
            job.finished_at = now_utc()
            db.commit()
            return True
        expected_prefix = f"tenants/{tenant.slug}/imports/"
        if not job.s3_key.startswith(expected_prefix) or ".." in job.s3_key.split("/"):
            job.status = "failed"
            job.error_message = "Object key is outside the tenant import prefix"
            job.finished_at = now_utc()
            db.commit()
            return True
        # SQS is at-least-once. Claim the job with a conditional UPDATE so duplicate
        # deliveries cannot run the same import concurrently. Stale processing claims
        # can be recovered after a worker crash/visibility timeout.
        now = now_utc()
        stale_before = now - timedelta(hours=13)
        claim = db.execute(update(MetadataImportJob).where(
            MetadataImportJob.id == job_id,
            MetadataImportJob.tenant_id == tenant_id,
            or_(MetadataImportJob.status.in_(["queued", "retrying"]),
                (MetadataImportJob.status == "processing") & (MetadataImportJob.started_at < stale_before))
        ).values(status="processing", started_at=now, error_message=None))
        if claim.rowcount != 1:
            db.commit()
            # A different worker currently owns it; keep this delivery for a later
            # receive, when it can be acknowledged as completed or reclaimed if stale.
            return job.status != "processing"
        tenant_slug, object_key, source = tenant.slug, job.s3_key, job.source
        db.commit()

    try:
        head = s3.head_object(Bucket=BUCKET, Key=object_key)
        size = int(head.get("ContentLength", 0))
        if size <= 0 or size > MAX_BYTES:
            raise ValueError(f"CSV object size {size} is outside the allowed 1..{MAX_BYTES} byte range")
        with tempfile.TemporaryDirectory(prefix="pustakosh-sqs-import-") as temp_dir:
            os.chmod(temp_dir, 0o700)
            csv_path = Path(temp_dir) / "metadata.csv"
            s3.download_file(BUCKET, object_key, str(csv_path))
            stats = import_rows(csv_path, settings.database_url, tenant_slug=tenant_slug,
                                source=source, dry_run=False, batch_size=500)
        with SessionLocal() as db:
            job = db.scalar(select(MetadataImportJob).where(
                MetadataImportJob.id == job_id, MetadataImportJob.tenant_id == tenant_id
            ))
            if job is None:
                return True
            job.status = "completed"
            job.result = stats
            job.processed_rows = sum(int(value) for value in stats.values() if isinstance(value, int))
            job.finished_at = now_utc()
            db.commit()
        print(f"metadata import completed job_id={job_id} tenant_id={tenant_id} stats={stats}", flush=True)
        return True
    except Exception as exc:
        terminal = receive_count >= MAX_RECEIVES
        with SessionLocal() as db:
            job = db.scalar(select(MetadataImportJob).where(
                MetadataImportJob.id == job_id, MetadataImportJob.tenant_id == tenant_id
            ))
            if job is not None:
                job.status = "failed" if terminal else "retrying"
                job.error_message = f"{type(exc).__name__}: {str(exc)[:800]}"
                if terminal:
                    job.finished_at = now_utc()
                db.commit()
        print(f"metadata import {'failed' if terminal else 'will retry'} job_id={job_id}: {type(exc).__name__}", flush=True)
        return terminal


def main():
    if not QUEUE_URL or not BUCKET:
        raise SystemExit("SQS_METADATA_IMPORT_QUEUE_URL and METADATA_IMPORT_BUCKET are required")
    sqs = boto3.client("sqs", region_name=REGION)
    s3 = boto3.client("s3", region_name=REGION)
    print("Pustakosh metadata worker started", flush=True)
    while True:
        response = sqs.receive_message(
            QueueUrl=QUEUE_URL, MaxNumberOfMessages=5, WaitTimeSeconds=POLL_SECONDS,
            VisibilityTimeout=43200, AttributeNames=["ApproximateReceiveCount"],
        )
        for message in response.get("Messages", []):
            try:
                body = json.loads(message.get("Body", "{}"))
            except json.JSONDecodeError:
                body = {}
            count = int(message.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
            delete_message = process_message(s3, body, count)
            if delete_message:
                sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=message["ReceiptHandle"])
        time.sleep(0.1)


if __name__ == "__main__":
    main()
