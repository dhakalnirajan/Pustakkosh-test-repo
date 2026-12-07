import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader

from pustakosh_ml.models.rbm import BernoulliRBM, SparseUserHistoryDataset
from pustakosh_ml import serve


def test_rbm_cd_training_and_history_scores_are_finite():
    histories = [[0, 1, 2], [0, 1, 3], [1, 2, 4], [0, 2, 4]]
    dataset = SparseUserHistoryDataset(histories, n_items=5)
    loader = DataLoader(dataset, batch_size=2, shuffle=False)
    model = BernoulliRBM(n_items=5, n_hidden=8)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-2)
    losses = []
    for _ in range(3):
        for visible in loader:
            optimizer.zero_grad(set_to_none=True)
            loss, reconstruction = model.contrastive_divergence(visible, k=1)
            assert reconstruction.shape == visible.shape
            assert torch.isfinite(loss)
            loss.backward(); optimizer.step(); losses.append(float(loss.detach()))
    scores = model.score_history([0, 1], [2, 3, 4])
    assert scores.shape == (3,)
    assert torch.isfinite(scores).all()
    assert torch.all((scores >= 0) & (scores <= 1))


def test_tenant_runtime_loads_and_uses_rbm(monkeypatch, tmp_path):
    tenant = "tenant_" + "a" * 24
    user = "user_" + "b" * 24
    item_a, item_b, item_c = ("work_" + x * 24 for x in ("c", "d", "e"))
    release = tmp_path / "tenants" / tenant / "releases" / "current"
    release.mkdir(parents=True)
    (release / "item_ids.json").write_text(json.dumps([item_a, item_b, item_c]))
    np.save(release / "item_embeddings.npy", np.eye(3, dtype=np.float32))
    (release / "popularity.json").write_text(json.dumps({item_a: 2, item_b: 1, item_c: 4}))
    (release / "ngram_transitions.json").write_text("{}")
    (release / "trigram_transitions.json").write_text("{}")
    (release / "item_metadata.json").write_text(json.dumps({
        item_a: {"title": "A", "authors": "Author A", "subjects": ["history"]},
        item_b: {"title": "B", "authors": "Author B", "subjects": ["history"]},
        item_c: {"title": "C", "authors": "Author C", "subjects": ["science"]},
    }))
    model = BernoulliRBM(3, 8)
    torch.save({"state_dict": model.state_dict(),
                "config": {"n_items": 3, "n_hidden": 8},
                "item_to_idx": {item_a: 0, item_b: 1, item_c: 2},
                "tenant_pseudonym": tenant, "synthetic_interactions": False}, release / "rbm.pt")
    files = []
    for artifact in sorted(release.iterdir()):
        if artifact.is_file():
            files.append({"path": artifact.name, "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest()})
    (release / "manifest.json").write_text(json.dumps({
        "tenant_pseudonym": tenant, "release_id": "rbm-test", "synthetic_interactions": False, "files": files
    }))
    monkeypatch.setattr(serve, "MODEL_ROOT", tmp_path)
    runtime = serve.TenantRuntime(tenant)
    assert runtime.rbm is not None
    assert runtime.rbm_item_to_idx[item_b] == 1
    request = serve.RecommendRequest(
        tenant_id=tenant, user_id=user, request_id="rbm-request-123",
        request_context={"catalog_scope": "tenant"},
        features={"recent_work_ids": [item_a, item_b]},
        candidates=[
            serve.Candidate(work_id=item_a, title="A", subjects=["history"]),
            serve.Candidate(work_id=item_b, title="B", subjects=["history"]),
            serve.Candidate(work_id=item_c, title="C", subjects=["science"]),
        ], limit=3,
    )
    response = runtime.score(request)
    assert "bernoulli-rbm-cd" in response["model_components"]
    assert len(response["items"]) == 3
    other_runtime = serve.TenantRuntime("tenant_" + "f" * 24)
    assert other_runtime.rbm is None


def test_rbm_train_script_temporal_export_smoke(tmp_path):
    """CLI can create a portable RBM artifact from a schema-v3 pseudonymous export."""
    import subprocess, sys
    export = tmp_path / "export"; export.mkdir()
    tenant = "tenant_" + "a" * 24
    users = ["user_" + f"{i:024x}" for i in range(5)]
    works = ["work_" + f"{i:024x}" for i in range(8)]
    rows = []
    for u, user in enumerate(users):
        for j, work in enumerate(works[:6]):
            rows.append({"tenant_id": tenant, "user_id": user, "work_id": work,
                         "event_type": "save", "timestamp": f"2026-01-{j+1:02d}T00:00:00Z", "rating_value": ""})
    interactions = pd.DataFrame(rows)
    interactions.to_csv(export / "interactions.csv", index=False)
    pd.DataFrame([{"tenant_id": tenant, "work_id": work, "title": f"Book {i}"} for i, work in enumerate(works)]).to_csv(export / "catalog.csv", index=False)
    def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {"schema_version": 3, "metadata_training_authorized": True,
                "tenant_pseudonym": tenant, "version": "test-v1", "synthetic_interactions": False,
                "catalog_sha256": sha(export/"catalog.csv"), "interactions_sha256": sha(export/"interactions.csv")}
    (export / "manifest.json").write_text(json.dumps(manifest))
    output = tmp_path / "rbm-output"
    script = Path(__file__).resolve().parents[1] / "scripts" / "train_rbm.py"
    result = subprocess.run([sys.executable, str(script), "--export", str(export), "--output", str(output),
                             "--hidden-units", "8", "--epochs", "2", "--batch-size", "2", "--max-items", "8"],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout
    saved = torch.load(output / "rbm.pt", map_location="cpu", weights_only=True)
    assert saved["config"]["n_items"] >= 4
    assert saved["tenant_pseudonym"] == tenant
    assert (output / "rbm_metrics.json").is_file()
