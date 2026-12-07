# Infrastructure, local execution, and deployment

## 1. Runtime topology

```mermaid
flowchart LR
  Browser --> CDN[CDN + managed WAF / OWASP CRS]
  CDN --> Gateway[Nginx gateway / Ingress]
  Gateway --> Web[React static app]
  Gateway --> API[Stateless FastAPI replicas]
  API --> PG[(PostgreSQL tenant registry + application data)]
  API --> Redis[(Redis tenant/user features + rate limits)]
  API --> ILB[Internal inference load balancer]
  ILB --> GPU1[GPU/CPU model server 1]
  ILB --> GPU2[GPU/CPU model server N]
  Colab[Colab GPU training] --> Releases[Immutable tenant model releases]
  Releases --> GPU1
  Releases --> GPU2
  Browser -. Local PDF/TXT bytes never upload .-> Local[Browser-local reader]
```

The API is a stateless modular monolith. PostgreSQL is the source of truth for tenant status, subscription tier, users, catalog and reader data. `tenant_id` is server-derived from the validated JWT/session; callers cannot choose the scope for API resource access. Every relationship query also includes tenant ownership. Authors are tenant-owned as of migration `0010_tenant_scoped_authors`; the migration splits legacy cross-tenant author links. The inference service receives only HMAC-pseudonymized tenant/user/work identifiers and loads only the tenant-bound release.

## 2. Native development — no Docker

Requirements: Python 3.11+, Node.js 20+, npm. PostgreSQL/Redis are optional for basic development; SQLite and in-process rate limiting are used by default. For testing Redis behavior, use a local Redis server and set `REDIS_URL`.

```bash
./scripts/bootstrap_local.sh
# Optional: edit .env.dev for DB, API port, inference secret, etc.
./scripts/run_local_dev.sh
```

`bootstrap_local.sh` creates `.venv`, installs backend and serving/ML Python requirements, installs frontend npm packages, and creates `.env.dev` if missing. `run_local_dev.sh` sources `.env.dev`, defaults to `data/local/pustakosh-dev.db`, runs `alembic upgrade head`, launches Uvicorn with autoreload on `127.0.0.1:8000`, and Vite on `127.0.0.1:5173`.

Open `http://localhost:5173`; API docs at `http://localhost:8000/docs`. Logs go to `logs/backend-dev.log` and `logs/frontend-dev.log`. Ctrl-C terminates both processes. To run inference locally, set `INFERENCE_SHARED_SECRET` and `MODEL_ROOT` (or model directory variables) and run `PUSTAKOSH_ENV_FILE=.env.dev ./scripts/start_local_inference.sh`; inference listens on loopback port `8100` by default. If no model release is installed, it serves cold-start baseline results.

For manual startup, the backend commands are:

```bash
cd backend
../.venv/bin/python -m alembic upgrade head
../.venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In another terminal:

```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Vite proxies `/api` and health paths to the API. Do not use the development configuration or SQLite database for production.

## 3. Docker development

