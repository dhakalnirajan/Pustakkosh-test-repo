# External Book Data Sources, Rights, and Visual Attribution

Pustakosh treats catalog metadata, community rating aggregates, and individual review text as three different data classes. A source being technically downloadable does **not** mean that its contents can automatically be imported into a commercial catalog, cached at the CDN, displayed to readers, redistributed, or used for model training.

## Supported adapters

| Source | Data available | Fetch/adapter | Production stance |
|---|---|---|---|
| Open Library | Work/edition metadata, authors, subjects, ISBNs, cover references | `ml/pustakosh_ml/connectors.py` (`OpenLibrary`); bulk source via official monthly dumps | Use the official API for low-volume lookup and dumps for bulk. Send a descriptive `OPENLIBRARY_CONTACT` User-Agent. Do not scrape HTML or use the API as an unbounded high-traffic backend. Respect Open Library attribution and field-level terms. |
| Library of Congress | Public bibliographic records, contributor, subject, date, record images/links | `LibraryOfCongress` connector | Preserve record URL and check rights for images/individual assets. |
| Google Books | Volume metadata, ISBNs, publisher/date, thumbnail links, rating aggregate where returned | `GoogleBooks` connector | Disabled until `GOOGLE_BOOKS_TERMS_REVIEWED=1`. In commercial mode it additionally requires `GOOGLE_BOOKS_COMMERCIAL_AUTHORIZED=1`; public aggregate display also requires `GOOGLE_BOOKS_PUBLIC_DISPLAY_AUTHORIZED=1`. These flags require actual written authorization where applicable. Do not assume Google Books content or thumbnails are redistributable. |
| Bright Data Goodreads Books | Goodreads title/author/summary/genres/date, average star rating, number of ratings/reviews, star-distribution aggregates | `scripts/fetch_external_datasets.py --source goodreads_brightdata` | Large snapshot; download limit defaults to 2 GiB. The referenced dataset card reports roughly 3.91M rows and an 8.29GB CSV. The source's Bright Data MSA controls use. An approved `metadata_import` attestation is required; `training_use` is independently required before book metadata from this source can enter a tenant training export; `public_display` is independently required to expose community statistics. |
| `buithien/BooksLibrary` | Title, authors, descriptions, categories, publisher, price, publication date | `--source books_library` | Dataset card claims MIT, but the README/provenance is incomplete. Attestation is required before DB import and public display; `training_use` is additionally required before records enter model-training exports. |
| `buithien/BooksDataset` | ISBN/title/author fields | `--source books_dataset` | Dataset card claims MIT, but the README/provenance is incomplete. Attestation is required before DB import and public display; `training_use` is additionally required before records enter model-training exports. |
| Kaggle Amazon Books Reviews | Book details plus review records (`review/text`, `review/score`, date, summary, etc.) | `--source amazon_kaggle`, then `scripts/normalize_kaggle_books_reviews.py` | The Kaggle page's exact rights and underlying review rights need review. Fetching/normalization requires `metadata_import=true`; book metadata enters model-training exports only with separate `training_use=true`; writing local review text for experiments requires `review_training=true`; showing individual excerpts requires `review_display=true`. Review display can be enabled without review-text training. Reviewer IDs/profile names are discarded. Keep raw/review-training files private and outside Git. |

