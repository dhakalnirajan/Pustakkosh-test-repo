# Pustakosh

Pustakosh is a metadata-first, multi-tenant book discovery and recommendation platform. It stores bibliographic metadata and reader interaction signals, not book files. Local PDF/TXT reading remains browser-local; selected file bytes are not uploaded to the API.

## Stack

- **Frontend:** React 18, TypeScript, Vite, DM Sans, Noto Sans Devanagari fallback, primary blue `#206EA6`, and π-inspired geometry.
- **Application API:** FastAPI, SQLAlchemy 2, Alembic, Pydantic, Argon2, signed JWT access tokens bound to persisted refresh-session JTIs, immediate session revocation, RBAC/JIT grants.
- **Persistence/cache:** PostgreSQL for production, SQLite for local development and tests, Redis for shared production rate limits and tenant-namespaced online feature cache.
- **Catalog acquisition:** Open Library monthly dumps, Open Library Search API, Google Books API, CSV metadata import, provenance and work/edition matching.
- **Recommendation:** Tenant-scoped popularity, TF-IDF content vectors, word/character n-grams, bigram/trigram item transitions, BPR-MF, Bernoulli RBM (CD-k), two-tower retrieval, MLP Tier-1 ranker, recent-q attention, and byte-/word-level next-item Transformers. Custom PyTorch inference avoids Hugging Face in the online serving process.
- **Deployment:** Docker Compose dev/prod, native non-Docker dev/prod scripts, Nginx Docker gateway/HAProxy internal inference load balancer, Kubernetes templates, isolated GPU training/inference services.

## Quick start

### Native development (no Docker)

Requirements: Python 3.11+, Node.js 20+, npm.

```bash
./scripts/bootstrap_local.sh
# Configure .env.dev if necessary; SQLite is the default local DB.
./scripts/run_local_dev.sh
```

Open `http://localhost:5173`; API docs are at `http://localhost:8000/docs`. The development runner applies Alembic migrations before starting the API and Vite. It writes local SQLite data under `data/local/` and logs under `logs/`.

For an existing install, `scripts/install_local.sh` installs the backend/ML/frontend dependencies. See `docs/INFRASTRUCTURE.md` for Windows shell alternatives, database settings, and process management.

### Docker development

```bash
cp .env.example .env
# Replace all secret placeholders before running.
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Open Vite at `http://localhost:5173`, API docs at `http://localhost:8000/docs`. The dev overlay mounts source code and enables autoreload. PostgreSQL and Redis run as Compose services. Stop with Ctrl-C or `docker compose -f docker-compose.yml -f docker-compose.dev.yml down`.

### Native production (no Docker)

Provision PostgreSQL and Redis, configure `.env.local` from `.env.local.example`, and use a dedicated unprivileged OS account. Install/build once, then start the API and web host:

```bash
./scripts/bootstrap_local.sh
# Edit .env.local: strong unique SECRET_KEY, PostgreSQL DATABASE_URL,
# Redis URL, exact CORS origin, HMAC key, internal inference secret.
./scripts/build_local_prod.sh
./scripts/start_local_prod.sh
```

The app binds to loopback by default. Put Nginx in front using `infrastructure/nginx/pustakosh.conf` for TLS, request limits, and routing. Start the separate model service with `PUSTAKOSH_ENV_FILE=.env.local ./scripts/start_local_inference.sh` when an eligible model release is promoted. Systemd examples are under `infrastructure/systemd/`. Production must not use SQLite or the development secret.

### Docker production

```bash
cp .env.example .env
# Set independent strong values for SECRET_KEY, POSTGRES_PASSWORD,
# REDIS_PASSWORD, INFERENCE_SHARED_SECRET and DATASET_PSEUDONYMIZATION_KEY.
docker compose up --build -d
docker compose ps
docker compose logs -f api gateway
```

