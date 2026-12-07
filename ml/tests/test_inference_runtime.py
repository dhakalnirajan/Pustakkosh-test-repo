import json
import hashlib
from pathlib import Path

import numpy as np
import torch

from pustakosh_ml import serve


def test_custom_runtime_loads_tenant_bound_models_and_scores(monkeypatch, tmp_path):
    tenant = "tenant_" + "a" * 24
    user = "user_" + "b" * 24
    item_a = "work_" + "c" * 24
    item_b = "work_" + "d" * 24
    release = tmp_path / "tenants" / tenant / "releases" / "current"
    release.mkdir(parents=True)
    ids = [item_a, item_b]
    (release / "item_ids.json").write_text(json.dumps(ids))
    np.save(release / "item_embeddings.npy", np.eye(2, dtype=np.float32))
    (release / "popularity.json").write_text(json.dumps({item_a: 3, item_b: 1}))
    (release / "ngram_transitions.json").write_text(json.dumps({item_a: {item_b: 0.8}}))
    (release / "trigram_transitions.json").write_text("{}")
    (release / "item_metadata.json").write_text(json.dumps({
        item_a: {"title": "History of Nepal", "authors": "A Author", "subjects": ["history"], "text": "history nepal"},
        item_b: {"title": "Science and Space", "authors": "B Author", "subjects": ["science"], "text": "science space"},
    }))

    bpr = serve.BPRMF(1, 2, 8)
    torch.save({"state_dict": bpr.state_dict(), "config": {"n_users": 1, "n_items": 2, "dim": 8},
                "user_to_idx": {user: 1}, "item_to_idx": {item_a: 1, item_b: 2}}, release / "bpr_mf.pt")
    recent = serve.RecentQAttention(2, dim=16, heads=4, layers=1, q=5)
    torch.save({"state_dict": recent.state_dict(), "config": {"n_items": 2, "dim": 16, "heads": 4, "layers": 1, "q": 5},
                "item_to_idx": {item_a: 1, item_b: 2}}, release / "recent_q_attention.pt")

    vocab = {"<pad>": 0, "<unk>": 1, "<sep>": 2, "history": 3, "nepal": 4, "science": 5, "space": 6}
    transformer = serve.HistoryTransformer(len(vocab), 2, dim=16, heads=4, layers=1, max_len=12)
    torch.save({"state_dict": transformer.state_dict(), "config": {"vocab_size": len(vocab), "n_items": 2,
                "dim": 16, "heads": 4, "layers": 1, "max_len": 12},
                "item_to_idx": {item_a: 1, item_b: 2}}, release / "word_history_transformer.pt")
    (release / "word_tokenizer.json").write_text(json.dumps({"level": "word", "stoi": vocab}))
    files = []
    for artifact in sorted(release.iterdir()):
        if artifact.is_file():
            files.append({"path": artifact.name, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
    (release / "manifest.json").write_text(json.dumps({"tenant_pseudonym": tenant, "release_id": "test-release", "files": files}))

    monkeypatch.setattr(serve, "MODEL_ROOT", tmp_path)
    runtime = serve.TenantRuntime(tenant)
    assert runtime.loaded and runtime.model_version == "test-release"
    assert runtime.bpr is not None and runtime.recent_q is not None
    assert "word" in runtime.history_models and runtime.history_max_len["word"] == 12
    payload = serve.RecommendRequest(
        tenant_id=tenant, user_id=user, request_id="req-test-123",
        request_context={"catalog_scope": "tenant"},
        features={"recent_work_ids": [item_a, item_b], "subject_scores": {"science": 1.0}},
        preferences={"favorite_subjects": ["science"]},
        candidates=[serve.Candidate(work_id=item_a, title="History of Nepal", subjects=["history"]),
                    serve.Candidate(work_id=item_b, title="Science and Space", subjects=["science"])],
        limit=2,
    )
    result = runtime.score(payload)
    assert len(result["items"]) == 2
    assert result["model_version"] == "test-release"
    # A different tenant cannot load this tenant's release.
    other = serve.TenantRuntime("tenant_" + "f" * 24)
    assert other.model_dir is None