| User-supplied Hugging Face candidates | Intended role | Implementation/rights status |
|---|---|---|
| `open-index/open-library` | Canonical works, editions, authors and rating-log source | Candidate only. Existing official Open Library dump importer remains the validated bulk path. The HF dataset's configs, exact schema, revision, source terms and overlap with official dumps must be audited before enabling it. |
| `pfaha/goodreads-books` | Goodreads work/edition metadata, contributors, genres, series, ISBNs, publication details, average rating and aggregate counts | `--source pfaha_goodreads` | Implemented but disabled until a source-specific attestation is supplied. The dataset card declares `other`, says the data was collected from public Goodreads pages for research/education, and warns against commercial use without verifying applicable terms. The fetcher selects only `raw/books-part*.parquet`; commercial import requires separate `commercial_use_authorized=true`, in addition to metadata/training/display permissions. No reviewer IDs or raw review bodies are present in this adapter. |
| `meganariley/open-shelf` | Book metadata, ISBN, author names, publisher, format, page count, year, community rating aggregates, genre/mood tags | `--source open_shelf` | Implemented but disabled pending rights review. The fetcher selects only `books.parquet`, never `contributions.parquet` (which contains contributor usernames). Individual Goodreads shelves, ratings, dates and usernames are deliberately discarded. ODC-By attribution and the personal-Goodreads-export seed provenance both require review. |
| `biglam/doab-metadata-extraction` | DOAB bibliographic fields, abstracts, record-level license labels | `normalize_doab_metadata` (metadata-only staging adapter) | Bulk fetch is deliberately disabled: the dataset also contains page images, page text, PDF paths and raw MARC. Only projected bibliographic fields may be used; never download or store page images, PDF files or extracted page content. CC BY-NC records require explicit commercial-use approval before product import. |
| `empathyai/books-ner-dataset` | Title/author NER patterns for search | Search-training corpus only, not catalog rows. NER text/labels require a separate training-use review. |
| `microsoft/kitab` | Author–work graph for author-centric retrieval | Graph enrichment candidate; edges must resolve to canonical tenant-local author/work IDs and are not reader preference signals. |

The six repositories remain `default_enabled=false`. pfaha Goodreads and OpenShelf now have explicit normalizers and safe default file selection, but fetch/import remains blocked until rights attestations are supplied. DOAB bulk download remains disabled because the repository contains page images and extracted page text; its adapter only projects metadata fields. `open-index/open-library` is a 150M+ multi-config catalog snapshot and is redundant with the official Open Library dumps already supported by Pustakosh; the existing official dump importer remains the validated bulk path. `empathyai/books-ner-dataset` is an English-only CC0 corpus of synthetic title/author search queries derived from Project Gutenberg catalogues, not a book catalog. `microsoft/kitab` is an author-centric constraint-retrieval evaluation dataset, not reader interaction data. Pin repository revisions, inspect configs and licenses, preserve checksums, and obtain source-specific permissions before use. Do not merge snapshots with official Open Library dumps without source-key/ISBN/work fingerprint reconciliation.

### Goodreads: aggregates are not review text

The Bright Data Goodreads data dictionary provided for this project includes average star rating, rating count, review count, and a 1–5 star community breakdown. It does not list individual reader review bodies. Pustakosh therefore displays Goodreads-derived rating/distribution aggregates with attribution when cleared, but it will not fabricate review excerpts from counts or summaries. Individual review text comes from a separate source and must pass its own display-rights gate.

The old UCSD/McAuley Goodreads dataset page describes a 2017 academic collection with academic-use and non-redistribution restrictions. Do not use that dataset in commercial production. Goodreads' historical public API program stopped issuing new keys; do not scrape Goodreads pages or depend on undocumented private endpoints. Obtain current access through a licensed provider or rights-cleared export.

## Rights attestation workflow

1. Copy `config/source-rights.example.json` to `config/source-rights.local.json` (the local file is ignored by Git).
2. Have the organization review the actual license/contract for the exact dataset version, purpose, geographic scope, caching, commercial use, model training, attribution, derivative outputs, and deletion obligations.
3. Fill `approved_by`, `terms_url`, and a review expiry. Set only the purpose flags actually approved.
4. Fetch to `data/raw/` or `data/cache/`, normalize to `data/import/`, then import with `scripts/import_catalog.py --rights-attestation-file config/source-rights.local.json`.
5. Keep the resulting fetch/import manifest and license/attribution details. Never commit raw downloads, reviewer text, credentials, or the local attestation.

