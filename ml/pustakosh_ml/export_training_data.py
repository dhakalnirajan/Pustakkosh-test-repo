"""Tenant-scoped, immutable export with mandatory HMAC pseudonymization.

PostgreSQL uses native COPY (SELECT ... WHERE tenant_id = <validated integer>) so
bulk training reads are database exports, not application-side ORM table scans.
SQLite is provided only for local development and tests. No book-content columns
are selected.
"""
from __future__ import annotations
import argparse, csv, hashlib, hmac, json, os, re, shutil, tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
from sqlalchemy import create_engine, text

CATALOG_COLUMNS = ["tenant_id", "work_id", "title", "description", "language", "subjects", "cover_url", "authors"]
INTERACTION_COLUMNS = ["tenant_id", "user_id", "work_id", "event_type", "dwell_seconds", "rating_value", "timestamp"]


class ExportAdapter(Protocol):
    def validate_tenant(self, tenant_id: int) -> None: ...
    def export_raw(self, tenant_id: int, catalog_path: Path, interactions_path: Path) -> None: ...
    def close(self) -> None: ...


class PostgresCopyAdapter:
    """Native PostgreSQL COPY to a private staging directory; all queries are tenant-predicated."""
    def __init__(self, database_url: str):
        if not database_url.startswith("postgresql"):
            raise ValueError("PostgresCopyAdapter requires a PostgreSQL URL")
        self.engine = create_engine(database_url, pool_pre_ping=True)

    def validate_tenant(self, tenant_id: int) -> None:
        with self.engine.connect() as conn:
            row = conn.execute(text("SELECT id FROM tenants WHERE id=:tenant_id AND is_active=TRUE AND status='active'"), {"tenant_id": tenant_id}).first()
            if row is None:
                raise ValueError("Tenant does not exist or is not active")

    def _copy(self, query: str, output: Path) -> None:
        raw = self.engine.raw_connection()
        try:
            cur = raw.cursor()
            try:
                with cur.copy(f"COPY ({query}) TO STDOUT WITH (FORMAT CSV, HEADER TRUE)") as copy:
                    with output.open("wb") as stream:
                        for chunk in copy:
                            stream.write(chunk)
            finally:
                cur.close()
        finally:
            raw.close()

    def export_raw(self, tenant_id: int, catalog_path: Path, interactions_path: Path) -> None:
        # tenant_id is parsed as int; interpolating this single numeric value avoids unsafe SQL literals.
        tid = int(tenant_id)
        catalog_sql = f"""SELECT w.tenant_id, w.id AS work_id, w.title, COALESCE(w.description,'') AS description,
            COALESCE(w.language,'') AS language, COALESCE(w.subjects,'') AS subjects,
            COALESCE(w.cover_url,'') AS cover_url,
            COALESCE((SELECT string_agg(a.name, ' | ' ORDER BY a.name) FROM work_authors wa
                      JOIN authors a ON a.id=wa.author_id AND a.tenant_id=w.tenant_id WHERE wa.work_id=w.id), '') AS authors
            FROM works w WHERE w.tenant_id={tid}
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id
                          AND sr.work_id=w.id AND sr.training_allowed=TRUE)
            ORDER BY w.id"""
        events_sql = f"""SELECT a.tenant_id, a.user_id, a.work_id, a.event_type, a.dwell_seconds,
                NULL::double precision AS rating_value, a.created_at AS timestamp
            FROM activities a JOIN users u ON u.id=a.user_id JOIN works w ON w.id=a.work_id
            WHERE a.tenant_id={tid} AND u.tenant_id={tid} AND w.tenant_id={tid}
              AND a.event_type NOT IN ('rate','recommendation_useful','recommendation_not_useful')
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=TRUE)
            UNION ALL
            SELECT r.tenant_id, r.user_id, r.work_id, 'rate' AS event_type, 0 AS dwell_seconds,
                r.value AS rating_value, r.updated_at AS timestamp
            FROM ratings r JOIN users u ON u.id=r.user_id JOIN works w ON w.id=r.work_id
            WHERE r.tenant_id={tid} AND u.tenant_id={tid} AND w.tenant_id={tid}
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=TRUE)
            UNION ALL
            SELECT f.tenant_id, f.user_id, f.work_id,
                CASE WHEN f.value > 0 THEN 'recommendation_useful' ELSE 'recommendation_not_useful' END AS event_type,
                0 AS dwell_seconds, f.value::double precision AS rating_value, f.created_at AS timestamp
            FROM recommendation_feedback f JOIN users u ON u.id=f.user_id JOIN works w ON w.id=f.work_id
            WHERE f.tenant_id={tid} AND u.tenant_id={tid} AND w.tenant_id={tid}
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=TRUE)
            ORDER BY timestamp"""
        self._copy(catalog_sql, catalog_path)
        self._copy(events_sql, interactions_path)

    def close(self):
        self.engine.dispose()


