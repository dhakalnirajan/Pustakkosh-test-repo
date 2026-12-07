# Pustakosh API reference

Base path: `/api/v1`. JSON is used unless a route returns `204 No Content`. The public API never accepts a client-provided `tenant_id` as an authorization scope. Authenticated identity and tenant membership are derived from the verified access token and revalidated against the tenant registry. Work, collection, author, edition, rating, progress, activity, feedback, and job lookups must remain in that tenant.

## Authentication and sessions

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `POST` | `/auth/register` | No | Register a reader in an active tenant (defaults to `public`) |
| `POST` | `/auth/login` | No | Login; `tenant_slug` is a query parameter |
| `POST` | `/auth/refresh` | No | Rotate a single-use refresh token |
| `POST` | `/auth/logout` | No | Revoke the supplied refresh token |
| `POST` | `/auth/logout-all` | Yes | Revoke all refresh sessions for current user |
| `GET` | `/auth/sessions` | Yes | List current user's active refresh sessions |
| `DELETE` | `/auth/sessions/{session_id}` | Yes | Revoke one owned session |
| `GET` | `/auth/me` | Yes | Current account and effective role |
| `DELETE` | `/auth/me` | Yes | Delete account after password confirmation |

Register body:

```json
{"email":"reader@example.com","password":"at-least-12-characters","display_name":"Reader","tenant_slug":"public"}
```

Login body: `{"email":"reader@example.com","password":"..."}`. The token response contains `access_token`, `refresh_token`, `token_type`, and `expires_in`. `/auth/me` and `/profiles/me` return both the permanent `role` and computed `effective_role`; the latter includes an unexpired JIT catalog-editor grant. Access tokens are short-lived and carry the JTI of their backing refresh session. Every authenticated request checks that the session is still active. Refresh credentials are rotated and their JTIs are stored server-side; reuse of a revoked refresh credential is rejected. Logout, individual session revocation and logout-all invalidate the associated access tokens on the next request.

## Reader profile and personalization

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/profiles/me` | Yes | Profile and effective role |
| `GET` | `/profiles/me/summary` | Yes | Counts for saves, ratings, collections, and reading progress |
| `GET` | `/profiles/me/preferences` | Yes | Read explicit editable preferences |
| `PUT` | `/profiles/me/preferences` | Yes | Replace validated preference fields |
| `GET` | `/profiles/me/interests` | Yes | Current subject/language affinity summary and interaction count |
| `GET` | `/profiles/me/saved-ids` | Yes | Saved work IDs for current reader |

Preference body:

```json
{
  "favorite_subjects": ["science", "Nepali literature"],
  "favorite_authors": [],
  "preferred_languages": ["ne", "en"],
  "avoid_subjects": [],
  "prefers_translated_works": true,
  "avoid_series": false,
  "reading_pace": "moderate",
  "custom": {"prefer_short_books": true}
}
```

Explicit, editable preferences are stored separately from derived behavioural features. The profile-interest endpoint summarizes tenant/user interaction signals; it is not a medical or demographic profile and should not be used to infer sensitive characteristics.

## Catalog and graph

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/catalog/filters` | No | Public-tenant language/subject values and count |
| `GET` | `/catalog/search` | No | Public catalog search with pagination |
| `GET` | `/catalog/works` | No | Compatibility list endpoint |
| `GET` | `/catalog/works/{work_id}` | No | Work, tenant-owned authors, editions, and provenance |
| `POST` | `/catalog/works` | Editor/admin | Create bibliographic work |
| `POST` | `/catalog/works/{work_id}/editions` | Editor/admin | Add an edition to an owned work |
| `GET` | `/graph/works/{work_id}` | No | Explainable subject/language neighbours in public catalog |

Search parameters: `q`, `language`, `subject`, `sort=title|newest|popular`, `limit` (1–100), `offset` (non-negative). Response shape: `{"items":[],"total":0,"limit":24,"offset":0}`. Search includes title, description, subject, author, and edition identifiers. A work represents a bibliographic intellectual work; ISBN, publisher, publication year, page count, and format are edition metadata. ISBN checksums are validated on writes. Duplicate candidates can return `409` for editorial review.

The catalog endpoints above intentionally address the shared `public` catalog. Authenticated tenant-specific access is resolved from the caller's tenant. Private-tenant catalog APIs are not exposed as a general client-selectable `tenant_id` parameter. Do not add one without a reviewed authorization design.