Compose runs PostgreSQL, Redis, a one-shot Alembic migration service, FastAPI, the static frontend, and an Nginx gateway. The Nginx gateway is the only public Compose entry point; HAProxy is reserved for internal model load balancing. Optional profiles provide deterministic multi-tenant seed records, an SQS metadata worker, GPU training, and GPU/CPU inference. Only the Nginx gateway publishes a host port (`HTTP_PORT`, default 80). GPU and CPU inference are separate profiles; use `--profile gpu-inference` on an NVIDIA runtime or `--profile cpu-inference` for CPU-only serving. See `docs/INFRASTRUCTURE.md`.

## Main application features

Discover/Search with the global `/` / Ctrl/⌘+K command-search popover; catalog details with editions and source provenance; reader registration and sessions; profile preferences and inferred-interest views; personalized recommendations and feedback; private/public collections; ratings, reading progress and activity; browser-local PDF/TXT reader; Book Orbit; and role-gated Catalog Studio. See `docs/FRONTEND.md` and `docs/API.md`.

The application creates a `public` tenant during API lifespan initialization. Public self-registration is restricted to this tenant. Private tenant onboarding/invitations and platform-level tenant provisioning remain operator-managed and are not exposed as public self-service functionality.

## Metadata acquisition and DB import

Install the project package (included in `bootstrap_local.sh`) and provision/migrate the database. Set an identifying contact string for Open Library's User-Agent:

```bash
export OPENLIBRARY_CONTACT='operator@example.org'
python scripts/fetch_metadata_dumps.py --kinds works editions authors
python scripts/import_metadata_dumps.py --tenant public --database-url "$DATABASE_URL" --raw-dir data/raw/openlibrary --limit 10000 --dry-run
python scripts/import_metadata_dumps.py --tenant public --database-url "$DATABASE_URL"
```

The downloader resumes partial gzip downloads. The joiner uses a temporary SQLite index to associate work, edition, and author records. The importer stores title, author, subjects, description, identifiers, publisher/year, cover reference, and provenance only. A full official dump is multi-gigabyte and takes significant disk/I/O; test with a limit and review the import report before an unbounded import. Source terms/attribution still apply. Details: `docs/DATA_INGESTION.md`.

## External book metadata and review sources

Pustakosh supports several independent acquisition paths. Open Library is available through monthly metadata dumps and a rate-limited official API; Library of Congress contributes public bibliographic records. Google Books lookup is optional and remains disabled until its terms have been reviewed and any required commercial/public-display authorization has been obtained. The external snapshot adapters include Bright Data Goodreads, `buithien/BooksLibrary`, and `buithien/BooksDataset` from Hugging Face, plus the two-table Amazon Books Reviews Kaggle corpus.

```bash
# Official low-volume APIs: Open Library + Library of Congress. Adds a SHA-256 fetch manifest.
export OPENLIBRARY_CONTACT='operator@example.org'
PYTHONPATH=ml python -m pustakosh_ml.ingest_api \
  --query 'language:ne' --query 'language:hi' --query 'subject:literature' \
  --output data/import/api_metadata.csv
python ml/pustakosh_ml/import_catalog.py --input data/import/api_metadata.csv \
  --database-url "$DATABASE_URL" --tenant public

# Optional Google Books: set env flags only after reviewing the live provider terms.
# GOOGLE_BOOKS_TERMS_REVIEWED=1; commercial/public display require their separate approvals.
PYTHONPATH=ml python -m pustakosh_ml.ingest_api \
  --query 'subject:science fiction' --include-google-books \
  --output data/import/google_books.csv

# Snapshot datasets and Kaggle review files require source-specific attestation.
cp config/source-rights.example.json config/source-rights.local.json
# Edit the local file with real approver, HTTPS terms URL, expiry, and approved purpose flags.
python scripts/fetch_external_datasets.py --source goodreads_brightdata \
  --max-download-gb 12 --rights-attestation-file config/source-rights.local.json
python scripts/fetch_external_datasets.py --source books_library \
  --rights-attestation-file config/source-rights.local.json
python scripts/fetch_external_datasets.py --source books_dataset \
  --rights-attestation-file config/source-rights.local.json
python scripts/fetch_external_datasets.py --source amazon_kaggle \
  --rights-attestation-file config/source-rights.local.json
python scripts/normalize_kaggle_books_reviews.py \
  --rights-attestation-file config/source-rights.local.json
```

