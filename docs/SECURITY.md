# Security architecture and control register

This file distinguishes controls present in this repository from controls that require the deployment owner or an external cloud service. It is not a SOC 2, ISO 27001, penetration-test, or OWASP certification.

## Identity, authentication, authorization

- Passwords are hashed with Argon2id (`argon2-cffi`). Passwords and refresh-token values are never stored in plaintext.
- Access JWTs are short-lived and signed with HS256 using `SECRET_KEY`. Each access token carries the JTI of its persisted refresh session; the API validates that session on every authenticated request. Refresh tokens have a distinct token type and JTI; refresh sessions are persisted, tenant-bound, single-use, rotated, and revocable. Individual session revocation, logout, and logout-all invalidate the associated access token immediately on its next request, not merely after access-token expiry.
- Every authenticated request resolves `user_id` and `tenant_id` from the signed access token. A request body, URL, query parameter, or client header cannot choose another tenant's application-data scope. Tenant status is rechecked in PostgreSQL on each authenticated request; suspended/inactive tenants are rejected even when a JWT has not expired.
- Permanent RBAC roles include reader, catalog editor, tenant admin and platform admin. Expiring JIT catalog-editor grants are tenant-bound, reasoned, audited, revocable, and cannot promote a reader to tenant administrator.
- Private-tenant self-registration is disabled. Public registration can only target the `public` tenant. A private-tenant invitation/provisioning workflow remains an owner/admin operation to implement.
- Object access checks include tenant and owner predicates. Catalog, editions, authors, collections, reader signals, profile features, feedback, sessions, JIT grants, audit events and import jobs are tenant-scoped. Query helpers require explicit `tenant_id` arguments.

## Tenant isolation and model artifact isolation

- Tenant registry rows store `status` and `subscription_tier`; PostgreSQL is the source of truth for application tenant status.
- Tenant-owned relational rows include `tenant_id`, with tenant-aware unique/index constraints and foreign keys where supported.
- Data export requires an operator-supplied tenant ID and applies tenant filters to catalog and signal queries and joins. HMAC-SHA256 pseudonymization of tenant, user and work identifiers happens inside the single export pipeline before the immutable output is published. The notebook loader validates checksums and the single tenant pseudonym.
- Training releases carry `tenant_pseudonym` in their manifest. Model serving only loads a release whose pseudonym matches the request envelope. The API pseudonymizes identifiers before calling the private model service and only maps results back through the candidate set it supplied.
- Redis feature keys and rate-limit keys are tenant/user namespaced or hashed. PostgreSQL snapshots are a durable fallback for user features.
- The export path uses PostgreSQL `COPY`/streaming adapter, not an application endpoint that scans all tenants. No raw data dump should be committed; only small manifests may be versioned.

## Input validation, network and SSRF

- Pydantic request models constrain lengths, ranges and enums. ISBN-10/ISBN-13 checksums are validated. Cover URL fields accept HTTPS only from an explicit host allowlist; caller-supplied arbitrary fetch URLs are not supported by the catalog API.
- Metadata dump fetching uses fixed Open Library dump endpoints. The importer parses local CSV/JSONL-derived rows and does not accept a client-selected URL to fetch from the API process.
- Request bodies and catalog fields are bounded; configure the edge request-size limit as well. Do not expose database, Redis, SQS, S3 or internal inference ports to the public internet.
- The model server is an internal-only service authenticated by `X-Pustakosh-Internal`, validates request context and pseudonymous IDs, and has no database credentials.

## Abuse controls, audit and operations