## Collections and reading

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/public/collections` | No | List public collections in the public tenant |
| `GET` | `/public/collections/{id}/items` | No | List books in a public collection |
| `POST` | `/collections` | Yes | Create a private/public shelf |
| `GET` | `/collections` | Yes | List owned collections; optional `include_public=true` |
| `GET` | `/collections/{id}` | Yes | Read owned or public collection |
| `PATCH` | `/collections/{id}` | Owner | Rename/change visibility |
| `DELETE` | `/collections/{id}` | Owner | Delete collection |
| `POST` | `/collections/{id}/items` | Owner | Add a work |
| `GET` | `/collections/{id}/items` | Yes | Read an owned or public collection |
| `DELETE` | `/collections/{id}/items/{work_id}` | Owner | Remove a work |
| `POST` | `/reading/{work_id}/progress` | Yes | Upsert percent/locator |
| `GET` | `/reading/progress` | Yes | List progress with work metadata |
| `DELETE` | `/reading/{work_id}/progress` | Yes | Remove progress |

Collection create body: `{"name":"Read next","is_public":false}`. Add-item body: `{"work_id":123}`. Progress body: `{"percent":35,"locator":"Page 92"}`. A private collection is never returned from public routes. Owner and tenant predicates are verified server-side for each collection and item operation.

## First-party reader reviews and comments

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `POST` | `/reviews` | Yes | Create or replace the current reader's review for a work |
| `GET` | `/catalog/works/{work_id}/reviews` | No | List approved public reviews |
| `GET` | `/reviews/me` | Yes | List the current reader's reviews, including pending/rejected state |
| `PATCH` | `/reviews/{review_id}` | Owner | Edit a review; edits return it to pending moderation |
| `DELETE` | `/reviews/{review_id}` | Owner | Soft-delete own review |
| `POST` | `/reviews/{review_id}/comments` | Yes | Submit a comment on an approved review |
| `GET` | `/reviews/{review_id}/comments` | No | List approved public comments |
| `DELETE` | `/review-comments/{comment_id}` | Owner | Soft-delete own comment |
| `GET` | `/admin/reviews` | Tenant admin | List a tenant's reviews by moderation status |
| `PATCH` | `/admin/reviews/{review_id}/moderation` | Tenant admin | Approve, reject, or hide a review |
| `GET` | `/admin/review-comments` | Tenant admin | List a tenant's comments by moderation status |
| `PATCH` | `/admin/review-comments/{comment_id}/moderation` | Tenant admin | Approve, reject, or hide a comment |

A review body is 10–10,000 characters; a comment is 1–3,000 characters. A reader has at most one review per work and can edit it. New or edited reviews/comments are private (`pending`) until a tenant administrator approves them. Only approved, non-deleted content is returned by public endpoints. The work review response includes the published review count, average reader rating and count of ratings. A user's own review state is available from `/reviews/me`. Moderation actions are written to the tenant audit log. External review excerpts remain a separate source-attributed, rights-gated dataset and are not treated as first-party Pustakosh reviews.

## Signals, ratings, and recommendations

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `POST` | `/ratings` | Yes | Create/update a 1–5 rating |
| `GET` | `/ratings/me` | Yes | List reader ratings |
| `DELETE` | `/ratings/{work_id}` | Yes | Remove a rating |
| `POST` | `/activities` | Yes | Record a supported reader event |
| `GET` | `/activities/me` | Yes | Read recent activity |
| `GET` | `/recommendations?limit=20` | Yes | Personalized ranked books |
| `POST` | `/recommendations/feedback` | Yes | Submit recommendation usefulness feedback |

Activity body: `{"work_id":123,"event_type":"view","dwell_seconds":12}`. Supported activity types are `view`, `click`, `save`, `start_reading`, `finish_reading`, `rate`, and `dismiss`. Feedback body: `{"work_id":123,"request_id":"request-id-from-recommendation","value":1,"reason":"matches_interest"}`. `value` must be `1` (useful) or `-1` (not useful); duplicate feedback for the same work/request is rejected. Feedback is tenant/user/work scoped and also contributes an activity signal.

Recommendation prompt sampling is most frequent for a reader's first five feedback responses, then decays as both per-reader and tenant-wide feedback volume increases while retaining a small ongoing sample. This is a sampling policy, not a hard 30-day retraining trigger. A model should be retrained only after sufficient validated signal volume and evaluation; calendar age by itself does not prove that a new model is better.

The online path has a tenant-scoped hybrid candidate generator and optional internal model service. The API computes bounded candidates and tenant/user features, then calls the configured private inference URL with a shared secret, request envelope, and HMAC-pseudonymized IDs. The internal model service can load only an artifact release whose tenant pseudonym matches the request. If the service is not configured, times out, or has no eligible artifact, the API's metadata/popularity/profile baseline remains the fallback. The model score is a ranking score, not a calibrated probability.

## Tenant administration, audit, and import jobs

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/admin/tenant` | Tenant admin | Read own tenant registry state/tier |
| `GET` | `/admin/audit` | Tenant admin | List tenant-scoped audit events |
| `POST` | `/admin/jit-grants` | Tenant admin | Grant temporary `catalog_editor` role to a tenant member |
| `GET` | `/admin/jit-grants` | Tenant admin | List tenant JIT grants |
| `DELETE` | `/admin/jit-grants/{grant_id}` | Tenant admin | Revoke a temporary grant |
| `POST` | `/admin/import-jobs` | Editor/admin | Queue tenant-owned S3 CSV import |
| `GET` | `/admin/import-jobs` | Editor/admin | List tenant's import jobs |
| `POST` | `/admin/import-jobs/{job_id}/retry` | Editor/admin | Requeue a failed tenant-owned import job |

