# Build, verification, and release status — 5 December 2026

This file records what is implemented in the source tree and what was actually verified in this build environment. It is not a production security certification or a claim that external cloud infrastructure has been provisioned.

## Application implementation

### Frontend

- React + TypeScript + Vite single-page application with reusable book cards, details, dialogs, a debounced keyboard-accessible global search command popover (`/`, Ctrl/⌘+K), typed API access, structured errors, and refresh handling.
- Discover/search, catalog filters, sorting/pagination, book details/editions/provenance, recommendations, cold-start fallback, Book Orbit, and Catalog Studio for authorized editors.
- Registration/login, account/profile/preferences, ranked inferred interests, collections, ratings, reading progress, recent activity, and recommendation feedback.
- Recommendation widgets load after mount. The UI asks for feedback on at most one item per response and follows the API's adaptive prompt sampling.
- PDF/TXT reader runs locally in the browser; file bytes are not uploaded or persisted by the application.
- DM Sans / Devanagari typography, primary `#206EA6`, and π-inspired geometry for circular controls and spacing/radius motifs.

### Backend and tenant isolation

- FastAPI, SQLAlchemy, Pydantic, Alembic, PostgreSQL production configuration, SQLite dev/test mode, and explicit API inventory in `docs/API.md`.
- Tenant registry/status/tier, JWT access tokens, Argon2id password hashes, persisted rotating refresh sessions, logout/revocation, RBAC, expiring JIT editor grants, and privileged-action audit events.
- Tenant ownership is part of the data model for users, books/works, authors, editions, collections, ratings, progress, activities, feedback, user features, sessions, recommendation impressions, and import jobs. Application query helpers require explicit tenant scope; the API never accepts a caller-supplied tenant ID as its authorization scope.
- Database migration `0010_tenant_scoped_authors` migrates formerly global authors into tenant-owned rows. Migration `0014_recommendation_impressions` records the actual work items shown to a tenant/user/request.
- Recommendation feedback requires an unexpired impression for the same tenant/user/request/work, rejects forged/expired IDs and duplicate submissions, and contributes to the tenant's next export. At most one item is prompted per response; sampling tapers as feedback history grows.
- Redis keys for feature snapshots and rate limits are generated through tenant/user namespace helpers. Production rate limiting fails closed if the required shared Redis service is unavailable.
- Recommendation API constructs a server-derived request context envelope, applies authentication/rate limiting before inference, sends HMAC-pseudonymized identifiers to a private inference service, validates returned IDs against the original candidate set, and falls back to tenant-local metadata/profile/popularity logic when the service is unavailable or no matching release exists.
- Private inference has CPU fallback/CUDA selection, tenant-bound model releases, SHA-256 verification for required artifacts, synthetic-interaction release rejection, and bounded per-tenant model caching. An internal HAProxy least-connections load balancer is provided for inference replicas.

### Metadata acquisition and database import

- `scripts/fetch_metadata_dumps.py` downloads Open Library monthly works/editions/authors gzip metadata dumps with resume and integrity checks.
- `scripts/import_metadata_dumps.py` joins dump records using a temporary SQLite index, normalizes/deduplicates bibliographic metadata, and imports metadata/provenance into a selected tenant. Full book content is not downloaded or stored.
- Fixed-provider Open Library Search, Library of Congress and authorization-gated Google Books discovery adapters are separate from dump ingestion.
- Source adapters and fetch scripts cover Bright Data Goodreads, the two specified Hugging Face book datasets, and Kaggle Amazon Books Reviews. Hugging Face datasets are pinned to the resolved repository commit SHA; downloaded input files and normalized outputs are SHA-256 hashed in compact manifests.
- Goodreads community ratings and star distributions are imported as aggregates; no individual review body is inferred from its review count. Kaggle review rows can be locally normalized into per-book rating aggregates, private review-training text, and separately permission-gated display excerpts. Reviewer IDs/profile names are discarded. Source URL links and cover hosts are allowlisted before they reach the catalog UI.
- A checked-in `data/manifests/source-registry.json` records configured source adapters, URLs and restrictions. It does not falsely claim that any external dataset was already fetched or rights-approved.
- Optional SQS/S3 ingestion is implemented using tenant-scoped import jobs and a transactional outbox/dispatcher/worker pattern. Job key prefixes, tenant status, object size and idempotency are checked. Actual AWS queue/bucket/IAM provisioning is external.

