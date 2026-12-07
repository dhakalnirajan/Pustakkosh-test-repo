# Engineering roadmap

## Implemented source capabilities

- React/TypeScript frontend with search, filters, collections, local PDF/TXT reader, reader profile/preferences, inferred interest visuals, recommendations and feedback controls, Book Orbit and Catalog Studio.
- FastAPI backend with tenant registry, active-tenant revalidation, JWT/refresh sessions, session revocation routes, RBAC/JIT editor grants, audit events, tenant-scoped catalog/author/edition/reader records and validation.
- Metadata-only Open Library dump acquisition/join/import and provider API discovery scripts.
- Tenant-specific seed data, adapter-pattern export, mandatory HMAC pseudonymization, immutable versioned manifests/latest pointer and export loader.
- SQS/S3 CSV metadata import job endpoint and worker with tenant/key/size validation, retries and job status.
- Personalized API candidate generation, Redis tenant/user feature keys, PostgreSQL feature snapshots, tiered feedback prompting, optional private inference client and per-tenant model release loader.
- Self-contained Colab notebook pair with EDA, train/validation/test splits, classic baselines, BPR/Bernoulli-RBM/two-tower/MLP/recent-Q/byte/word Transformer model training, inference examples, plots, and downloadable manifest-backed model releases.
- CPU/CUDA PyTorch model service, internal least-connections inference LB, and native/Docker/Kubernetes deployment configurations.

## Next engineering milestones

1. **Release verification:** run npm CI build and browser E2E; execute PostgreSQL migrations and importer/export integration tests; validate Compose on Docker Engine; perform GPU inference on the actual deployment hardware.
2. **Identity hardening:** move refresh tokens to Secure/HttpOnly/SameSite cookies with CSRF defenses, add access-token session-version revocation, email verification, MFA/passkeys, password recovery and private-tenant invitations.
3. **Tenant assurance:** PostgreSQL RLS as defense-in-depth where practical, SQL lint/test guard for mandatory tenant filters, test tenant split migration on production backup, role review, permission matrix and repeated BOLA penetration tests.
4. **Search and catalog quality:** multilingual fuzzy/semantic retrieval, alternate names/transliteration and translation linkage, human entity resolution, import diff/review UI, source license tracking and error reports.
5. **Recommender scale:** benchmark model families by language and tenant; add ANN indexing only after candidate count/catalog scale warrants it; add offline batch precompute and candidate caching; evaluate bandit exploration with guardrails.
6. **Feedback iteration:** inspect signal volume and bias, run offline temporal A/B comparisons, retrain around the 30-day checkpoint only with sufficient new data, shadow-score, gradual canary and rollback.
7. **Operations/security:** managed CDN/WAF, SIEM export, telemetry/alerts, autoscaling based on SLO and GPU metrics, SQS DLQ alarms, encrypted offsite backups, restore and incident drills, SBOM/image signing and DAST.

## Non-goals for this iteration

- Storing book full text or user-uploaded reading files.
- Claiming sub-1ms feature reads, sub-100ms online recommendation latency, or million-item ANN scale without measurement.
- Automatic model rollout solely due to age or training-loss reduction.
- Assuming a free Colab GPU allocation, runtime duration or multi-GPU capacity is guaranteed.