JIT grant body: `{"user_id":123,"role":"catalog_editor","duration_minutes":60,"reason":"Time-limited metadata correction"}`. Duration is constrained to 5–240 minutes. Effective roles are checked server-side; frontend visibility is not an authorization control.

Import job body: `{"s3_key":"tenants/acme/imports/catalog.csv","source":"openlibrary-export"}`. The object key must be a tenant-owned key under `tenants/<tenant-slug>/imports/` and must end in `.csv`. The API writes the job and a tenant-scoped outbox event in the same transaction. A separate dispatcher publishes `{job_id, tenant_id}` to SQS. The dispatcher is configured for an explicit tenant ID; it can recover stale claims. If SQS accepts a message but the dispatcher crashes before marking the outbox event published, duplicate delivery is possible and is handled by the worker's conditional job claim. The worker rechecks job ownership, tenant status, S3 prefix and object size before importing. S3 bucket, IAM role, SQS queue and redrive/DLQ policy are deployment prerequisites. The import endpoint returns `503` if queue configuration or publish fails; inspect job status before retrying.

## Health and errors

- `GET /health`: process liveness.
- `GET /ready`: database connectivity check.
- OpenAPI docs are disabled by default in production and enabled in non-production environments.
- Validation failures: `422`; invalid authentication: `401`; role/ownership violations: `403` or non-disclosing `404`; duplicate objects: `409`; quota limit: `429`; unavailable required service: `503`.

Every authenticated resource route must retain a tenant predicate, an object ownership predicate, and a role/field-level permission check where appropriate. Additions to the API inventory must be documented and covered by cross-tenant negative tests.