## Dataset pipeline — the three ML dataset operations

1. `scripts/generate_seed_data.py` creates repeatable, distinct synthetic tenants, users, catalogs, preferences, ratings, collections, activity, and recommendation feedback.
2. `scripts/export_training_data.py --tenant-id N` uses an adapter: PostgreSQL `COPY` queries with explicit tenant predicates in production, SQLite streaming adapter for dev/tests. Pseudonymization of tenant/user/work IDs is mandatory inside the export function. Each export writes a new UTC-versioned directory, a small manifest/checksums and an atomically updated `latest` symlink; prior versions are immutable.
3. `scripts/load_training_export.py --path ...` validates manifest/schema, tenant pseudonym formats and checksums before loading data for experiments. It has no database connection.

Raw data exports are ignored by Git. Small manifests may be committed; training CSVs and raw user signals must not be committed. No cross-tenant database scan is used by the export adapter.

## Training notebooks and model stack

Two self-contained notebooks live under `ml/notebooks/`:

- `Pustakosh_Colab_Training.ipynb`: uploads a versioned HMAC export ZIP, optionally fetches a small metadata-only Open Library API sample, or uses a deterministic synthetic smoke fixture.
- `Pustakosh_Colab_LiveDB_Training.ipynb`: reads one tenant through a read-only PostgreSQL connection using explicit tenant-filtered `COPY` queries, then pseudonymizes IDs before writing training data.

Training/loading/fetch snippets, dataset checks, EDA, temporal splits, model definitions, training, evaluation, plots, inference checks and artifact packaging are embedded in notebook cells. They do not import project Python modules and do not mount Google Drive. Colab writes to ephemeral `/content/Pustakosh` and packages a downloadable release ZIP; download it before the runtime stops.

Implemented model/training/inference paths include tenant popularity, word/character n-grams, bigram/trigram transitions, TF-IDF/SVD content vectors, optional multilingual-e5 item embeddings (build-time only), BPR-MF, Bernoulli RBM (CD-k), two-tower retrieval, a feature-scaled MLP ranker, recent-q attention, and byte-/word-level next-item Transformer classifiers. The RBM is a tenant-local Bernoulli-visible/CD-k co-consumption model with a capped item vocabulary; its optional standalone trainer writes a checksummed experiment artifact and its matching inference runtime contributes a bounded Tier-1 score when at least two known positive history items are available. New/out-of-vocabulary books retain their metadata score. The byte/word Transformers are not generative chat models. Each receives a separate 20-minute optimizer-compute training budget in the Colab notebook when CUDA is selected. Notebook inference uses custom PyTorch serving classes; Hugging Face and scikit-learn are not runtime serving dependencies. CPU fallback is supported.

PyTorch uses mixed precision/TF32 where supported and PyTorch scaled-dot-product attention. There is no bespoke Triton kernel in this release. Classical scikit-learn/SciPy TF-IDF and n-gram calculations are CPU operations; GPU reservation does not accelerate them.

**No production-trained first-version weights are included in this ZIP.** This environment has no NVIDIA GPU and no real tenant export. The notebook pipeline was smoke-tested on a reduced synthetic CPU fixture with Transformers and external Hugging Face embeddings disabled. It generated test metrics, a model release manifest/checksums and a release ZIP. That is evidence the non-Transformer notebook path executes, not evidence of production model quality. The two 20-minute CUDA Transformer runs and live-DB notebook have not been executed here.

## Runtime and deployment modes