Then import normalized metadata and aggregates with `scripts/import_catalog.py`, using the same tenant for the import sequence. Import metadata before derived rating aggregates and rights-cleared review excerpts. Goodreads contains book metadata plus rating/review counts and a five-star aggregate distribution; its provided data dictionary does not include individual review bodies. The Amazon Kaggle normalizer separately derives ratings from review rows and strips reviewer IDs/profile names; individual excerpts are only available for catalog display when `review_display=true` is explicitly authorized; a separate `review_training=true` gate controls private review-text training files. Fetches write pinned-revision/input/output SHA-256 manifests to `data/manifests/`; raw files and review text stay in ignored `data/` folders. See `docs/DATA_SOURCES_AND_RIGHTS.md` for the source-by-source restrictions and import examples.

## Dataset workflow — exactly three scripts

1. `scripts/generate_seed_data.py` creates deterministic realistic multi-tenant synthetic records.
2. `scripts/export_training_data.py --tenant-id N` creates one immutable tenant-scoped HMAC-pseudonymized export via an adapter (PostgreSQL `COPY (SELECT … WHERE tenant_id=…)`; SQLite is dev/test only). It writes `catalog.csv`, `interactions.csv`, and `manifest.json` under `ml/notebooks/datasets/<tenant-HMAC>/<UTC-version>/`, updates `latest`, and copies the small manifest under `manifests/`.
3. `scripts/load_training_export.py --path ...` validates the manifest, schema, tenant boundary, pseudonym formats, and SHA-256 checksums before returning the frames for experiments.

Never commit dataset CSVs or user-behavior data. Commit only manifests. Exports are immutable; select a new version for every export. Pseudonymization is performed inside the export function, not by a caller after the fact. See `ml/notebooks/datasets/README.md`.

## Training notebooks

- `ml/notebooks/Pustakosh_Colab_Training.ipynb`: upload a versioned HMAC export ZIP or test using deterministic synthetic data.
- `ml/notebooks/Pustakosh_Colab_LiveDB_Training.ipynb`: reads a single tenant from PostgreSQL using explicit tenant-filtered `COPY` queries and pseudonymizes before persistent output.

Both notebooks embed all training/data-loading/model/inference code in notebook cells; they do not import repository Python files and do not mount Google Drive. They perform EDA, chronological user-grouped train/validation/test splits, train/evaluate baselines and neural models, generate plots, run inference smoke tests, and export an immutable release ZIP to the Colab runtime for explicit download. The two custom history Transformers each receive a **20-minute optimizer-step training budget** when GPU training is enabled. The code fails fast if `TRAIN_TRANSFORMERS=True` and Colab has not exposed CUDA. Colab free GPU allocation/runtime persistence is not guaranteed; download the output ZIP before the runtime ends.

Models include popularity priors, word/character n-grams, item bigram/trigram transitions, TF-IDF/SVD metadata retrieval, optional multilingual-e5 item embeddings, BPR-MF, Bernoulli RBM (CD-k), two-tower retrieval, a scaled MLP ranker, recent-q attention, and byte-/word-level next-item Transformers. Model architectures and hyperparameters are documented in `docs/RECOMMENDATION_MODEL_DESIGN.md`. Classical scikit-learn TF-IDF/n-gram training is CPU-based; CUDA accelerates PyTorch models only. The notebook's pretrained multilingual embedding download is optional build-time embedding generation; no Hugging Face runtime is required for serving.

## Metadata import queue

For tenant-scoped asynchronous S3 imports, configure `SQS_METADATA_IMPORT_QUEUE_URL`, `METADATA_IMPORT_BUCKET`, `AWS_REGION`, and narrowly scoped workload credentials. The API commits an import job and a tenant-scoped transactional outbox event atomically. A dispatcher runs per explicit tenant ID and sends only job references to SQS; the worker rechecks tenant/job/key, imports through the existing metadata importer, and updates job status. Run `scripts/run_local_metadata_dispatcher.sh` and `scripts/run_local_metadata_worker.sh` as separate native services, or in Compose with `docker compose --profile queue up --build -d metadata-dispatcher metadata-worker`. Configure SQS visibility/redrive/DLQ and S3 IAM policies in the cloud account.