- The API rate-limits authentication by IP and recommendations independently by tenant and user. Production requires Redis for shared counters; Redis failure is fail-closed for protected rate-limited API requests. The in-process fallback is development-only.
- Privileged catalog writes, JIT grants and metadata-import job operations create tenant-scoped audit events. The tenant-admin audit endpoint is tenant-scoped.
- SQS metadata import jobs and their outbox events are committed in the same database transaction. A dispatcher configured for an explicit tenant ID publishes only job/tenant references. The worker rechecks the job/tenant, validates the tenant-specific S3 prefix and size, downloads to a private temporary directory, and imports only into that tenant. SQS is at-least-once; the worker claims jobs conditionally to avoid concurrent duplicate processing. Configure a queue DLQ/redrive policy and monitor failed jobs and dead outbox rows. A crash after the broker accepts a message but before the outbox row is marked published can cause duplicate delivery; the worker's tenant-filtered conditional job claim makes it idempotent. Monitor dead outbox rows and failed import jobs.
- Logs must omit access/refresh tokens, secrets, full signed URLs, raw user payloads, and private reading lists. Configure log retention, redaction, alerting and export to the tenant/operator SIEM at the platform layer.

## Encryption and deployment boundaries

- TLS termination is provided by the deployment edge/reverse proxy. `infrastructure/nginx/pustakosh.conf` is a sample TLS origin configuration; replace sample host/certificate paths and restrict trusted proxy IPs. TLS 1.2+ is required. Plain HTTP should only be used on loopback/private dev networks.
- PostgreSQL/Redis/S3 encryption at rest, key rotation, backups, PITR, KMS permissions and secret-manager delivery are deployment responsibilities. This repository does not encrypt every database field at the application layer.
- The CDN and managed WAF are external services. Put Cloudflare, CloudFront+WAF, or equivalent in front of the origin; enable OWASP CRS/managed rules, tune in detection mode, then enforce. Restrict origin access to the CDN/WAF. HAProxy/Nginx are reverse proxies, not substitutes for a managed WAF.

## Data classification, retention and deletion

- Public catalog metadata and cover references are separate from private reader signals, preferences, collections, ratings and progress. No full book contents or user reading files are uploaded or persisted.
- Account deletion cascades reader-owned records and refresh sessions. Retention schedules, export requests, tenant deletion/anonymization and secure erasure of backups require product/legal policy and operational implementation before public SaaS launch.
- Pseudonymized exports remain linkable within a tenant release; they are not anonymous. Treat them as restricted personal data, encrypt storage/transfers, control access, and delete them according to a retention schedule.

## Required pre-production security gates

1. Add HttpOnly/Secure/SameSite refresh cookies and CSRF protection; remove bearer tokens from localStorage. Add strict CSP and review XSS surfaces.
2. Implement email verification, password recovery, MFA or passkeys, account lockout/risk controls, private-tenant invite lifecycle and administrative role management.
3. Add tenant deletion/export, retention enforcement, backup expiry and user preference/activity deletion semantics.
4. Deploy managed CDN/WAF and prove origin bypass is blocked. Test OWASP CRS rules and rate-limit behavior.
5. Run tenant BOLA tests for every route, field-level authorization review, SQL query audit, SSRF test suite, SAST/DAST and dependency/secrets scans.
6. Configure immutable audit/log retention, SIEM forwarding, anomaly alerts, incident runbooks and evidence retention.
7. Run PostgreSQL migration/rollback tests, restore drills, concurrency tests, queue retry/DLQ tests and production load/latency tests.

## OWASP API and application security coverage

The current code has baseline mitigations for access control, authentication, injection through ORM parameterization, input validation, session-bound token rotation/revocation, rate limiting, outbound-host allowlisting, audit logging, and tenant boundaries. These controls reduce risk but do not prove security. The checks above remain mandatory; do not claim OWASP Top 10 compliance without independent test evidence.


## Recommendation inference artifact boundary

The internal model service accepts only HMAC-pseudonymized tenant/user/work identifiers. It loads a tenant-bound model release only after validating the release tenant pseudonym, rejecting synthetic-interaction artifacts, and verifying every SHA-256 manifest entry and required serving file. Returned item IDs are checked against the authenticated API candidate set before results are used. Keep model files read-only in serving containers and promote releases through the reviewed promotion script.
