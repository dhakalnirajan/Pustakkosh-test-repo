# Pustakosh recommendation system: model and serving design

## 1. Serving objective

Recommendations are a tenant-scoped retrieval → ranking → re-ranking cascade. The API is the public security boundary; the GPU model service is private and never accepts browser traffic directly. A recommendation request is authenticated, rate-limited and annotated before a candidate can reach model inference.

The serving contract is deliberately split:

- **Tier 0 / cold start:** tenant-scoped popularity, explicit onboarding preferences, metadata similarity and safe recency fallbacks.
- **Tier 1 / default path:** bounded candidate retrieval from metadata and precomputed item vectors, BPR/two-tower personalization and a capped Bernoulli-RBM reconstruction contribution where eligible tenant releases are available, followed by a small MLP ranker. Tenant and user features come from Redis or PostgreSQL snapshots. Business filters and repeat-item exclusion are applied after scoring.
- **Tier 2 / selective escalation:** recent-q attention and byte-/word-history Transformer classifiers are consulted only when Tier-1 margin is uncertain and sufficient user history exists. A fallback to Tier 1 occurs on model timeout, missing artifacts, bad checksum or tenant mismatch.

The numbers often quoted for ANN/ranking/re-ranking latency (10–30 ms, 5–20 ms, 1–5 ms) are design budgets, not measured Pustakosh metrics. The present candidate retrieval path still involves a bounded tenant-filtered SQL candidate query and in-process tensor scoring; FAISS/ScaNN/Milvus deployment, offline nearest-neighbor indexing and nightly precompute require catalog-scale latency testing before being added.

## 2. Models and role

| Model | Purpose | Training/runtime | Status in code |
|---|---|---|---|
| Tenant popularity prior | Cold start and fallback | Counts/decayed events; CPU | Trained in notebook; loaded as JSON |
| TF-IDF content | Metadata-based item similarity | scikit-learn/SciPy; CPU | Trained; vectorizer/SVD artifacts available |
| Word n-grams | Unigram/bigram/trigram text features | scikit-learn/SciPy; CPU | Trained as text features |
| Character n-grams | 2–5 character fragments for transliteration/spelling variation | scikit-learn/SciPy; CPU | Trained as text features |
| Item bigram/trigram | Next-work transition from recent sequence | Counts; CPU | Trained; transition tables serve online |
| BPR-MF | Implicit user/item collaborative score | PyTorch; CUDA or CPU | Trained in notebook; custom inference |
| Bernoulli RBM (CD-k) | Non-sequential co-consumption reconstruction from a reader's positive history | PyTorch; CUDA or CPU | Trained in both Colab notebooks and optional standalone CLI; custom inference contributes to Tier 1 |
| Two-tower | User-history tower + metadata item tower | PyTorch; CUDA or CPU | Item tower vectors precomputed; custom inference |
| Tier-1 MLP | Small feature reranker | PyTorch; CUDA or CPU; train-only scaler | Trained; custom inference |
| Recent-q attention | Attention over last q interacted books | PyTorch SDPA / CUDA or CPU | Trained; custom inference |
| Byte-history Transformer | UTF-8 byte sequence → next-item classifier | Custom PyTorch causal SDPA; CUDA or CPU | Trained for 20 minutes in GPU notebook; custom inference |
| Word-history Transformer | Multilingual word/punctuation sequence → next-item classifier | Same Transformer shape; CUDA or CPU | Trained for 20 minutes in GPU notebook; custom inference |
| Optional multilingual-e5 embeddings | Metadata-derived item vectors | Hugging Face allowed offline/build-time | Vector export only; no HF runtime |
| Contextual exploration prior | Cold-start exploration | CPU | Simple diagonal subject prior; not a full online LinUCB service |

The two history Transformers are sequence-to-next-book classifiers. They are not general chat/generative language models. Their objective is to learn a representation of metadata for interacted books and classify a likely next catalog item. They use item-class logits; vocabulary tokenization is custom. Pretrained multilingual-e5-small is an optional separate item-embedding stage, not a Hugging Face dependency of the Transformer scorer.

## 3. Architecture details

### Popularity and n-gram transition

Popularity is smoothed/normalized for use as a prior, rather than represented as a calibrated probability. Bigram transitions estimate `P(next_item | last_item)` and trigram transitions estimate `P(next_item | last_two_items)` from chronologically ordered positive events. At inference, the service interpolates available history transitions with the general prior. The transition model is tenant-specific and has no cross-tenant behavioral fallback.

### Content retrieval