## Model releases and serving

Colab outputs one tenant-bound release with weights, item IDs, tokenizers, metadata, feature scalers, evaluation tables/plots, registry, and SHA-256 manifest. Promote it only after review:

```bash
python scripts/promote_tenant_model_release.py \
  --release-dir /path/to/Pustakosh_Training_Release/models/releases/<release-id> \
  --tenant-pseudonym tenant_<24-hex-hmac> --model-root models
```

The internal model service is `ml/pustakosh_ml/serve.py`; the API client is `backend/app/inference_client.py`. The API authenticates/authorizes, applies Redis tenant/user rate limits, derives a request-context envelope from the validated JWT, and sends HMAC-pseudonymized identifiers to the internal service using a shared secret. The inference service loads only a model release whose tenant pseudonym matches the request. It supports CPU fallback and CUDA when available. Compose uses a separate internal HAProxy least-connections inference LB. Tenants without an eligible model release use cold-start metadata/profile/popularity logic; one tenant's model is never borrowed by another.

## Testing and deployment status

See `BUILD_STATUS.md` for the exact source-tree tests and checks, plus the tests not run. This is an implemented codebase and deployment template set, not a production certification. PostgreSQL, browser, Docker, Kubernetes, WAF, load/latency, and real NVIDIA/Colab runs must be validated in the target environment before public traffic.


## External catalog and community ratings

See [External data sources and rights](docs/DATA_SOURCES_AND_RIGHTS.md) for Open Library, Library of Congress, Google Books, Bright Data Goodreads, Hugging Face book datasets, and Kaggle Amazon Books Reviews. Downloading a dataset does not imply permission to use it commercially or display its review text. Rights attestations are required for sources with incomplete provenance or contractual limits. Goodreads aggregates and individual review text are stored/displayed separately.

## Additional collaborative model: Bernoulli RBM

Pustakosh includes a tenant-bound Bernoulli Restricted Boltzmann Machine trained with contrastive divergence over implicit positive book histories. It is trained in both self-contained Colab notebooks and is available as a standalone experiment: `python ml/scripts/train_rbm.py --export ml/notebooks/datasets/<tenant>/latest --output models/experiments/rbm/<tenant>/<release>`. The complete model design, limitations and serving behavior are documented in `docs/RECOMMENDATION_MODEL_DESIGN.md`.

## Interaction tracking and pgvector update (6 December 2026)

Reader actions now flow into `user_book_interactions` with a transactionally maintained `user_book_state` projection. The detail dialog exposes Like, TBR and Wishlist; ratings, reading progress, collection membership, recommendation impressions and feedback are also dual-written. See `docs/API.md` for the event endpoint and `docs/RECOMMENDATION_MODEL_DESIGN.md` for the schema contract.

Production Compose now uses PostgreSQL 16 with pgvector. Migration `0019` creates HNSW cosine indexes for 384- and 768-dimensional embeddings and a GIN-backed lexical search index. Generate metadata embeddings with `scripts/build_metadata_embeddings.py`, then validate/load them with `scripts/load_pgvector_embeddings.py`. The vector store is in place, but the public API's dense query embedding + RRF hybrid search stage is not yet connected; the current API search must not be described as complete semantic hybrid retrieval.

The six additional Hugging Face dataset references supplied on 6 December are registered as disabled candidates. They are not automatically fetched until their exact revision, config, schema, provenance and rights are verified. See `docs/DATA_SOURCES_AND_RIGHTS.md`.

### Reader reviews and external data

Pustakosh supports first-party reader reviews and comments with tenant-admin moderation. New or edited content is pending until approved; public readers see approved, non-deleted content only. External-source reviews remain separate and are displayed only when source-specific rights are attested.

Additional Goodreads/OpenShelf metadata adapters are available through `scripts/fetch_external_datasets.py`; they remain disabled until source-specific rights attestations are reviewed. The OpenShelf fetcher selects only its book table, not the contributor table. DOAB bulk download is intentionally disabled because the source dataset also contains page images and extracted page text. See `docs/DATA_SOURCES_AND_RIGHTS.md` before enabling any external source.
