# Product requirements — Pustakosh

Pustakosh is a standalone, hybrid book-discovery and personalization platform for Nepali, Hindi and wider multilingual metadata catalogs. It stores bibliographic metadata and reader signals, not book files. User-provided PDF/TXT reader files remain browser-local.

## Product capabilities implemented in this source tree

- Catalog metadata ingestion from Open Library monthly works/editions/authors dumps and Open Library Search/Google Books metadata APIs; tenant-scoped dedupe, source provenance and CSV import.
- Reader registration/login, Argon2 password hashing, short-lived JWT access tokens, persisted refresh sessions with rotation/replay rejection, logout-all and per-session revocation endpoints.
- Tenant registry status/tier, tenant-derived authorization, RBAC and time-bounded JIT `catalog_editor` grants with reason and audit records.
- Search/browse, pagination, language/subject filters, book details, edition/ISBN metadata, catalog authoring, Book Orbit neighbours and public collections.
- Personal collections, likes/dislikes, wishlist/TBR, ratings, reading progress, activity signals, explicit reader preferences, derived interests and recommendation feedback.
- First-party reader reviews and comments with owner edit/delete, pending-by-default moderation, public approved-content endpoints, tenant-admin moderation queues and audit records; external review excerpts remain separate and rights-gated.
- Tenant-scoped recommendation candidate generation and optional private internal inference service with popularity/content/ngram/BPR/two-tower/MLP/recent-Q/byte/word Transformer artifact support and cold-start fallback.
- Multi-tenant seed data, single-tenant HMAC-pseudonymized versioned dataset export and validation loader.
- Two self-contained Colab notebooks: upload-export workflow and read-only direct database export workflow. Both create plots, evaluation output and downloadable model releases without Google Drive.
- Native and Docker dev/prod execution paths, a separate SQS metadata import worker, Kubernetes deployment templates, GPU inference, and internal least-connections inference load balancer.

## Product constraints and policy

- Never download or store full book files, page scans or the user's local reader files.
- Never trust tenant IDs supplied by browsers. Every user-facing query and relationship join is tenant scoped in the API/data layer.
- Dataset export requires an explicit tenant argument, filters in the SQL itself, HMAC-pseudonymizes tenant/user/work keys before writing, and emits immutable versioned files. Training notebooks never perform an unrestricted database table scan.
- Store only permitted metadata and cover references, preserve provider provenance, and review data licensing/attribution before a public catalog import.
- Recommendation feedback is explicit and stored per tenant/user/work/request. Prompt frequency decreases with recorded feedback but remains sampled. The 30-day model iteration is an evaluation checkpoint, not an unconditional model switch.
- Model inference must remain usable on CPU. CUDA is used only by implementations with GPU-native PyTorch kernels; scikit-learn/SciPy TF-IDF and n-gram computations remain CPU operations.

## Model training requirements

The notebooks implement candidate baselines and neural model families using temporal evaluation. They include popularity, word/character n-grams, bigram/trigram transition models, TF-IDF/SVD content, optional multilingual embedding extraction, BPR-MF, two-tower retrieval, scaled MLP ranker, recent-Q attention, and byte-/word-history Transformers. Each history Transformer is assigned 20 minutes of optimizer-step time when CUDA is available. Each run reports data/split statistics, EDA, validation/test ranking metrics, plots and a checksum manifest.

A model is not promoted merely because a timer elapsed or training loss fell. It must improve held-out temporal evaluation, language/tenant fairness, coverage, long-tail behavior and serving latency/memory. Feedback model upgrades should occur after approximately 30 days only when enough new feedback data is present and a candidate release passes evaluation; otherwise retain the current version.

## Explicitly incomplete or externally provisioned

- Public self-service tenant creation, invitation workflow, tenant billing/subscription enforcement and platform break-glass provisioning.
- MFA/passkeys, email verification, password reset, and migration from localStorage bearer tokens to HttpOnly refresh cookies with CSRF protection. Access tokens are now bound to persisted refresh-session JTIs for immediate server-side revocation.
- CDN/WAF resources, managed TLS/certificates, cloud KMS/secrets manager, IAM role bindings, managed PostgreSQL/Redis/S3/SQS, queue DLQ/retention, SIEM integration and centralized metrics/tracing.
- FAISS/ScaNN/Milvus ANN retrieval, nightly precomputed recommendation tables, Kafka/Flink online feature streaming, production bandit exploration updates and distributed multi-GPU training.
- Full observability-driven GPU autoscaling, real load testing, p95/p99 latency verification, DAST and independent penetration testing.
- EPUB reader and synchronized annotations. Full bibliographic catalog change-review workflow remains incomplete; first-party reader review/comment moderation is implemented.

See `BUILD_STATUS.md`, `docs/SECURITY.md` and `docs/RELEASE_CHECKLIST.md` for verified behavior and release blockers.