`metadata_import`, `training_use`, `public_display`, `review_training`, and `review_display` are separate permissions. Import permission alone never authorizes model training. Every `source_records` row has a `training_allowed` flag; the tenant dataset exporter includes only works with a tenant-matched source record whose flag is true. Existing source records migrate to `false` and must be re-attested before entering future exports. Open Library, Library of Congress, and Google Books rows are training-ineligible by default; the corresponding `*_TRAINING_AUTHORIZED=1` environment setting is an explicit operator decision, not an assumption about rights. A `review_training` permission never implies `review_display`, and neither permission implies `training_use` for book metadata. A source `public_display` flag never implies that its cover images may be mirrored or redistributed. Image/cover handling must be assessed independently.

The sample attestation deliberately has every permission set to `false`; it is not a legal approval. Every active attestation must name a real `approved_by`, include an HTTPS `terms_url`, and an unexpired ISO `expires_at`. Fetch, normalization, and database import enforce these fields independently. The normalized fetch manifest records both `public_display` and `training_use`; a CSV `training_allowed` field by itself cannot override a denied source attestation. Source metadata and external cover-image rights are separate. Covers are not copied into the Pustakosh database; the browser loads only HTTPS URLs from the allowlisted catalog image hosts. Unknown hosts are discarded at normalization/import time and blocked by the frontend Content Security Policy. The importer rejects restricted sources when the required attestation is absent or expired. Rights attestations are operational controls, not legal advice and not a substitute for reviewing the actual provider contract.

## Fetch and import examples

Install optional fetch dependencies:

```bash
pip install -r ml/requirements-ingestion.txt
cp config/source-rights.example.json config/source-rights.local.json
# Edit local rights attestation before enabling any restricted source.

python scripts/fetch_external_datasets.py --source books_library \
  --rights-attestation-file config/source-rights.local.json
python scripts/fetch_external_datasets.py --source books_dataset \
  --rights-attestation-file config/source-rights.local.json
# The pfaha Goodreads dataset has an explicit commercial-rights gate.
python scripts/fetch_external_datasets.py --source pfaha_goodreads \
  --rights-attestation-file config/source-rights.local.json
# OpenShelf downloads only books.parquet, never the contributor table.
python scripts/fetch_external_datasets.py --source open_shelf \
  --rights-attestation-file config/source-rights.local.json

# Large Goodreads file: explicitly raise the limit only after confirming storage/terms.
python scripts/fetch_external_datasets.py --source goodreads_brightdata \
  --max-download-gb 12 --rights-attestation-file config/source-rights.local.json

# Kaggle CLI credentials are required; the fetch script does not accept credentials as flags.
python scripts/fetch_external_datasets.py --source amazon_kaggle \
  --rights-attestation-file config/source-rights.local.json
python scripts/normalize_kaggle_books_reviews.py \
  --rights-attestation-file config/source-rights.local.json

# Import book metadata first, then derived ratings, then only rights-cleared review excerpts.
python ml/pustakosh_ml/import_catalog.py --input data/import/amazon_kaggle/amazon_books_metadata.normalized.csv \
  --database-url "$DATABASE_URL" --tenant public --rights-attestation-file config/source-rights.local.json
python ml/pustakosh_ml/import_catalog.py --input data/import/amazon_kaggle/amazon_review_aggregates.normalized.csv \
  --database-url "$DATABASE_URL" --tenant public --rights-attestation-file config/source-rights.local.json
# Run this only when review_display=true and metadata_import=true are both authorized.
python ml/pustakosh_ml/import_catalog.py --input data/import/amazon_kaggle/amazon_reviews_display_approved.normalized.csv \
  --database-url "$DATABASE_URL" --tenant public --rights-attestation-file config/source-rights.local.json

# Import metadata/community aggregates from other providers with the same tenant-scoped command.
python ml/pustakosh_ml/import_catalog.py --input data/import/books_library.normalized.csv \
  --database-url "$DATABASE_URL" --tenant public --rights-attestation-file config/source-rights.local.json
```