- Native development: `scripts/bootstrap_local.sh` / `scripts/run_local_dev.sh`; SQLite by default, Alembic migration, FastAPI autoreload and Vite.
- Native production: `scripts/build_local_prod.sh` / `scripts/start_local_prod.sh`; PostgreSQL and Redis required, static frontend build, separate API/web processes behind Nginx or another TLS reverse proxy.
- Native inference, queue dispatcher and worker have separate launch scripts.
- Docker Compose has a development overlay and production base stack; model inference (CUDA or CPU) and AWS queue workers are opt-in profiles. Inference is disabled by default until `MODEL_INFERENCE_URL` is explicitly configured.
- Kubernetes base manifests include namespace/configuration, API/web, HPA, ingress template, network policies, migration job and storage templates; GPU inference and training have separate manifests.
- Edge/WAF, Nginx/HAProxy, backup/restore, systemd, monitoring and release-checklist documentation are included.

Templates do not provision Cloudflare/CloudFront, AWS WAF/OWASP CRS, SQS/S3/IAM, a managed tenant control plane, KMS, TLS certificates, external secrets, Redis/PostgreSQL clusters, SIEM or a Kubernetes cluster. Those need real cloud accounts and operator configuration.

## Verification performed in this environment

- Backend and ML tests: **43 passed**; five non-fatal warnings (PyTorch nested-tensor notices, SentencePiece SWIG deprecations and a deprecated UTC timestamp in a test fixture).
- External-source integration tests verify Bright Data Goodreads normalization without invented review text, separate metadata-import/public-display/training-use/review-training/review-display permissions, tenant exporter exclusion when a book has no authorized source record, schema-v3 loader authorization, cover URL allow-listing, removal of reviewer identifiers, Kaggle per-book aggregate statistics, input/output SHA-256 manifests and display excerpts without requiring review-training permission.
- Clean SQLite Alembic upgrade reached revision `0017_source_training_permission`; `alembic check` reported no new upgrade operations.
- Multi-tenant seed/export/load, tenant HMAC pseudonymization, Open Library work/edition/author join, feedback validation against stored impressions, tenant-bound inference artifact checksum loading, synthetic-release promotion guard, and author tenant migration have regression tests.
- Separate seed/export/load smoke run created two synthetic tenants (six users, 24 works, 72 activity rows, six ratings, six impressions and six feedback signals); the selected tenant export contained 12 catalog rows and 39 interactions, with three feedback signals, and passed the loader checksum/pseudonym checks. Every seeded feedback row had a matching stored impression.
- Reduced synthetic CPU smoke execution of `Pustakosh_Colab_Training.ipynb` reached release packaging with a standalone RBM artifact (`rbm.pt`), baseline/recent-q/BPR/two-tower/MLP evaluation rows, a custom inference smoke result, plots and a model release ZIP. Transformer runs were disabled in this CPU smoke test. The RBM trainer, tenant-bound serving loader, and inference blend are covered by dedicated regression tests.
- The public Book Orbit backend now batch-loads neighbor authors under explicit tenant predicates rather than issuing one author query per node; a guest-accessible graph regression test verifies the node/author payload. The Colab notebook was also smoke-executed after making RBM hyperparameters configurable; its reduced CPU run exported `rbm.pt`. The global command search component uses the existing public catalog endpoint, debounces keystrokes, aborts stale requests, remembers six recent queries in local storage, and supports keyboard focus management. Python bytecode compilation, shell syntax checks, notebook JSON/static code syntax validation (both notebooks contain no project-module imports), YAML parsing and ZIP integrity are checked during packaging.
- Frontend source dependency install/build was not executed. The npm registry request failed with DNS `EAI_AGAIN`, and the repository does not have a package lockfile. All 13 frontend TypeScript/TSX source files passed TypeScript transpile/syntax diagnostics. A full `tsc`/Vite type-check and production build remains unavailable because React/Lucide/Vitest packages are not installed; this syntax pass is not a dependency-backed Vite production build.

## Not executed / not certified

