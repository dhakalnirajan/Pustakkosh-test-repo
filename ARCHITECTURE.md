# Pustakosh architecture

## Runtime topology

```mermaid
flowchart LR
  Browser[React + TypeScript SPA] --> Edge[CDN/WAF - provisioned externally]
  Edge --> Proxy[HAProxy / NGINX / Ingress]
  Proxy --> Web[Static frontend]
  Proxy --> API[Stateless FastAPI replicas]
  API --> PG[(PostgreSQL - tenant registry + catalog + reader data)]
  API --> Redis[(Tenant-prefixed features + shared rate limits)]
  API --> SQS[SQS metadata import queue]
  SQS --> Worker[Metadata import worker]
  Worker --> S3[(Tenant-scoped metadata CSV objects)]
  Worker --> PG
  API --> LB[Internal least-connections inference LB]
  LB --> Model[CPU/CUDA PyTorch model server replicas]
  Colab[Self-contained Colab training notebooks] --> Exports[Immutable pseudonymized tenant exports]
  Exports --> Models[Immutable tenant model releases]
  Models --> Model
  Sources[Open Library / Google Books metadata] --> Dump[Dump fetch + join/import scripts]
  Dump --> PG
  Browser -. PDF/TXT stays browser-local .-> Reader[Local reader]
```

The application API is a stateless modular monolith. PostgreSQL is the source of truth for the tenant registry, catalog metadata, identity, reader data, and import-job state. Redis provides shared rate limiting and a namespaced low-latency feature cache, not the canonical profile store. The SQS worker is an asynchronous metadata CSV importer; behavioral Kafka/Flink streaming is not part of this version.

## Tenant and data model

Every user is a member of one tenant. Tenant status and subscription tier are stored in a registry row. Authenticated API scope comes from a verified JWT and is revalidated against that registry; a request body or URL cannot override it. The public catalog is represented by the `public` tenant, while private tenants hold isolated catalog and reader state. Every catalog/data operation includes an explicit tenant predicate, including foreign-key joins. Authors are tenant-owned and legacy global author rows are split by migration `0010_tenant_scoped_authors`.

Main domain entities:

- `Tenant`, `User`: active/suspended tenant registry, tier, membership, roles and password hash.
- `Work`, `Edition`, `Author`, `WorkAuthor`, `SourceRecord`: intellectual works, edition-specific identifiers, tenant-owned authorship and provenance.
- `Collection`, `CollectionItem`: private/public reader shelves.
- `Rating`, `ReadingProgress`, `Activity`, `RecommendationFeedback`: explicit and behavioural reader signals.
- `ReaderProfile`, `UserFeatureSnapshot`: durable editable preferences and derived summary features.
- `RefreshSession`, `JITRoleGrant`, `AuditEvent`: refresh lifecycle, temporary privilege, and privileged-action audit.
- `MetadataImportJob`: tenant-owned asynchronous S3 CSV import state.

ISBN identifies an edition, not necessarily a unique work. Title/author/year matching is a candidate signal only; translations, transliterations, series and alternate author names require provenance and editorial adjudication. The schema is metadata-only; no full book text or reader-uploaded file is persisted.

## Runtime and deploy modes

Both execution paths are supported:

- Native development: `.venv`, Vite HMR, Uvicorn reload, SQLite by default; optional PostgreSQL/Redis.
- Native production: PostgreSQL + Redis, Alembic one-shot migrations, Vite-built static assets, Uvicorn API and separate model process behind Nginx/TLS.
- Docker development: Compose + `docker-compose.dev.yml` source mounts/HMR.
- Docker production: Compose Postgres, Redis, migration, API, web and HAProxy; optional SQS worker and private GPU inference/LB profiles.
- Kubernetes templates: API/web, one-shot migration, HPA/PDB/NetworkPolicy and separate GPU inference. Cloud WAF/CDN, IAM, managed data services and secret manager are provisioned externally.

See `docs/INFRASTRUCTURE.md` and `infrastructure/kubernetes/README.md`.

## API and personalization