class SQLiteStreamingAdapter:
    """Local-only compatibility adapter. It still requires explicit tenant predicates."""
    def __init__(self, database_url: str):
        self.engine = create_engine(database_url, pool_pre_ping=True)

    def validate_tenant(self, tenant_id: int) -> None:
        with self.engine.connect() as conn:
            if conn.execute(text("SELECT id FROM tenants WHERE id=:tenant_id AND is_active=1 AND status='active'"), {"tenant_id": tenant_id}).first() is None:
                raise ValueError("Tenant does not exist or is not active")

    def _write_query(self, conn, query: str, params: dict, output: Path, columns: list[str]):
        result = conn.execution_options(stream_results=True).execute(text(query), params)
        with output.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f); writer.writerow(columns)
            for row in result:
                writer.writerow(list(row))

    def export_raw(self, tenant_id: int, catalog_path: Path, interactions_path: Path) -> None:
        catalog_q = """SELECT w.tenant_id,w.id AS work_id,w.title,COALESCE(w.description,''),COALESCE(w.language,''),
            COALESCE(w.subjects,''),COALESCE(w.cover_url,''),
            COALESCE((SELECT group_concat(a.name, ' | ') FROM work_authors wa JOIN authors a ON a.id=wa.author_id AND a.tenant_id=w.tenant_id WHERE wa.work_id=w.id),'')
            FROM works w WHERE w.tenant_id=:tenant_id AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=1) ORDER BY w.id"""
        events_q = """SELECT a.tenant_id,a.user_id,a.work_id,a.event_type,a.dwell_seconds,NULL AS rating_value,a.created_at
            FROM activities a JOIN users u ON u.id=a.user_id JOIN works w ON w.id=a.work_id
            WHERE a.tenant_id=:tenant_id AND u.tenant_id=:tenant_id AND w.tenant_id=:tenant_id
              AND a.event_type NOT IN ('rate','recommendation_useful','recommendation_not_useful')
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=1)
            UNION ALL SELECT r.tenant_id,r.user_id,r.work_id,'rate',0,r.value,r.updated_at
            FROM ratings r JOIN users u ON u.id=r.user_id JOIN works w ON w.id=r.work_id
            WHERE r.tenant_id=:tenant_id AND u.tenant_id=:tenant_id AND w.tenant_id=:tenant_id
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=1)
            UNION ALL SELECT f.tenant_id,f.user_id,f.work_id,CASE WHEN f.value>0 THEN 'recommendation_useful' ELSE 'recommendation_not_useful' END,
                0,f.value,f.created_at FROM recommendation_feedback f JOIN users u ON u.id=f.user_id JOIN works w ON w.id=f.work_id
            WHERE f.tenant_id=:tenant_id AND u.tenant_id=:tenant_id AND w.tenant_id=:tenant_id
              AND EXISTS (SELECT 1 FROM source_records sr WHERE sr.tenant_id=w.tenant_id AND sr.work_id=w.id AND sr.training_allowed=1)
            ORDER BY 7"""
        with self.engine.connect() as conn:
            self._write_query(conn, catalog_q, {"tenant_id": tenant_id}, catalog_path, CATALOG_COLUMNS)
            self._write_query(conn, events_q, {"tenant_id": tenant_id}, interactions_path, INTERACTION_COLUMNS)

    def close(self):
        self.engine.dispose()