```bash
cp .env.example .env
# For development, the overlay overrides APP_ENV and the API command.
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

The base file provides PostgreSQL, Redis, migration, API, frontend and Nginx gateway services. The default API does not call a disabled model profile; inference remains an explicit opt-in. The dev overlay mounts source directories, runs Uvicorn `--reload` and Vite, publishes `8000` and `5173`, and disables the public Nginx gateway. PostgreSQL and Redis stay on the private compose network. Use a local-only secret in dev; never reuse it for production.

## 4. Native production — no Docker

Provision PostgreSQL and Redis first. Configure `.env.local` with a unique `SECRET_KEY` (40+ random chars), PostgreSQL URL, TLS/SSL mode, `REDIS_URL`, exact `CORS_ORIGINS`, `INFERENCE_SHARED_SECRET`, and a stable `DATASET_PSEUDONYMIZATION_KEY`. Keep this file outside Git and readable only by the application OS user.

```bash
./scripts/bootstrap_local.sh
./scripts/build_local_prod.sh
./scripts/start_local_prod.sh
```

`build_local_prod.sh` runs migrations and builds `frontend/dist`. `start_local_prod.sh` starts the API and static web host on loopback (API default `127.0.0.1:8000`, web `127.0.0.1:8080`) and exits if either process fails. Place Nginx or another reverse proxy in front. Sample TLS termination, headers and request size/rate controls are in `infrastructure/nginx/pustakosh.conf`.

The model service is a separate process so it can be independently restarted/scaled and assigned a GPU. Keep `MODEL_INFERENCE_URL` empty when it is not running; the API then uses its tenant-scoped fallback. When you start a native inference service, set `MODEL_INFERENCE_URL=http://127.0.0.1:8100` in `.env.local` and use the same `INFERENCE_SHARED_SECRET` for both processes. Docker Compose supports both CUDA and CPU-only model servers; when enabling one of those profiles, set `MODEL_INFERENCE_URL=http://inference-lb:8100` in `.env`:

```bash
PUSTAKOSH_ENV_FILE=.env.local ./scripts/start_local_inference.sh
```

`infrastructure/systemd/pustakosh.service` and `pustakosh-inference.service` are examples, not drop-in units: adjust paths, users, environment-file locations, file permissions, log directories, and model mounts. Start the inference unit only when the promoted tenant model directory is mounted and `MODEL_INFERENCE_URL` points to its internal endpoint. The API remains functional using fallback recommendations when inference is unavailable.

## 5. Docker production

Set `.env` with unique random values for `SECRET_KEY`, `POSTGRES_PASSWORD`, `REDIS_PASSWORD`, `INFERENCE_SHARED_SECRET`, and `DATASET_PSEUDONYMIZATION_KEY`. `DATABASE_URL` is overridden internally for Compose PostgreSQL. Do not use the example placeholders.

```bash
docker compose up --build -d
docker compose ps
docker compose logs -f api gateway
```

Services: `db`, `redis`, `migrate`, `api`, `web`, and `gateway`. The migration container completes before the API is started. Only Nginx gateway publishes a host port. `docker compose down` retains DB/Redis volumes; `docker compose down -v` destroys them.

Enable model inference separately. The API leaves inference disabled by default and falls back to its own tenant-scoped baseline until you configure `MODEL_INFERENCE_URL=http://inference-lb:8100` in `.env`:

```bash
# CUDA path; requires NVIDIA Container Toolkit and a compatible driver.
docker compose --profile gpu-inference up --build -d ml-inference inference-lb

# CPU-only path; uses the same custom model service and model artifact format.
docker compose --profile cpu-inference up --build -d ml-inference-cpu inference-lb
```

The GPU image is pinned to the official PyTorch 2.15.0 CUDA 13.2 runtime tag; validate driver compatibility with your target GPU host. The CPU image uses the CPU PyTorch wheel at the same framework version. These are separate profiles; do not start both unless you deliberately want the load balancer to mix CPU and GPU capacity.

Docker development and production use separate invocation modes. The development overlay uses hot reload; the base production path uses built images. Do not deploy the dev overlay to production.

## 6. Model training and artifact promotion

Training is designed for Colab Free GPU by default, but Colab does not guarantee GPU availability or runtime duration. Two self-contained notebooks are under `ml/notebooks/`; neither mounts Drive nor imports another project file. Each byte/word sequence Transformer gets a 20-minute optimizer-step budget when CUDA is available. Other models run for their configured epoch/time budgets. Download the release ZIP from Colab before the ephemeral runtime ends.

The release is immutable and tenant-bound. Promote with:

```bash
python scripts/promote_tenant_model_release.py \
  --release-dir /path/to/release --tenant-pseudonym tenant_<24-hex-hmac> --model-root models
```