All application routes are under `/api/v1`. The current API surface includes auth/session rotation, profile/preferences/interests, tenant-scoped catalog/edition writing, collections, ratings, reading progress, activities, recommendation feedback, recommendation retrieval, JIT editor grants, audit read, tenant registry read and SQS metadata import jobs.

Reader preferences are editable durable data. Behavioural events refresh tenant/user feature aggregates stored in Redis with a PostgreSQL snapshot fallback. Recommendation requests are authenticated, rate-limited, request-context annotated and tenant scoped before model inference. The UI samples explicit positive/negative recommendation feedback at a high rate during initial onboarding and tapers it as feedback volume rises, with a minimum sample rate retained.

## Metadata acquisition and dataset creation

- `scripts/fetch_metadata_dumps.py` fetches official Open Library works, editions and authors dumps; `ml/pustakosh_ml/export_openlibrary.py` joins dump records into metadata-only CSV.
- `scripts/import_metadata_dumps.py` imports to a provisioned tenant using stable source identifiers, edition identifiers, tenant-scoped author records, normalization and source provenance.
- The modelling dataset workflow has only three user-facing operations: seed multi-tenant fixtures, export one tenant with the adapter-pattern versioned export, and load/validate that export.
- PostgreSQL export uses native `COPY (SELECT ... WHERE tenant_id = explicit_numeric_tenant)` rather than unrestricted database scans. HMAC redaction of tenant, user and work identifiers is mandatory before persistent dataset output. Versioned folders are immutable; a `latest` symlink is atomically replaced; only small manifests/checksums should be committed to Git.

## Recommendation models and inference

The self-contained Colab notebooks include:

1. Tenant popularity prior.
2. Word/character N-gram TF-IDF metadata matching and bigram/trigram item transition models.
3. BPR matrix factorization.
4. Two-tower user/item model with offline item vectors.
5. Scaled MLP Tier-1 ranker.
6. Recent-Q sequence attention.
7. Small byte-level and word-level history Transformers, each with a 20-minute optimizer-step budget when CUDA is available.
8. Optional multilingual pretrained embedding extraction; serving does not import Hugging Face.

The serving service implements custom PyTorch inference models and custom tokenization. The API maps database IDs to deterministic HMAC pseudonyms, forwards a signed internal request envelope over a shared-secret protected private endpoint, then maps response IDs back only if they were in the input candidate set. The model server checks tenant release ownership and uses CUDA when available, CPU otherwise.

The production recommendation path is a multi-stage approximation, not the full advertised at-scale architecture: tenant/profile/popularity/metadata candidates are bounded in the API; a tenant model release optionally adds two-tower/BPR/MLP features; tier-2 recent-Q and history sequence models can be consulted when the tier-1 margin is uncertain. A CPU baseline remains available. FAISS/ScaNN/Milvus ANN, nightly user recommendation materialization, true online streaming updates, distributed DDP/FSDP training, and a measured sub-100ms SLA are not included yet.

## Artifact layout and governance

```text
models/
  tenants/<tenant-pseudonym>/
    releases/<immutable-release-id>/
      manifest.json
      item_ids.json
      item_metadata.json
      *tokenizer.json
      *.pt
      *.npy / *.npz
      metrics, plots and scaler state
    current -> releases/<release-id>
```

A release is tenant-bound, checksum-validated and immutable. It includes item maps, model states, feature scalers, tokenizer vocabulary, preprocessing/config, evaluation metrics and provenance. Do not train or serve one tenant's private interactions in another tenant's model. A new export/release never mutates previous data or model versions.

## Trust boundaries and operational gaps

The browser does not talk to the model service. The API owns JWT validation, tenant membership, object-level permissions, rate limits and request context. Only the worker accesses the private import bucket via its assigned IAM role. CDN/WAF, managed TLS, SIEM, metrics/traces, cloud IAM, storage encryption, SQS DLQ, production load testing, security penetration testing and DB restore drills require real environment configuration and are not supplied by local source code alone. Refer to `docs/SECURITY.md` for the exact implementation boundary.