Metadata text joins title, author names, subjects, language and description. Word unigrams/bigrams/trigrams capture phrases; character n-grams capture morphology and script/transliteration fragments. TF-IDF rows have a fixed work-ID mapping. Optional SVD compresses text vectors into features for the two-tower architecture. Catalog refresh must preserve item-ID alignment and regenerate vectors for new works.

The sklearn/SciPy training code is CPU-only. Installing CUDA or reserving a GPU does not accelerate these operations. Replacing them with cuML or PyTorch sparse kernels is a separate implementation requiring parity, memory and quality tests.

### BPR matrix factorization

For positive user-item pairs and sampled negative items:

\[
\mathcal{L}_{BPR}=-\log\sigma(s(u,i^+)-s(u,i^-))+\lambda\lVert\Theta\rVert^2.
\]

The model learns latent user/item vectors and biases. Pseudonymized user and work IDs map to dense index dictionaries included with the artifact. The serving code uses the custom PyTorch model and does not call HF or training-framework APIs.

### Bernoulli Restricted Boltzmann Machine (RBM)

The first RBM version is a Bernoulli-Bernoulli RBM for implicit feedback, not the older five-way rating-category RBM. Its visible layer has one unit per tenant-local work; each reader is a sparse binary vector of distinct positive interactions from that reader's training-time history. Saves, clicks, reading starts/completions, useful-recommendation feedback and ratings at least 3/5 may make a visible unit active. Negative recommendation feedback and low ratings are not treated as positive RBM units; they remain ranking/exclusion signals elsewhere in the stack.

Its energy is:

\[
E(v,h)=-v^\top Wh-b^\top v-c^\top h
\]

and its conditional probabilities are:

\[
p(h_j=1\mid v)=\sigma(c_j+\sum_i v_iW_{ij}),\qquad
p(v_i=1\mid h)=\sigma(b_i+\sum_j W_{ij}h_j).
\]

Training uses stochastic CD-k (default CD-1), AdamW, gradient clipping, and chronological per-user train/validation/test separation. The notebook chooses the checkpoint with best validation NDCG@10; the separate `ml/scripts/train_rbm.py` CLI does the same for one immutable schema-v3 tenant export. The output stores the zero-based item vocabulary, hidden/visible dimensions, tenant pseudonym, dataset version, test metrics and checksums. Synthetic-interaction artifacts are marked and rejected by production serving.

At inference, the recent positive item history is converted to a binary visible vector; the service computes hidden probabilities and the reconstructed visible probabilities. Candidate probabilities are normalized only across RBM-known candidates and contribute up to 12% of the Tier-1 hybrid score when the history contains at least two known works. Books outside the RBM training vocabulary retain their existing metadata score rather than being punished for being new. The RBM is user-history-conditioned and does not require the request user's training-time numeric index, so it can score a returning/new user if enough current history is available.

This model is complementary to BPR and sequence Transformers: it learns non-sequential co-consumption co-occurrence, while BPR learns personalized pairwise preference and recent-q/Transformers learn order. It is not a universal replacement. The dense visible representation costs O(batch × items) memory and the parameter matrix costs O(items × hidden_units); Colab's first version caps the active item vocabulary at 5,000. Do not remove that cap or scale this vanilla RBM to millions of works without profiling and designing a sampled/partitioned alternative.

Run the standalone experiment with:

```bash
python ml/scripts/train_rbm.py --export ml/notebooks/datasets/<tenant-pseudonym>/latest \
  --output models/experiments/rbm/<tenant-pseudonym>/<release-id> \
  --hidden-units 128 --cd-steps 1 --epochs 12 --max-items 5000
```

The RBM-only CLI output is an experiment artifact. It must be merged into the complete Colab model release (which also supplies `item_ids.json`, `item_embeddings.npy`, popularity and full release checksums) before deployment.

### Two-tower retrieval

A user tower encodes pooled historical item features; an item tower encodes metadata-derived feature vectors. It learns normalized vectors with a dot-product/contrastive objective. Item-tower output is precomputed offline, so online scoring only builds the user vector and scores a shortlist. ANN indexing is a future scale optimization; current artifact code includes item vectors and custom tensor scoring.

### Tier-1 MLP ranker

The MLP scores a candidate from normalized popularity, subject/author affinity, language support and compact metadata features. Its scaler parameters are fitted from training-only data and exported; inference applies the same scaler. It is a lightweight ranking score, not a calibrated click probability.

### Recent-q attention

The model embeds the last `q` distinct/recent interacted work IDs, adds positional information, runs a small Transformer encoder and learns query pooling over the sequence. It predicts the next work by multiclass cross-entropy. `q` is configurable (default 20 in the Colab notebook). The model supports string pseudonyms through a release-local `item_to_idx` mapping, masks padding, and uses only events preceding the target. A cold-start reader uses explicit preferences/content/popularity.