The script verifies SHA-256 checksums, checks the tenant pseudonym, copies to `models/tenants/<tenant-pseudo>/releases/<release-id>/`, and atomically replaces `current`. Never overwrite a release or point a tenant at another tenant's artifact.

Classical scikit-learn TF-IDF/SVD and word/character n-grams remain CPU operations. The PyTorch BPR/RBM/two-tower/ranker/recent-q/byte/word models can use CUDA; serving selects CUDA if available and otherwise CPU. A GPU reservation does not turn CPU operations into GPU kernels. No real training was executed in this development runtime because it exposes no NVIDIA CUDA GPU.

## 7. Online inference request path

1. Public edge (managed CDN/WAF) and API gateway enforce HTTPS, request size, coarse IP abuse limits and routing.
2. FastAPI request middleware validates access-token signature/type for context annotation and applies shared Redis sliding-window limits. The authorization dependency additionally checks active user membership in an active tenant registry row.
3. Recommendation endpoint obtains the tenant/user profile and tenant-namespaced Redis features, creates a request envelope `{tenant_id,user_id,request_type,catalog_scope,timestamp,request_id}`, and bounds candidate generation.
4. Internal client HMAC-pseudonymizes identifiers and calls only the configured internal inference URL with a shared secret and timeout.
5. The inference load balancer distributes calls using least-connections across replicas. Each replica validates the secret, validates the envelope and candidate payload, and loads only the tenant-matching model release.
6. Tier-1 retrieval/ranking runs for every request. Low-margin requests with adequate history can use Tier-2 recent-q/byte/word models. Cold-start users/items/tenants use metadata/profile/popularity fallbacks.
7. API maps returned HMAC work IDs back only to the original candidate set; unknown IDs cause the model response to be rejected.

The internal model server is not exposed through the public Ingress. A single GPU model process defaults to one worker; avoid multiple Uvicorn workers per GPU because each worker may allocate a separate model copy. Scale replicas to available GPUs or use an explicit GPU sharing/MIG policy. The current model service loads tenant release data into a bounded LRU cache.

## 8. Feature store and latency expectations

Redis keys are generated centrally by `tenant_feature_key(tenant_id,user_id)` as `pustakosh:tenant:<tenant>:user:<user>:features:v2`. Rate-limit keys are also namespace/hash derived. The API stores long-lived editable preferences in PostgreSQL and short-lived aggregate features in Redis with a five-minute TTL; PostgreSQL `UserFeatureSnapshot` is the durable fallback. Static metadata is passed in candidate batches/model artifacts; real-time query intent is computed from request context.

The repository has not measured P99 under production load. Sub-1ms feature retrieval and sub-100ms end-to-end inference are targets, not verified results. The recommendation API still computes a bounded candidate pool and performs database-backed profile lookup; load testing and precomputed candidate refresh are required before claiming those targets. Kafka/Flink streaming and background feature workers are not implemented in this release.

## 9. Metadata import queue, CDN/WAF, monitoring, backups