- No `npm ci`, Vitest run, real Vite production build, browser E2E, accessibility or visual regression run; the npm registry was unreachable (`EAI_AGAIN`). No lockfile has been generated yet.
- No Docker image build, `docker compose config`, Compose launch, or volume/backup drill; Docker is not installed here.
- No Kubernetes server-side dry-run/apply, ingress/TLS test, autoscaling, network policy enforcement or GPU scheduling; kubectl/cluster are unavailable.
- No actual NVIDIA CUDA model training/serving, 20-minute Transformer runs, GPU memory/utilization profiling, or performance benchmark; no NVIDIA GPU is exposed here.
- No real multi-gigabyte Open Library/Goodreads/Hugging Face/Kaggle dataset download, full import into a persistent production database, live PostgreSQL export, live Redis, SQS/S3 round-trip, or source licensing review. The rights attestation file is intentionally a deny-by-default template and must be completed by the operator after legal/procurement approval.
- No production p50/p95/p99 or million-item load test. ANN retrieval with FAISS/ScaNN/Milvus, nightly user precompute, Kafka/Flink streaming, online LinUCB/Thompson updates, and multi-node DDP/FSDP are not implemented.

## Security and release gaps

- Refresh credentials are currently managed by the frontend bearer-token client/localStorage rather than Secure/HttpOnly/SameSite cookies with CSRF protection; MFA, email verification, password recovery and complete privacy/retention/erasure workflows remain follow-up work. Access JWTs are now session-JTI-bound and immediately revocable; see the resumed implementation section below.
- Catalog semantic search uses tenant-scoped PostgreSQL pgvector/HNSW plus lexical RRF. Recommendation candidate generation is still a bounded tenant-filtered database/content pool, not a benchmarked million-item ANN recommender index. Sub-1ms feature retrieval and sub-100ms recommendation latency are targets, not measured results.
- The 30-day model iteration is a review/evaluation policy, not an automatic retraining/rollout timer. Retrain only after sufficient eligible feedback, compare against the previous model on the same holdout, and canary before promotion. Synthetic-interaction releases are rejected by the production promotion and serving paths unless a development override is explicitly selected.
- Shared cross-tenant model training is intentionally not enabled. A tenant with insufficient data uses its own metadata/preferences/popularity cold-start fallback rather than borrowing another tenant's private signals.
- Cloud CDN/WAF, KMS encryption, external secrets, SIEM, alerting and forensic integrations require provisioning/configuration and validation outside this source tree.

Treat this as a substantial implementation and engineering handoff, not a production-certified public SaaS deployment. Complete `docs/RELEASE_CHECKLIST.md` against staging before public exposure.

## Incremental implementation — 6 December 2026

### Reader interaction system

- Added Alembic migration `0018_user_book_interactions`: tenant/user/work-FK-backed append-only `user_book_interactions`, idempotency uniqueness, event-type/value constraints, and `user_book_state` current-state projection.
- Added authenticated batch endpoint `POST /api/v1/feedback/events` (maximum 100 events, bounded payloads, tenant identity from JWT, idempotency support, recommendation-impression validation) and reader state endpoint `GET /api/v1/catalog/works/{work_id}/state`.
- Like/unlike, wishlist add/remove, TBR add/remove, rating, reading progress/finish, collection add/remove, and recommendation impressions/feedback now feed the unified interaction stream. Collection membership remains authoritative in `collection_items`; interaction events are not allowed to mutate it directly.
- Book details UI now exposes Like, Want to read (TBR), and Wishlist controls with optimistic state updates and rollback on API errors. Rating, collection save and reading progress continue through existing domain endpoints and are dual-written to the interaction stream.

### Search/vector infrastructure

- Added Alembic migration `0019_pgvector_embeddings`: PostgreSQL pgvector extension, tenant/work/model embedding table, dimension-specific cosine HNSW expression indexes for 384/768 vectors, and GIN-backed `tsvector` lexical index with update trigger.
- Switched the Compose database image to `pgvector/pgvector:0.8.0-pg16` so the extension is available in the bundled PostgreSQL environment.
- Added `scripts/load_pgvector_embeddings.py` to validate and upsert a tenant-local embedding release after checking dimensions, finite values, duplicate IDs and work ownership.
- PostgreSQL lexical retrieval uses `websearch_to_tsquery` + `ts_rank_cd`; SQLite keeps its substring fallback. `ts_rank_cd` is not exact Okapi BM25.
- Important limitation: pgvector storage and HNSW indexes are implemented, but the query-embedding gateway and end-to-end dense+lexical RRF path are not yet connected to the public search endpoint. Do not call the current public search route semantic or hybrid dense search until that integration is completed and evaluated.