### Byte-/word-level Transformers

Both architectures use a compact causal Transformer with learned token and positional embeddings, pre-norm blocks, fused `scaled_dot_product_attention`, GELU feed-forward layers and a next-item classification head over the model's item vocabulary. Byte mode maps UTF-8 bytes; word mode uses a Unicode-aware word/punctuation tokenizer. Each notebook training call is allocated a 20-minute optimizer-compute budget (excluding validation, testing and checkpoint I/O). The Colab notebook requires an active CUDA runtime for these two timed training runs unless the user explicitly disables them for a CPU smoke test.

The checkpoints, tokenizer vocabulary, item IDs and architecture config are exported. `ml/pustakosh_ml/serve.py` implements matching model classes and direct PyTorch state-dict inference. It does not import Hugging Face, scikit-learn, or the training notebook.

## 4. Training and data contract

One export equals one tenant. Dataset IDs are `tenant_<HMAC>`, `user_<HMAC>` and `work_<HMAC>`. Each model run is bound to `tenant_pseudonym` in its manifest. Book metadata enters export only when the selected tenant has a source record for that work with `training_allowed=true`; the source’s `training_use` attestation and normalized row flag must both be true. Existing source records default to false after migration. Review text remains a separate local-only training input controlled by `review_training`; it is not automatically mixed into catalog exports. The model service rejects release/tenant mismatches. The API returns only original candidate IDs in the same request; if the internal scorer returns an item outside the bounded candidate set, the response is rejected.

Split policy is user-grouped chronological train/validation/test. No event after a target timestamp may enter that target's sequence or feature calculation. The final test set must be kept separate from validation/tuning. The notebook reports EDA, event/language distributions, frequency tails, training losses, Hit@K, Recall@K/NDCG@K where candidate evaluation is applicable, test metrics, and inference smoke tests. Sparse or low-volume data should disable complex models rather than create artificial confidence.

## 5. Personalization and feedback loop

Long-lived explicit preferences (favorite/avoided subjects, author and language selections, reading goals) live in `ReaderProfile` in PostgreSQL. Aggregated behavioral features live in `UserFeatureSnapshot` and are cached under a centralized tenant-namespaced Redis key. Recent event rows, ratings and explicit recommendation feedback are deduplicated in feature and export calculations.

The backend writes a tenant/user/request/work impression for every returned candidate. The frontend prompts for at most one impressed item per recommendation response; it asks more frequently for the first five explicit feedback responses, then reduces prompt frequency as signal counts grow both for that reader and across the tenant. Feedback is accepted only against a matching impression from the previous 30 days, preventing forged or stale request IDs. Feedback stores `+1/-1`, an optional reason, recommendation request ID, user, work and tenant in `RecommendationFeedback`; the API mirrors a lightweight Activity event for UI history but feature/export code excludes the mirror to prevent double-counting. Feedback is optional; no interaction should be fabricated when the user dismisses a prompt.

The proposed 30-day model iteration is a policy, not an automatic training trigger: after a sufficient amount of consented feedback exists, export a new immutable tenant dataset, compare against the previous model using the same temporal test protocol, run a staged/canary release, then promote only if quality and serving metrics improve. A fixed 30-day wait alone is not evidence of substantial data. No automatic scheduled retraining or A/B rollout is currently implemented.

## 6. Cold-start behavior

- **New reader:** collect explicit onboarding interests; use supported-language/subject content matching and tenant popularity. As events accumulate, Redis/DB feature snapshots and recent-q models become useful.
- **New item:** use metadata and optional item encoder to place it in item space; before an embedding refresh, include it by metadata/author/subject rules and freshness prior.
- **New tenant:** begin with no tenant behavioral model. Use that tenant's explicit profile/catalog metadata and non-personalized baseline; do not borrow another tenant's popularity, feedback or embeddings. A shared cross-tenant base model is not enabled in the current implementation because the data-export and model binding rules are tenant-only.
- **Model cold start:** the API catches a missing/slow/invalid internal inference response and returns Tier-1/cold-start recommendations.

## 7. Evaluation and release gates

Track at minimum:

- Hit@K, Recall@K, NDCG@K on a fixed temporal holdout and candidate set.
- Catalog coverage, long-tail exposure, diversity, novelty and repeat/exclusion violations.
- Results by language, tenant activity volume, new/returning users, new/old items.
- p50/p95/p99 retrieval/ranking/total latency, queue time, model load time and cold-start duration.
- GPU utilization, memory peak, CPU threads, artifact size, model cache eviction and timeout/error rates.
- Feedback helpfulness/complaint rate and changes over time; online A/B evidence before broad rollout.

