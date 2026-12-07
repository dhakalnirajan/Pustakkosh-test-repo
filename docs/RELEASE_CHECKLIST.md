# Release and deployment checklist

## Before first public deployment

- [ ] Run the locked frontend dependency install, production build, unit tests, browser E2E and accessibility checks in CI.
- [ ] Run the full Alembic chain on staging PostgreSQL from a copy of the previous schema; take a backup before migration `0010_tenant_scoped_authors` because its downgrade intentionally refuses a lossy reverse merge.
- [ ] Run backend/ML tests plus PostgreSQL/Redis integration tests and two-tenant BOLA negative tests for all catalog, author, edition, collection, feedback, export, feature-store, JIT, audit, import-job, review, comment and moderation routes.
- [ ] Verify reader review/comment pending visibility, owner-only edit/delete, tenant-admin moderation, audit logging, spoiler presentation and rate-limit behavior on staging.
- [ ] Verify every external dataset's pinned revision, file selection, rights attestation, attribution, field-level retention and training/display gates; confirm OpenShelf contributor records and DOAB page/PDF content are not downloaded or imported.
- [ ] Provision production PostgreSQL and Redis with TLS, encryption at rest, least-privilege credentials, firewall restrictions, automated backups/PITR and tested restore.
- [ ] Provision SQS with encryption, redrive/DLQ policy, retention and alarms; assign API send-only permission and worker receive/delete permissions. Restrict S3 imports to the tenant import prefix and worker role.
- [ ] Configure external secret manager, random independent `SECRET_KEY`, `INFERENCE_SHARED_SECRET` and `DATASET_PSEUDONYMIZATION_KEY`; verify file/secret permissions and rotation runbook.
- [ ] Configure TLS 1.2+, HSTS, exact CORS origins, secure ingress, CDN/WAF with OWASP CRS, origin allow-list, rate rules and edge bypass tests.
- [ ] Run Open Library/Google Books source license/attribution review before any real dump acquisition. Start with a bounded import dry run and data-quality audit; verify sufficient disk and dump hash/gzip integrity.
- [ ] Run `scripts/generate_seed_data.py` in an isolated test database; verify tenant fixture separation and ensure synthetic interactions are not mixed into production export.
- [ ] Export one tenant with a read-only DB role, inspect manifest/row counts/pseudonyms/checksums, verify no raw IDs or reading content, then validate with `scripts/load_training_export.py`.
- [ ] Run both Colab notebooks on a GPU runtime; verify CUDA, exact 20-minute optimizer budgets for byte/word Transformers, chronological split/no leakage, evaluation plots, test metrics, inference smoke tests and release manifest.
- [ ] Compare each model to popularity and content baselines by language, coverage, NDCG/Recall/Hit@K, diversity, novelty and memory/latency. Do not promote based on loss or elapsed time alone.
- [ ] Promote a tenant-bound model release in staging. Test wrong-tenant rejection, CPU fallback, inference timeout fallback, model cache eviction, rollback and multiple model-serving replicas.
- [ ] Implement a transactional outbox/dispatcher before treating SQS submission as crash-proof; then test SQS redelivery/idempotency, malformed messages, invalid S3 prefixes, oversize files, worker restart, terminal failure and DLQ alarms.
- [ ] Run Docker Compose dev and prod, native dev and prod startup, Kubernetes server-side dry run and a staged rollout. Check that migrations run once, not once per API replica.
- [ ] Add structured logs, traces, API/DB/Redis/SQS metrics, GPU/DCGM metrics, SIEM forwarding, alert routing, anomaly baselines and incident response/e-discovery runbooks.
- [ ] Perform dependency/container scanning, secret scanning, SAST/DAST, SBOM generation/image signing and an independent OWASP API Top 10/ASVS assessment.
- [ ] Confirm reader PDFs/TXTs never appear in API request bodies, access logs, server storage or dataset exports.

## Model iteration and 30-day checkpoint

- [ ] Inspect signal quantity, freshness, source balance, tenant diversity, explicit-feedback response rate, and data quality after approximately 30 days.
- [ ] Export a new immutable tenant dataset; never overwrite the prior version or train by unrestricted application-table scans.
- [ ] Train candidate models with the same split/evaluation protocol as the production model.
- [ ] Shadow-score and compare by tenant/language/cohort; use a controlled canary/A-B design before promotion.
- [ ] Promote only if the candidate has adequate evidence of improvement and does not regress latency, memory, diversity, long-tail coverage, or safety constraints. Otherwise retain the previous release and gather more signals.

## Current known release blockers

- Full npm install/build/browser tests still need execution in a network-enabled CI environment.
- Add a transactional outbox/dispatcher to close the database-commit-to-SQS-publish crash window before high-assurance production.
- Docker Compose builds/startup and Kubernetes staging deployment have not been executed in the current environment.
- GPU training/inference has not been run on an NVIDIA GPU from this environment; execute the Colab notebooks and GPU service smoke tests on the intended hardware.
- Production PostgreSQL/Redis/SQS/S3/IRSA/IAM, CDN/WAF, managed secret store, TLS, monitoring/SIEM and backup/PITR are external provisioning tasks.
- LocalStorage bearer-token strategy and lack of MFA/password recovery/email verification require security hardening before broad public production. Session-bound access-token revocation is implemented but still requires staging verification under concurrency and multi-replica deployment.
- No independent security assessment, production load/latency test or incident drill has been performed.