### Newly supplied datasets

- Registered the six additional Hugging Face repositories as disabled candidates in `data/manifests/source-registry.json` and documented their intended roles and separate rights/schema review requirements.
- They are not yet enabled in `fetch_external_datasets.py`; repository revision/config, actual columns, provenance, licenses and per-purpose permissions must be audited before implementing adapters. The existing official Open Library dump importer remains the validated bulk ingestion route.

### Verification performed in this environment

- `PYTHONPATH=backend:ml python -m pytest backend/tests ml/tests -q`: 43 passed.
- `DATABASE_URL=sqlite:////tmp/pustakosh_migration_test.db alembic upgrade head`: passed through migration 0019; PostgreSQL-only pgvector DDL is intentionally skipped by SQLite.
- Python bytecode compilation: passed.
- Docker Compose YAML and source registry JSON parsing: passed.
- Frontend build/test was not run because npm dependencies are not installed in this environment. Docker image build, PostgreSQL 16 + pgvector migration execution, HNSW query-plan validation, real GPU training/inference, and Kubernetes apply were not run.

### Search integration update — 6 December 2026

- Connected the public catalog search endpoint to a strict private query-embedding gateway contract (`POST /internal/v1/embed-query`) and implemented tenant-scoped pgvector candidate retrieval for 384/768-dimensional vectors.
- Added `exact`, `lexical`, `semantic`, and `hybrid` search modes. Hybrid combines lexical and semantic ranks using reciprocal-rank fusion (RRF, k=60). Search filters apply to both candidate sources; semantic/hybrid return an explicit 503 when PostgreSQL/pgvector or a compatible embedding service is unavailable rather than silently claiming hybrid results.
- Added frontend search-mode selection; lexical is the default so local SQLite development remains functional until the embedding gateway is configured.
- Added model/dimension settings and documented the query/document encoder compatibility requirement. Added unit tests for embedding contract validation, normalization, and rejection of wrong model IDs/non-finite vectors.
- Verification after this change: `PYTHONPATH=backend:ml python -m pytest backend/tests ml/tests -q`: 45 passed, 5 warnings. Full SQLite Alembic upgrade through 0019 passed. Frontend build remains unverified because dependency installation timed out; PostgreSQL/pgvector execution and HNSW query-plan validation remain outstanding.


## Resumed implementation — 6 December 2026

### First-party reviews and comments

- Added migration `0020_user_reviews_comments` and tenant-scoped `UserReview` / `ReviewComment` models with unique one-review-per-user/work semantics, rating and moderation constraints, timestamps, soft deletion, and moderation indexes.
- Added create/upsert, edit, delete, own-review listing, public approved-review listing, comment create/list/delete, tenant-admin moderation queues, and review/comment moderation endpoints. New and edited content remains pending until approved; public endpoints expose approved, non-deleted content only. Privileged moderation actions enter the audit log.
- Added review composer and comment form to the book details dialog, with explicit spoiler handling and pending-moderation feedback. Added tenant-admin moderation queue UI in Catalog Studio.
- Added API documentation and regression coverage for pending visibility, approval, public publication, comment moderation, and role enforcement.

### Verification for this pass

- Search regression test now covers lexical author lookup, exact ISBN lookup, invalid mode rejection, and explicit semantic/hybrid unavailability on SQLite.
- First-party review/comment workflow regression test passes, including pending moderation, tenant-admin queue access, public approval, and comment publication.
- Full test suite and migration verification are pending rerun after the latest changes.
- Frontend build remains blocked because package registry access timed out and required npm dependencies are not present. PostgreSQL/pgvector and GPU execution remain unavailable in this environment.

## Resumed implementation — 6 December 2026 (continued)

### First-party reviews and comments