Training loss alone is not a promotion criterion. Model registry/checksums/tenant ownership are enforced by `scripts/promote_tenant_model_release.py`. Preserve immutable previous releases for rollback.

## 8. Known scale boundaries

The current implementation is a first model stack, not a measured million-item production recommender. It caps candidate pools and vocabulary/item sizes for Colab free-tier memory, uses a bounded tenant model cache, and has no FAISS/ScaNN/Milvus ANN index, nightly per-user recommendation materialization, streaming Kafka/Flink feature processor, online LinUCB/Thompson update service, or multi-node DDP/FSDP. Those are follow-up scale steps justified by measured bottlenecks, not features to claim as already deployed.

## Interaction event stream and pgvector retrieval storage (implementation update)

Migrations `0018_user_book_interactions` and `0019_pgvector_embeddings` add an append-only `user_book_interactions` event table and a `user_book_state` current-state projection. Both are tenant/user/work foreign-key scoped. The batch write API is `POST /api/v1/feedback/events`; identity comes from the authenticated session, not the submitted JSON. Requests are capped at 100 events and 4 KB payload per event. Optional idempotency keys are unique per tenant/user. Collection membership mutations remain on the collections API; those endpoints also emit `collection_add`/`collection_remove` events so the event stream is not allowed to mutate a second source of truth.

Stateful event types update `user_book_state` transactionally. The event stream is the behavioral audit/training source; the state projection is the UI read model. `GET /api/v1/catalog/works/{work_id}/state` returns the signed-in reader's own state. Recommendation feedback events must reference a matching, tenant/user/work-bound impression no older than 30 days. Do not use client-provided user or tenant IDs.

PostgreSQL is the primary production database and pgvector is the selected vector extension. Migration `0019` creates `book_embeddings` with one row per tenant/work/model and a variable-dimension `vector` value, plus HNSW cosine expression indexes for 384- and 768-dimensional vectors (`m=16`, `ef_construction=64`). It also creates a GIN-backed PostgreSQL `tsvector` index for lexical retrieval. SQLite remains a local/test fallback and does not provide HNSW. A new model dimension needs a matching dimension-specific HNSW index and recall/latency benchmark before use.

Build metadata embeddings from a tenant-scoped catalog CSV with `scripts/build_metadata_embeddings.py`, then load numeric tenant-local work IDs with:

```bash
python scripts/load_pgvector_embeddings.py \\
  --release-dir models/tenants/TENANT/releases/RELEASE \\
  --tenant-id 17 --model-id multilingual-e5-small-v1 --dry-run
# Remove --dry-run after checking tenant IDs, model dimension, and manifest.
```

The loader checks finite values, duplicate IDs, dimensions, normalization, and tenant ownership before upserting. It does not ingest user vectors or full book text. The GIN lexical path is enabled by migration 0019 on PostgreSQL; the existing SQLite development path retains substring matching. The HNSW storage/index and lexical retrieval are implemented, but the online query-embedding gateway and end-to-end BM25+dense RRF search route are not yet wired into the public search endpoint. Until that is completed, do not describe the current endpoint as dense hybrid search. `ts_rank_cd` is PostgreSQL full-text ranking, not mathematically identical to Okapi BM25.


## Catalog query retrieval contract

`GET /api/v1/catalog/search` accepts `mode=exact|lexical|semantic|hybrid`. Exact mode checks title/ISBN; lexical mode uses PostgreSQL `websearch_to_tsquery` + GIN `ts_rank_cd` (SQLite uses a portable substring fallback); semantic mode requires PostgreSQL/pgvector and the private model gateway; hybrid mode fuses lexical and semantic candidate ranks using reciprocal-rank fusion (RRF, k=60). Language and subject filters are applied within both candidate retrieval paths, and all candidate queries are tenant-scoped.

The private embedding gateway must implement `POST /internal/v1/embed-query` with `X-Pustakosh-Internal` authentication. Request: `{\"text\": string, \"model_id\": string}`. Response: `{\"model_id\": string, \"dimension\": 384|768, \"embedding\": number[]}`. The model ID and dimension must match `QUERY_EMBEDDING_MODEL_ID` and `QUERY_EMBEDDING_DIMENSION`; vectors are checked for finite values and normalized before querying. The gateway receives only the search query and model identifier, not tenant or reader identifiers. A missing or incompatible gateway returns HTTP 503 for semantic/hybrid search rather than silently degrading to lexical search. `lexical` remains available independently.

The vector table stores model-versioned work embeddings. The query encoder and document encoder must share a compatible embedding space; matching dimensionality alone is insufficient. Deploy the same model release for both sides and validate retrieval quality (Recall@K, nDCG@K, MRR) before enabling hybrid as the default in production.
