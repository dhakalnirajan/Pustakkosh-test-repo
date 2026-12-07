# Metadata acquisition, normalization and training data

## Data boundary

The import subsystem stores bibliographic metadata only: work titles, descriptions, authors, subject labels, language, editions, ISBN-10/13, publisher, publication year, page count, format, cover-image references and source provenance. It does not fetch full book text, PDFs, EPUBs, scans, page images or reader-selected local files. Metadata and covers still require source-specific attribution, license and terms review.

## Open Library monthly dump acquisition

The fetcher downloads only the official work, edition and author dump files. It requires a contact identifier for its User-Agent, supports byte-range resume using HTTP validators, checks the gzip signature/length and writes under `data/raw/openlibrary/`.

```bash
export OPENLIBRARY_CONTACT='ops@example.org'
python scripts/fetch_metadata_dumps.py \
  --kinds works editions authors \
  --output data/raw/openlibrary
```

The files can be multiple gigabytes. Confirm available disk space, source terms and current dump documentation before starting. The fetcher does not begin imports or silently create a tenant.

## Import fetched metadata into a provisioned tenant

The separate importer parses/joins the downloaded dumps into a temporary metadata CSV, then calls the tenant-scoped catalog importer. The intermediate CSV is temporary and deleted at the end of the run.

```bash
export DATABASE_URL='postgresql+psycopg://USER:PASSWORD@DB_HOST:5432/pustakosh?sslmode=require'
python scripts/import_metadata_dumps.py \
  --tenant public \
  --raw-dir data/raw/openlibrary \
  --source openlibrary-monthly \
  --limit 10000 --dry-run

# Remove --limit and --dry-run after checking the reported import plan.
python scripts/import_metadata_dumps.py \
  --tenant public --raw-dir data/raw/openlibrary --source openlibrary-monthly
```

`ml/pustakosh_ml/import_catalog.py` rejects an unknown/inactive/suspended tenant and uses explicit `tenant_id` predicates for source record, work, ISBN/edition, author and work-author checks. It deduplicates by stable source identifiers, then ISBN and finally normalized title as a weaker fallback. It fills missing metadata without overwriting curated fields and preserves `SourceRecord` payload hashes/provenance. This is not complete multilingual entity resolution: translation relationships, pseudonyms, alternate titles/transliterations, series and title collisions need editorial adjudication.

For API discovery sources, a separate metadata-only command can fetch from Open Library Search and Google Books:

```bash
PYTHONPATH=ml python -m pustakosh_ml.ingest_api \
  --query 'language:ne' --query 'language:hi' \
  --query 'subject:literature' --output data/raw/api_metadata.csv

python -m pustakosh_ml.import_catalog \
  --input data/raw/api_metadata.csv --database-url "$DATABASE_URL" \
  --tenant public --source api-discovery
```

Review query volume, attribution, quotas and provider terms. Never pass a user-provided arbitrary URL to a server-side metadata fetcher. Cover URLs are HTTPS-only and restricted to an allowlist; the API does not proxy or fetch arbitrary cover URLs.

## Asynchronous tenant import (SQS + S3)

The FastAPI API supports a tenant-scoped CSV import job. An editor/admin submits only an S3 object key; the bucket is configured on the server and the caller cannot select a bucket or tenant ID. The accepted object key must be under `tenants/<tenant-slug>/imports/`. The API writes `MetadataImportJob` and `OutboxEvent` in the same PostgreSQL transaction, with a tenant-scoped audit event. A dispatcher configured for one explicit numeric tenant ID publishes `{job_id, tenant_id}` to SQS. The worker rechecks job ownership and tenant status, verifies the exact tenant prefix, checks object size, downloads to a mode-700 temporary directory and calls the idempotent metadata importer.

Configure the API with `SQS_METADATA_IMPORT_QUEUE_URL`, `METADATA_IMPORT_BUCKET`, and `AWS_REGION`. Configure worker IAM with only receive/delete on the selected SQS queue and `s3:GetObject` on the selected bucket's `tenants/*/imports/*` prefix. Prefer IAM roles/IRSA over long-lived static AWS keys. Configure an SQS redrive/DLQ policy and set `METADATA_IMPORT_MAX_RECEIVES` consistently with that policy. The worker's job status is visible through `/api/v1/admin/import-jobs`. The outbox survives API process failure between database commit and queue publication; stale dispatcher claims are recoverable. A crash after SQS accepts a message but before the outbox is marked published can still create a duplicate, which the worker absorbs using its conditional job claim. The outbox is durable across an API crash; a dispatcher is configured with an explicit numeric tenant ID, and duplicate message delivery is absorbed by a conditional job claim in the worker.

```bash
# Docker dispatcher + worker profile (one dispatcher per tenant ID)
METADATA_IMPORT_TENANT_ID=17 \
SQS_METADATA_IMPORT_QUEUE_URL='https://sqs.REGION.amazonaws.com/ACCOUNT/QUEUE' \
METADATA_IMPORT_BUCKET='pustakosh-metadata-imports' \
docker compose --profile queue up --build -d metadata-dispatcher metadata-worker

# Or without Docker (requires .env.local and AWS workload credentials)
PUSTAKOSH_ENV_FILE=.env.local ./scripts/run_local_metadata_dispatcher.sh  # per explicit tenant ID
PUSTAKOSH_ENV_FILE=.env.local ./scripts/run_local_metadata_worker.sh
```