- **SQS import flow:** The API accepts a CSV object key only beneath `tenants/<tenant-slug>/imports/`, writes a tenant-scoped `MetadataImportJob` and `OutboxEvent` in the same transaction, then returns. A separate dispatcher with an explicit tenant ID publishes `{job_id, tenant_id}` to SQS. The API never accepts a client-selected bucket or external URL. The dispatcher claims outbox events conditionally and recovers stale claims; duplicate publication is safe because the consumer rechecks and conditionally claims the job. The worker verifies the active tenant and the tenant-specific key again, checks object size, writes to a private temporary directory, and calls the metadata CSV importer with that tenant slug. Job state is available from `/api/v1/admin/import-jobs`; failed jobs can be retried by an authorized editor/admin.
- **Duplicate delivery:** SQS delivers at least once. The dispatcher recovers stale `publishing` outbox claims after 10 minutes. The worker claims jobs with a conditional database update, treats completed jobs as acknowledged, and recovers stale `processing` jobs after 13 hours. The worker uses SQS maximum visibility timeout (12 hours) so a duplicate delivery can safely observe the active claim before recovery; configure a redrive policy and DLQ. Use per-tenant S3 bucket prefixes and IAM roles restricted to required queue and object permissions. A transactional outbox closes the commit-to-publish loss window. A dispatcher crash after SQS accepts a message but before the outbox row is marked published can still produce duplicate delivery; consumer-side conditional job claims make this harmless. Monitor dead outbox rows and failed jobs.
- **Docker worker:** Start with `docker compose --profile queue up --build -d metadata-dispatcher metadata-worker`. This requires `SQS_METADATA_IMPORT_QUEUE_URL`, `METADATA_IMPORT_BUCKET`, `METADATA_IMPORT_TENANT_ID` for each tenant-scoped dispatcher, `AWS_REGION`, and workload credentials (instance role/IRSA or a narrowly scoped dev profile). No long-lived cloud access key should be committed in `.env`.
- **Native worker:** After provisioning the same SQS/S3/IAM resources and configuring `.env.local`, run `PUSTAKOSH_ENV_FILE=.env.local ./scripts/run_local_metadata_dispatcher.sh` (one process per tenant) and `PUSTAKOSH_ENV_FILE=.env.local ./scripts/run_local_metadata_worker.sh` under service managers.
- **CDN/WAF:** Nginx gateway and ingress examples are origin proxies, not a managed CDN/WAF. Provision Cloudflare, AWS CloudFront + WAF, or equivalent; enable OWASP Core Rule Set/managed rules in detection mode then tune/enforce, lock the origin to edge IPs, and validate cache rules. Cache only anonymous public catalog GETs; never cache authenticated reader data. See `docs/EDGE_WAF.md`.
- **Metrics/tracing:** No Prometheus scrape endpoint or OpenTelemetry spans are implemented. `infrastructure/monitoring/README.md` defines recommended metrics/alerts; do not interpret this as a deployed observability stack.
- **Backups:** `infrastructure/scripts/backup-postgres.sh` and `restore-postgres.sh` cover local Compose PostgreSQL. Off-host encrypted backups/PITR are a managed-DB responsibility. Restore is destructive and guarded.

## 10. Kubernetes

The manifests are deployment templates and require a real registry, immutable image tags, Kubernetes cluster, ingress controller, TLS, managed PostgreSQL, managed Redis, external secret integration, storage classes, and NVIDIA GPU Operator/device plugin. Apply the base stack first, then the GPU inference overlay. After applying the overlay, explicitly patch the API ConfigMap with `MODEL_INFERENCE_URL=http://pustakosh-gpu-inference:8001` and restart API pods; the inference overlay intentionally does not silently mutate base API configuration. Apply migrations as a one-off Job before API rollout. GPU inference is separate from the API. Follow `infrastructure/kubernetes/README.md` and run `kubectl kustomize`, `kubectl apply --dry-run=server`, and staging rollout tests before production.

## 11. Verification requirements before public launch

Build images and frontend with pinned dependencies; run PostgreSQL migrations/integration tests; validate edge/WAF bypass protection; run tenant BOLA tests; measure p50/p95/p99; test Redis and DB outage modes; run GPU OOM/cold-start and replica tests; verify immutable artifact checksum/tenant rejection; perform restore drills; and conduct security scanning/incident response exercises.


### PostgreSQL vector extension

The Compose database image is pinned to `pgvector/pgvector:0.8.0-pg16`, so Alembic migration `0019_pgvector_embeddings` can create the `vector` extension and HNSW indexes. For managed PostgreSQL, use PostgreSQL 16 with a compatible pgvector extension preinstalled and ensure the migration role is permitted to run `CREATE EXTENSION IF NOT EXISTS vector` (or have the DBA provision it before migrations). SQLite remains a development/test option and has no vector ANN support.