## Sessions and personalization

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/auth/sessions` | Yes | List the current user's tenant-bound refresh sessions |
| `DELETE` | `/auth/sessions/{session_id}` | Yes | Revoke one owned refresh session |
| `POST` | `/auth/logout-all` | Yes | Revoke all refresh sessions for the current user/tenant |
| `GET` | `/profiles/me/preferences` | Yes | Read editable interests/preferences |
| `PUT` | `/profiles/me/preferences` | Yes | Replace validated onboarding and preference values |
| `GET` | `/profiles/me/interests` | Yes | Return derived subject/author affinity and recent activity counts |

Preferences include favorite/avoided subjects, authors, preferred languages, translated-work and series preferences, and reading pace. The UI displays a ranked interest profile, while the backend persists explicit preferences separately from derived features. Derived features combine weighted views/clicks/saves/reading completion, ratings and recommendation feedback. Redis uses tenant/user namespaced keys with a short TTL; PostgreSQL feature snapshots are the fallback.

## Recommendation feedback

`POST /recommendations/feedback` accepts `{"work_id":123,"request_id":"the-request-id-from-the-shelf","value":1,"reason":"optional"}` where `value` is `1` (useful) or `-1` (not useful). The backend requires a matching, unexpired recommendation impression for the same authenticated tenant, user, request ID, and work. It rejects invented/expired impression IDs and duplicate feedback, stores `+1/-1` plus an optional reason, mirrors a lightweight behavior event, and refreshes the user feature snapshot. A recommendation response stores tenant-scoped impressions for every returned item and includes a request ID plus a sampled `feedback_prompt` flag. At most one item is prompted per response; prompting is frequent for the first five feedback responses, then tapers as feedback volume grows both for the individual reader and across the tenant.

## Tenant administration and imports

| Method | Route | Auth | Purpose |
|---|---|---|---|
| `GET` | `/admin/tenant` | Tenant admin | Read tenant registry status/tier |
| `GET` | `/admin/audit` | Tenant admin | Read tenant-scoped privileged audit events |
| `POST` | `/admin/jit-grants` | Tenant admin | Create a time-limited catalog-editor grant |
| `GET` | `/admin/jit-grants` | Tenant admin | List tenant-scoped active/revoked grants |
| `DELETE` | `/admin/jit-grants/{grant_id}` | Tenant admin | Revoke a grant |
| `POST` | `/admin/import-jobs` | Catalog editor/admin | Queue a CSV import from the tenant's assigned S3 prefix |
| `GET` | `/admin/import-jobs` | Catalog editor/admin | List only this tenant's import jobs |
| `POST` | `/admin/import-jobs/{job_id}/retry` | Catalog editor/admin | Retry a failed tenant-owned import job |

The S3 key must be beneath `tenants/<tenant-slug>/imports/` and end in `.csv`. The bucket is fixed in server configuration; clients cannot supply a bucket or URL. The API sends a job reference to SQS. The worker revalidates tenant status, job ownership, key prefix and object size before import. Configure S3 bucket policies, workload identity/IRSA, queue visibility timeout, redrive policy and DLQ in the cloud account. Never grant the API or worker broad `s3:*` or cross-tenant bucket access.

## Model service boundary

The public recommendation route remains authenticated and tenant-scoped. It produces a bounded candidate set from the same tenant's catalog and optionally calls the private model service. The internal ranking service receives an HMAC-pseudonymized context envelope and candidate IDs, and has no PostgreSQL connection. It returns ranked candidate IDs only; the API rejects IDs outside the request's candidate set and maps accepted IDs to database records. Catalog semantic search is a separate query-embedding contract: `/internal/v1/embed-query` returns a validated query vector, and the API retrieves tenant/model-scoped pgvector candidates before RRF fusion with lexical candidates. These are distinct paths: model reranking is not the same operation as dense candidate retrieval.

## Reader interaction signals

`POST /api/v1/feedback/events` accepts `{ "events": [...] }` for authenticated readers. Each event has `work_id`, `interaction_type`, and optional `value`, `payload`, `request_id`, `session_id`, `surface`, and `idempotency_key`. Supported signals include impression/click/dwell, like/unlike/dislike, rating/rating_clear, wishlist, TBR, reading lifecycle/progress, recommendation feedback/dismissal, sharing, and Orbit actions. Collection add/remove/reorder are intentionally rejected here; use `/collections/{collection_id}/items` so membership changes remain authoritative in `collection_items`.

`GET /api/v1/catalog/works/{work_id}/state` returns only the authenticated reader's current like/dislike/rating/wishlist/TBR/reading state. Event writes are tenant-scoped and update `user_book_state` in the same transaction. Recommendation feedback events require a recent matching impression. Use a fresh idempotency key for each distinct action; reuse the same key only when retrying the same request.


### Catalog search modes

`GET /api/v1/catalog/search?q=...&mode=hybrid` supports `exact`, `lexical`, `semantic`, and `hybrid`. Hybrid uses RRF over lexical and pgvector semantic candidates. Semantic and hybrid require the configured private query-embedding service and PostgreSQL with pgvector; if unavailable, the API returns `503` rather than presenting lexical-only results as hybrid. Optional `language` and `subject` filters apply to both retrieval paths. PostgreSQL lexical ranking currently uses `websearch_to_tsquery` and `ts_rank_cd`, not exact Okapi BM25.