This queue currently processes metadata CSV imports only. It is a real SQS/S3 worker path, not a generic Kafka/Flink/RisingWave streaming system. Future enrichment job types should use allowlisted provider adapters and the same durable-job/tenant ownership contract; they should not accept arbitrary URLs.

## Seed realistic multi-tenant fixtures

```bash
python scripts/generate_seed_data.py \
  --tenants 4 --users-per-tenant 36 --books-per-tenant 120 --events-per-user 30
```

The seed generator writes to `DATABASE_URL` after migrations. It creates distinct tenant catalogs, user accounts, author rows, preferences, collections, activities, ratings and explicit recommendation feedback. User IDs/email addresses are synthetic `.example.invalid` records; default seed passwords are random and are not provided for login. Existing synthetic tenants are skipped (non-destructive). Do not blend synthetic interactions into real model training without an explicit experimental label.

## The dataset pipeline: exactly three operations

The model dataset workflow intentionally exposes only these three user-facing operations:

1. `scripts/generate_seed_data.py`: synthetic tenant fixtures (optional; not production evidence).
2. `scripts/export_training_data.py`: one explicit tenant-scoped immutable export.
3. `scripts/load_training_export.py`: validate/load one immutable export for experiments.

Example:

```bash
export DATABASE_URL='postgresql+psycopg://READ_ONLY_EXPORT_USER:PASSWORD@DB_HOST:5432/pustakosh?sslmode=require'
export DATASET_PSEUDONYMIZATION_KEY="$(openssl rand -hex 32)"
python scripts/export_training_data.py --tenant-id 17
python scripts/load_training_export.py --path ml/notebooks/datasets/tenant_<HMAC>/latest
```

The PostgreSQL adapter uses native `COPY (SELECT ...) TO STDOUT` with a numeric tenant predicate in every query and joins activities/ratings/feedback to tenant-owned users and works. Only the selected tenant's metadata and signals leave the database. Do not use unrestricted table scans or application read/write credentials for Colab. In production, give the export principal the narrowest possible read-only grants (including only the columns/tables required for the export) or use a per-tenant materialized export view with enforced row-level security.

A mandatory HMAC pseudonymizer transforms `tenant_id`, `user_id` and `work_id` before persistent files are written. No opt-out flag exists. Raw intermediate files are created only in a mode-700 temporary directory and deleted on exit. Pseudonyms preserve equality within a key version; they are pseudonymous, not anonymous. The HMAC key must remain private and stored outside Git.

Each export creates:

```text
ml/notebooks/datasets/
  tenant_<24-hex-hmac>/
    20261204T120000000000Z/
      catalog.csv
      interactions.csv
      manifest.json
    latest -> 20261204T120000000000Z
  manifests/
    tenant_<24-hex-hmac>_20261204T120000000000Z.json
```

The version directory is immutable; rerunning with an existing version fails. `latest` is atomically replaced. CSV/parquet/raw data files are git-ignored; the small manifest and checksum can be version-controlled. Do not rewrite a previous export when a new dataset version is required. Export manifests include schema version, row counts, tenant pseudonym, HMAC-key fingerprint, checksums and signal-source policy. The fingerprint supports operational key-version recognition; it does not reveal the secret key.

`load_training_export.py` checks schema version, manifest, checksums, one-tenant-only scope and HMAC pseudonym formats before returning DataFrames. It does not connect to the database and it does not restore raw identities.

## Notebooks

- `ml/notebooks/Pustakosh_Colab_Training.ipynb`: upload an immutable tenant export ZIP/version; all data validation and model code is in the notebook itself.
- `ml/notebooks/Pustakosh_Colab_LiveDB_Training.ipynb`: reads one selected tenant with explicit PostgreSQL `COPY (SELECT … WHERE tenant_id=...) TO STDOUT` queries and pseudonymizes IDs before creating notebook-local dataset files.

The live notebook requires a dedicated read-only database credential and a user-supplied tenant numeric ID in Colab Secrets. It does not import a local project Python module, mount Drive or write to Drive. Temporary credentials and raw in-memory/staging data are not put in the model-release ZIP. The notebook should run over TLS to the database. A public internet Colab session should not have a production write credential.

Both notebooks run EDA, validation, temporal splits, model training, test/validation metrics, plots and inference examples. Model release output is local to Colab `/content` and downloaded as a ZIP. Download before the free session disconnects; Colab ephemeral storage is not durable. See the model design document for model list and quality limitations.


## Additional external book sources

See `DATA_SOURCES_AND_RIGHTS.md` for source-specific limits and approval flags. `scripts/fetch_external_datasets.py` downloads the Bright Data Goodreads snapshot and the two Hugging Face book datasets by pinned commit SHA, writes normalized metadata CSVs, hashes every downloaded input and the normalized output, and places a small manifest under `data/manifests/`. It can also fetch the Kaggle Amazon Books Reviews archive through the official Kaggle CLI. `scripts/normalize_kaggle_books_reviews.py` separates book metadata, per-book rating aggregates, private review-training text, and rights-cleared display excerpts. Dataset payloads stay under ignored `data/` paths and must not be committed.
