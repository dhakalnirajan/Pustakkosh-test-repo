"""Train a tenant-scoped Bernoulli RBM from one versioned dataset export."""
from __future__ import annotations
import argparse, hashlib, json, math, random, re, sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pustakosh_ml.models.rbm import BernoulliRBM, SparseUserHistoryDataset

PSEUDO = re.compile(r"^(tenant|user|work)_[0-9a-f]{24}$")
POSITIVE = {"view", "click", "save", "start_reading", "finish_reading", "rate", "recommendation_useful"}

def ranking_metrics(target: int, ranked: list[int], k: int = 10):
    top = ranked[:k]
    if target not in top: return 0.0, 0.0
    rank = top.index(target)
    return 1.0, 1.0 / math.log2(rank + 2)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--export", required=True, help="One immutable tenant export directory from export_training_data.py")
    p.add_argument("--output", default="models/rbm", help="Output directory; use a tenant-specific release path")
    p.add_argument("--hidden-units", type=int, default=128)
    p.add_argument("--epochs", type=int, default=12)
    p.add_argument("--cd-steps", type=int, default=1)
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--learning-rate", type=float, default=0.001)
    p.add_argument("--max-items", type=int, default=5000)
    p.add_argument("--min-user-items", type=int, default=3)
    p.add_argument("--seed", type=int, default=20261205)
    a = p.parse_args()
    export = Path(a.export).resolve(); manifest_path = export / "manifest.json"
    if not manifest_path.is_file(): raise SystemExit("Refusing training: export manifest.json is missing")
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("schema_version") != 3 or manifest.get("metadata_training_authorized") is not True:
        raise SystemExit("Refusing training: dataset schema/metadata training authorization is not valid")
    if manifest.get("synthetic_interactions"):
        print("WARNING: synthetic interactions detected; this release is for development only")
    catalog_path, event_path = export / "catalog.csv", export / "interactions.csv"
    def file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    for path, key in ((catalog_path, "catalog_sha256"), (event_path, "interactions_sha256")):
        expected = manifest.get(key)
        if expected and file_sha256(path) != expected:
            raise SystemExit(f"Checksum mismatch: {path.name}")
    events = pd.read_csv(event_path, dtype=str).fillna("")
    required = {"tenant_id", "user_id", "work_id", "event_type", "timestamp"}
    if not required.issubset(events): raise SystemExit(f"Interactions missing columns: {sorted(required-set(events))}")
    for col, prefix in (("tenant_id", "tenant_"), ("user_id", "user_"), ("work_id", "work_")):
        if len(events) and not events[col].map(lambda x: bool(PSEUDO.fullmatch(x)) and x.startswith(prefix)).all():
            raise SystemExit(f"{col} is not HMAC-pseudonymized")
    tenants = set(events.tenant_id.unique())
    if len(tenants) != 1 or next(iter(tenants)) != manifest.get("tenant_pseudonym"):
        raise SystemExit("Export must contain exactly the manifest tenant pseudonym")
    events["timestamp"] = pd.to_datetime(events.timestamp, utc=True, errors="coerce")
    events = events.dropna(subset=["timestamp"])
    events = events[events.event_type.isin(POSITIVE)].copy()
    if "rating_value" in events:
        ratings = pd.to_numeric(events.rating_value, errors="coerce")
        events = events[(events.event_type != "rate") | (ratings >= 3)]
    events = events.sort_values(["user_id", "timestamp", "work_id"], kind="mergesort")
    popular_items = events.work_id.value_counts().head(a.max_items).index.astype(str).tolist()
    item_to_idx = {work_id: i for i, work_id in enumerate(popular_items)}
    events = events[events.work_id.isin(item_to_idx)].copy()
    train_histories, validation_examples, test_examples = [], [], []
    for user_id, group in events.groupby("user_id", sort=False):
        unique_rows = group.drop_duplicates("work_id", keep="last")
        ids = unique_rows.work_id.astype(str).tolist()
        if len(ids) < max(a.min_user_items, 3): continue
        # Last two distinct items are reserved: second-last validation, final test.
        train_ids = ids[:-2]
        if len(set(train_ids)) >= 2:
            train_histories.append([item_to_idx[x] for x in train_ids])
        if train_ids:
            validation_examples.append((user_id, [item_to_idx[x] for x in train_ids], item_to_idx[ids[-2]]))
            test_history = train_ids + [ids[-2]]
            test_examples.append((user_id, [item_to_idx[x] for x in test_history], item_to_idx[ids[-1]]))
    if len(train_histories) < 4 or len(item_to_idx) < 4:
        raise SystemExit("Insufficient eligible user histories/items for RBM; need >=4 users and >=4 distinct works")

    random.seed(a.seed); np.random.seed(a.seed); torch.manual_seed(a.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if device.type == "cuda":
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        torch.set_float32_matmul_precision("high")
    dataset = SparseUserHistoryDataset(train_histories, len(item_to_idx))
    loader = DataLoader(dataset, batch_size=a.batch_size, shuffle=True, num_workers=0,
                        pin_memory=device.type == "cuda", drop_last=False)
    model = BernoulliRBM(len(item_to_idx), a.hidden_units).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=a.learning_rate, weight_decay=1e-5)
    history = []; best_validation = -1.0; best_state = None

    def evaluate(examples):
        hits, ndcgs, n = 0.0, 0.0, 0
        model.eval()
        with torch.inference_mode():
            for _uid, hist, target in examples:
                scores = model.score_history(hist, device=device).detach().cpu().numpy()
                if hist: scores[np.asarray(sorted(set(hist)), dtype=np.int64)] = -1e9
                top = np.argsort(-scores)[:min(10, len(scores))].tolist()
                h, nd = ranking_metrics(target, top); hits += h; ndcgs += nd; n += 1
        return {"n": n, "hit@10": hits/max(1,n), "ndcg@10": ndcgs/max(1,n)}

    for epoch in range(a.epochs):
        model.train(); total = 0.0; count = 0
        for visible in loader:
            visible = visible.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            loss, _ = model.contrastive_divergence(visible, k=a.cd_steps)
            loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step(); total += float(loss.detach().cpu()); count += 1
        val = evaluate(validation_examples)
        row = {"epoch": epoch+1, "cd_loss": total/max(1,count), "validation": val}
        history.append(row); print(row)
        if val["ndcg@10"] > best_validation:
            best_validation = val["ndcg@10"]
            best_state = {k: v.detach().cpu().clone() for k,v in model.state_dict().items()}
    if best_state is not None: model.load_state_dict(best_state)
    test_metrics = evaluate(test_examples)
    out = Path(a.output).resolve(); out.mkdir(parents=True, exist_ok=True)
    payload = {"state_dict": {k:v.detach().cpu() for k,v in model.state_dict().items()},
               "config": {"n_items":len(item_to_idx), "n_hidden":a.hidden_units, "cd_steps":a.cd_steps,
                          "visible_units":"bernoulli-implicit-positive-interactions", "objective":"contrastive-divergence-CD-k"},
               "item_to_idx":item_to_idx, "item_ids":popular_items,
               "tenant_pseudonym":manifest["tenant_pseudonym"], "dataset_version":manifest.get("version"),
               "synthetic_interactions":bool(manifest.get("synthetic_interactions",False))}
    torch.save(payload, out/"rbm.pt")
    metrics = {"model":"Bernoulli RBM", "validation_best_ndcg@10":best_validation,
               "test":test_metrics,"training_users":len(dataset),"items":len(item_to_idx),
               "device":str(device),"training_history":history}
    (out/"rbm_metrics.json").write_text(json.dumps(metrics,indent=2))
    rbm_manifest = {
        "model_family": "bernoulli-rbm-cd-k", "tenant_pseudonym": manifest["tenant_pseudonym"],
        "dataset_version": manifest.get("version"), "synthetic_interactions": bool(manifest.get("synthetic_interactions", False)),
        "created_at_utc": datetime.now(timezone.utc).isoformat(), "config": payload["config"],
        "validation": {"best_ndcg@10": best_validation}, "test": test_metrics,
        "files": [{"path": "rbm.pt", "sha256": file_sha256(out/"rbm.pt"), "size_bytes": (out/"rbm.pt").stat().st_size},
                  {"path": "rbm_metrics.json", "sha256": file_sha256(out/"rbm_metrics.json"), "size_bytes": (out/"rbm_metrics.json").stat().st_size}],
        "serving_note": "RBM-only experiment artifact; merge into a complete Pustakosh model release before serving."
    }
    (out/"rbm_training_manifest.json").write_text(json.dumps(rbm_manifest,indent=2))
    print(json.dumps(metrics,indent=2))

if __name__ == "__main__": main()