- Added migration `0020_user_reviews_comments`, tenant-scoped review/comment models, unique reader/work review constraint, rating/moderation checks, soft deletion, and indexes.
- Added review create/upsert, owner edit/delete, own-review listing, public approved-review listing, comment create/list/delete, tenant-admin pending queues, and moderation endpoints. New or edited content is pending until approved; privileged moderation actions are audited.
- Book details now include a first-party review composer, spoiler handling, comments on approved reviews, and separate external-source excerpts. Catalog Studio includes tenant-admin review/comment moderation queues.
- Review star ratings update the existing reader rating and user-book state projections; editing a review with an explicit null rating clears the rating signal.

### Additional Hugging Face dataset adapters

- Added `pfaha/goodreads-books` normalizer for work/edition metadata, contributors, ISBNs, genres, publication details, and aggregated ratings. Fetcher defaults to `raw/books-part*.parquet`; commercial import is blocked unless the separate `commercial_use_authorized=true` attestation is present. Goodreads terms and the dataset card's non-commercial warning still require source-specific legal approval.
- Added `meganariley/open-shelf` normalizer for book metadata, community rating aggregates, genres and mood tags. Fetcher defaults to `books.parquet` and excludes `contributions.parquet`; personal Goodreads shelf/rating/date fields and contributor usernames are not imported.
- Added a DOAB metadata-only normalizer that deliberately drops PDF URLs, page text and page-image fields. Generic bulk fetching is disabled because the dataset bundles page images and extracted page text; CC BY-NC records require explicit commercial authorization before product import.
- Updated rights configuration examples, source registry, ingestion docs and tests. The sources remain disabled until the required rights attestation is provided.

### Verification for this pass

- Targeted review/comment workflow test passes, including pending visibility, tenant-admin moderation queues, public approval, comment publication, ownership checks, edit re-moderation and soft deletion.
- Targeted source pipeline tests pass for pfaha Goodreads normalization, OpenShelf aggregate-only handling, DOAB metadata projection, commercial-rights gate, and OpenShelf metadata/edition/aggregate import.
- Frontend TS/TSX files passed a TypeScript transpile syntax check. Full TypeScript type-check, Vite build and Vitest run remain blocked because npm registry access timed out and project dependencies are not installed.
- SQLite Alembic upgrade through `0020_user_reviews_comments` passed. PostgreSQL/pgvector DDL, HNSW query plans, Docker builds, Kubernetes deployment and real CUDA execution remain unverified in this environment.

### Effective role presentation

- `/auth/me` and `/profiles/me` now return both permanent `role` and server-computed `effective_role`, including valid JIT grants. The frontend uses `effective_role` for Catalog Studio visibility, so a time-boxed catalog-editor grant is reflected in the UI without changing the user's permanent role.
- Regression coverage confirms that a reader with a valid JIT grant remains `role=reader` while receiving `effective_role=catalog_editor`.

### Session-bound access-token revocation

- Access JWTs now include the backing refresh-session JTI (`sid`). `current_user` verifies the session is active and tenant/user-bound on every authenticated request. Refresh rotation, individual session revocation, logout and logout-all therefore invalidate associated access tokens immediately on the next API request.
- Integration regression tests cover individual session revocation and logout-all; the user must reauthenticate before subsequent protected requests.
- This closes the earlier access-token-expiry-only revocation limitation. HttpOnly refresh cookies/CSRF, MFA, email verification and password recovery remain incomplete.

### Final verification snapshot for this resumed pass

- `PYTHONPATH=backend:ml pytest backend/tests ml/tests -q`: **51 passed**, 5 warnings.
- Alembic SQLite upgrade through `0020_user_reviews_comments`: passed.
- Python `compileall`, JSON registry/rights manifest parsing, Compose YAML parsing, and TypeScript/TSX syntax transpilation: passed (13 TS/TSX files, zero syntax diagnostics).
- npm dependency-backed type-check/build/Vitest, PostgreSQL+pgvector execution, Docker/Kubernetes deployment, live external dataset downloads, and CUDA hardware execution remain unverified.
