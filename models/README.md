# Model artifact registry

Model weights, embeddings, tokenizers and dataset exports are not committed to Git. Colab creates an immutable release with a SHA-256 `manifest.json`. Promote a release only after reviewing test metrics and verifying its checksums:

```bash
python scripts/promote_tenant_model_release.py \
  --release-dir /path/to/Pustakosh_Training_Release/models/releases/<release-id> \
  --tenant-pseudonym tenant_<24-hex-hmac> \
  --model-root models
```

The runtime layout is tenant-isolated:

```text
models/
  tenants/<tenant-pseudonym>/
    releases/<release-id>/
      manifest.json
      item_ids.json
      item_embeddings.npy
      two_tower_item_embeddings.npy
      popularity.json
      ngram_transitions.json
      trigram_transitions.json
      tier1_ranker.pt
      rbm.pt
      recent_q_attention.pt
      byte_history_transformer.pt
      word_history_transformer.pt
      *_tokenizer.json
    current -> releases/<release-id>
```

The inference process loads a release only if `manifest.tenant_pseudonym` matches the HMAC tenant ID in the internal request envelope. A tenant with no trained release receives the metadata/profile cold-start fallback; another tenant's trained popularity, user-item mappings, or feedback is never reused. The service keeps a bounded LRU cache of tenant models to control GPU memory.

Keep the previous immutable release for rollback. Do not overwrite an existing release. The HMAC key is a secret held by the API/export process and is never stored with model files or in Git.

## Restricted Boltzmann Machine

The Colab training notebooks train a Bernoulli visible/hidden RBM using CD-k over distinct positive reader histories. `ml/scripts/train_rbm.py` can also train an isolated RBM experiment from one checksummed schema-v3 tenant export. Its `rbm_training_manifest.json` records tenant binding, data version, test metrics and artifact hashes. The serving runtime loads `rbm.pt` only from a complete tenant-bound release and verifies it through the top-level release `manifest.json`. Do not copy an RBM-only experiment directory directly into the tenant serving path.