class HMACRedactor:
    def __init__(self, key: str):
        if len(key.encode()) < 32:
            raise ValueError("DATASET_PSEUDONYMIZATION_KEY must be at least 32 bytes")
        self.key = key.encode()
    def redact(self, kind: str, raw_value: object) -> str:
        digest = hmac.new(self.key, f"pustakosh:v1:{kind}:{raw_value}".encode(), hashlib.sha256).hexdigest()
        return f"{kind}_{digest[:24]}"
    def key_fingerprint(self) -> str:
        return hashlib.sha256(self.key).hexdigest()[:16]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _pseudonymize_csv(source: Path, target: Path, pseudonymizer: HMACRedactor, columns: list[str]) -> int:
    rows = 0
    with source.open("r", encoding="utf-8-sig", newline="") as src, target.open("w", encoding="utf-8", newline="") as dst:
        reader = csv.DictReader(src)
        writer = csv.DictWriter(dst, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in reader:
            row["tenant_id"] = pseudonymizer.redact("tenant", row["tenant_id"])
            if "user_id" in row and row.get("user_id") not in (None, ""):
                row["user_id"] = pseudonymizer.redact("user", row["user_id"])
            if row.get("work_id") not in (None, ""):
                row["work_id"] = pseudonymizer.redact("work", row["work_id"])
            writer.writerow(row); rows += 1
    return rows


def export_tenant(database_url: str, tenant_id: int, output_root: str | Path, version: str | None = None) -> Path:
    if int(tenant_id) <= 0:
        raise ValueError("--tenant-id must be a positive integer")
    key = os.environ.get("DATASET_PSEUDONYMIZATION_KEY", "")
    redactor = HMACRedactor(key)
    adapter: ExportAdapter = PostgresCopyAdapter(database_url) if database_url.startswith("postgresql") else SQLiteStreamingAdapter(database_url)
    version = version or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", version) or ".." in version:
        raise ValueError("Version must be a short filesystem-safe identifier")
    try:
        adapter.validate_tenant(int(tenant_id))
        tenant_pseudo = redactor.redact("tenant", tenant_id)
        root = Path(output_root).resolve()
        root.mkdir(parents=True, exist_ok=True)
        tenant_dir = root / tenant_pseudo
        tenant_dir.mkdir(parents=True, exist_ok=True)
        final_dir = tenant_dir / version
        if final_dir.exists():
            raise FileExistsError(f"Immutable dataset version already exists: {final_dir}")
        staging = tenant_dir / f".{version}.{os.getpid()}.staging"
        if staging.exists():
            raise FileExistsError(f"Export staging path already exists: {staging}")
        staging.mkdir(mode=0o700)
        try:
            with tempfile.TemporaryDirectory(prefix="pustakosh-raw-export-") as temp:
                os.chmod(temp, 0o700)
                temp_dir = Path(temp)
                raw_catalog = temp_dir / "catalog.raw.csv"
                raw_interactions = temp_dir / "interactions.raw.csv"
                adapter.export_raw(int(tenant_id), raw_catalog, raw_interactions)
                catalog_rows = _pseudonymize_csv(raw_catalog, staging / "catalog.csv", redactor, CATALOG_COLUMNS)
                interaction_rows = _pseudonymize_csv(raw_interactions, staging / "interactions.csv", redactor, INTERACTION_COLUMNS)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
        manifest = {
            "dataset_name": "pustakosh-tenant-training-export", "schema_version": 3,
            "version": version, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "tenant_pseudonym": tenant_pseudo, "tenant_id_redacted": True,
            "pseudonymization": {"algorithm": "HMAC-SHA256", "namespace_version": "pustakosh:v1", "key_fingerprint": redactor.key_fingerprint()},
            "catalog_rows": catalog_rows, "interaction_rows": interaction_rows,
            "catalog_sha256": _sha256(staging / "catalog.csv"),
            "interactions_sha256": _sha256(staging / "interactions.csv"),
            "columns": {"catalog": CATALOG_COLUMNS, "interactions": INTERACTION_COLUMNS},
            "data_classification": "pseudonymized-reader-behavior-and-public-book-metadata",
            "full_book_files_included": False,
            "includes_recommendation_feedback": True,
            "metadata_training_authorized": True,
            "metadata_training_permission": "only works with a tenant-matched source_records.training_allowed=true",
            "catalog_exclusion_policy": "works without explicit source training permission are excluded from catalog and interaction exports",
            "deduplicated_signal_sources": ["activities excluding mirrored rate/feedback", "ratings", "recommendation_feedback"],
            "split_policy": "performed by model notebook; user-grouped temporal split required",
        }
        (staging / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        staging.rename(final_dir)
        latest = tenant_dir / "latest"
        tmp_link = tenant_dir / f".latest.{os.getpid()}.tmp"
        tmp_link.unlink(missing_ok=True)
        tmp_link.symlink_to(version, target_is_directory=True)
        os.replace(tmp_link, latest)
        manifests = root / "manifests"
        manifests.mkdir(exist_ok=True)
        manifest_name = f"{tenant_pseudo}_{version}.json"
        (manifests / manifest_name).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return final_dir
    finally:
        adapter.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL"), required=not bool(os.environ.get("DATABASE_URL")))
    parser.add_argument("--tenant-id", type=int, required=True, help="Operator-supplied tenant ID; all export queries include this predicate")
    parser.add_argument("--output-root", default="ml/notebooks/datasets")
    parser.add_argument("--version", default=None, help="Optional immutable version; defaults to UTC timestamp")
    args = parser.parse_args()
    out = export_tenant(args.database_url, args.tenant_id, args.output_root, args.version)
    print(json.dumps({"export_path": str(out), "manifest": str(out / "manifest.json"), "latest": str(out.parent / "latest"), "book_files_exported": False}, indent=2))