The Kaggle normalizer writes three distinct products under the ignored `data/import/amazon_kaggle/` directory: (1) book metadata, (2) per-book aggregates computed from rating rows using a disk-backed SQLite accumulator (average rating, rating count, review count, and 1–5 distribution), and (3) reviewer-pseudonym-free individual text for local/approved training. It writes a fourth file for public review excerpts only when both `metadata_import` and `review_display` are attested. Import metadata first, aggregates second, and display-approved review text last so review rows match existing works. The local review-training file is written only when `review_training=true`, is never imported into the catalog or committed to Git, and is not automatically injected into the book-metadata export. If only `review_display=true` is approved, the normalizer writes only the permitted display file and does not produce a private review-training copy. Book metadata rows and derived aggregate rows carry `training_allowed` only when `training_use=true`. The normalizer writes SHA-256 input/output hashes and a small manifest under `data/manifests/`.

## Ratings and review UI

- Book cards show source-derived community average rating and rating volume separately from Pustakosh's own user rating.
- Book details render attributed community-source cards and their 1–5 star histogram.
- Only `ExternalBookReview.display_allowed=true` records can be returned by the public review endpoint.
- Review excerpts include attribution and source links when supplied; reviewer identity is not stored.
- If a dataset has review counts but no review bodies, the detail page says so instead of inventing review text.
- Cover images are referenced from their source URL; Pustakosh does not download book files or mirror artwork by default.

## Deduplication and provenance

Import matching order is ISBN-10/13 within the current tenant, then normalized title within that tenant. Source records retain a source name, source key, payload hash, and source provenance. A matching collision by title without ISBN is not proof of identical edition; editions remain separate records. Reconcile ambiguous titles before bulk import and inspect each fetch manifest.


## Hugging Face embeddings and custom inference

The default multilingual checkpoint is `intfloat/multilingual-e5-small` (BERT-compatible 12-layer, 384-dimensional encoder). It is downloaded once by `scripts/export_hf_minilm_weights.py`; the exporter converts the checkpoint and tokenizer model into Pustakosh's native artifact layout. Runtime code is implemented in `ml/pustakosh_ml/models/native_minilm.py` using PyTorch scaled-dot-product attention and standalone SentencePiece. The API does not import Transformers or SentenceTransformers. E5 passage embeddings use the `passage: ` prefix and online query embeddings use `query: `. The notebook can also generate item vectors during training; serving reads precomputed tenant-bound vectors and invokes the native encoder only when an embedding request is explicitly needed.

Example (outside Colab):

```bash
pip install -r ml/requirements.txt
python scripts/export_hf_minilm_weights.py --model-id intfloat/multilingual-e5-small
python scripts/build_metadata_embeddings.py --catalog-csv data/tenant_catalog.csv --output-dir models/tenants/TENANT_HMAC/releases/2026-12-05T000000Z
python infrastructure/scripts/package-model-release.py --help
```

Pin a reviewed Hugging Face revision in production rather than trusting `main`; record the model-card license and source revision in the model release manifest. E5 model cards describe broad multilingual coverage but warn that quality varies for low-resource languages. Evaluate Nepali and Hindi retrieval offline with judged query-book pairs before turning the model on for all tenants.


## Production recommendation flow and research notes

Pustakosh separates offline model preparation, nearline feature refresh, and online request-time ranking. Metadata embeddings and item-tower vectors are computed offline; interaction-derived user/tenant features are refreshed in the feature pipeline; online requests use a hardened gateway, tenant-bound request context, candidate retrieval, light ranking, and a final policy/diversity reranker. A second-stage model is escalated only when the lightweight ranker reports low confidence or a close score margin. The latency budgets in `RECOMMENDATION_MODEL_DESIGN.md` are targets, not measured service-level claims. This is aligned with Netflix's published separation of personalization infrastructure into offline/nearline/online compute and its view that ratings are only one proxy for engagement.

The Book Orbit graph is a public read-only discovery feature. Guest users can search a public seed and inspect subject/author/language relationships. Authenticated users can add a private taste overlay and send mutations; the public graph endpoint never returns another reader's private interaction history.
