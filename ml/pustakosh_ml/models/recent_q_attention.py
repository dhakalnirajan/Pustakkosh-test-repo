"""Recent-q sequence recommender. IDs may be HMAC pseudonyms; no integer IDs are assumed."""
from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path

import pandas as pd
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader


class RecentQDataset(Dataset):
    """Build user-grouped temporal examples; optionally encode item IDs with item_to_idx."""
    def __init__(self, frame: pd.DataFrame, q: int = 20, validation: bool = False,
                 split: str | None = None, item_to_idx: dict[str, int] | None = None):
        if q < 1:
            raise ValueError("q must be positive")
        if not {"user_id", "work_id", "timestamp"}.issubset(frame.columns):
            raise ValueError("Interactions require user_id, work_id, timestamp")
        self.samples: list[tuple[list[int], int]] = []
        if split is None:
            split = "validation" if validation else "train"
        keys = ["tenant_id", "user_id"] if "tenant_id" in frame.columns else ["user_id"]
        ordered = frame.copy()
        ordered["timestamp"] = pd.to_datetime(ordered.timestamp, utc=True, errors="coerce")
        ordered = ordered.dropna(subset=["timestamp"]).sort_values(keys + ["timestamp", "work_id"], kind="mergesort")
        for _, group in ordered.groupby(keys, sort=False, dropna=False):
            raw_ids = group.work_id.astype(str).tolist()
            n = len(raw_ids)
            if n < 3:
                continue
            train_end = max(2, int(math.floor(n * 0.70)))
            valid_end = max(train_end + 1, int(math.floor(n * 0.85)))
            valid_end = min(valid_end, n)
            if split == "train":
                positions = range(1, min(train_end, n))
            elif split == "validation":
                positions = range(train_end, min(valid_end, n))
                if not positions:
                    positions = [n - 1]
            elif split == "test":
                positions = range(valid_end, n)
            else:
                raise ValueError("split must be train, validation, or test")
            for position in positions:
                history_ids = raw_ids[max(0, position - q):position]
                target_id = raw_ids[position]
                if item_to_idx is not None:
                    history = [item_to_idx[x] for x in history_ids if x in item_to_idx]
                    target = item_to_idx.get(target_id)
                    if target is None:
                        continue
                    self.samples.append((history, target))
                else:
                    # Preserve the original scalar type for utility/tests; model training supplies a map.
                    history = [int(x) if x.isdigit() else x for x in history_ids]
                    target = int(target_id) if target_id.isdigit() else target_id
                    self.samples.append((history, target))

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        return self.samples[index]


def collate(batch, q: int = 20):
    x = torch.zeros(len(batch), q, dtype=torch.long)
    y = torch.tensor([b[1] for b in batch], dtype=torch.long)
    for i, (sequence, _) in enumerate(batch):
        values = sequence[-q:]
        if values:
            x[i, -len(values):] = torch.as_tensor(values, dtype=torch.long)
    return x, y


class RecentQAttention(nn.Module):
    def __init__(self, n_items: int, dim: int = 128, heads: int = 4, layers: int = 2, q: int = 20):
        super().__init__()
        if dim % heads:
            raise ValueError("dim must be divisible by heads")
        self.q = q
        self.item = nn.Embedding(n_items + 1, dim, padding_idx=0)
        self.pos = nn.Embedding(q, dim)
        enc = nn.TransformerEncoderLayer(dim, heads, 4 * dim, batch_first=True,
                                         norm_first=True, activation="gelu")
        self.encoder = nn.TransformerEncoder(enc, layers)
        self.query = nn.Parameter(torch.randn(1, 1, dim) * 0.02)
        self.attn = nn.MultiheadAttention(dim, heads, batch_first=True)
        self.norm = nn.LayerNorm(dim)
        self.out = nn.Linear(dim, n_items + 1)

    def forward(self, x):
        x = x[:, -self.q:]
        if x.shape[1] == 0:
            raise ValueError("At least one sequence position is required")
        mask = x.eq(0)
        # MultiheadAttention is undefined for a row whose every key is masked.
        # Expose the final zero/pad position for that empty-history row only.
        all_pad = mask.all(dim=1)
        if all_pad.any():
            mask = mask.clone()
            mask[all_pad, -1] = False
        p = torch.arange(x.size(1), device=x.device).unsqueeze(0)
        h = self.encoder(self.item(x) + self.pos(p), src_key_padding_mask=mask)
        qv = self.query.expand(x.size(0), -1, -1)
        z, _ = self.attn(qv, h, h, key_padding_mask=mask, need_weights=False)
        logits = self.out(self.norm(z[:, 0]))
        logits[:, 0] = torch.finfo(logits.dtype).min
        return logits


def _metrics(model, loader, device, k: int):
    if loader is None:
        return {f"hit@{k}": None, f"ndcg@{k}": None, "examples": 0}
    model.eval(); hits = 0; ndcg = 0.0; n = 0
    with torch.inference_mode():
        for x, y in loader:
            logits = model(x.to(device))
            top = logits.topk(min(k, logits.shape[-1] - 1), dim=1).indices.cpu()
            for row, target in zip(top, y):
                match = (row == target).nonzero(as_tuple=False)
                if len(match):
                    hits += 1
                    ndcg += 1.0 / math.log2(int(match[0].item()) + 2)
                n += 1
    return {f"hit@{k}": hits / max(1, n), f"ndcg@{k}": ndcg / max(1, n), "examples": n}


def train(args):
    random.seed(args.seed); torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    frame = pd.read_csv(args.input, dtype={"tenant_id": "string", "user_id": "string", "work_id": "string"})
    if "tenant_id" in frame and frame.tenant_id.nunique(dropna=True) > 1:
        raise ValueError("Train one tenant-pseudonymized export at a time")
    if "event_type" in frame:
        frame = frame[~frame.event_type.astype(str).isin({"dismiss", "recommendation_not_useful"})].copy()
        if "rating_value" in frame:
            rating = pd.to_numeric(frame.rating_value, errors="coerce")
            frame = frame[(frame.event_type != "rate") | rating.ge(3)].copy()
    frame["work_id"] = frame.work_id.astype(str)
    items = sorted(frame.work_id.dropna().unique().tolist())
    item_to_idx = {value: index + 1 for index, value in enumerate(items)}
    # Unknown items are dropped before split creation; no cross-tenant item map is used.
    frame = frame[frame.work_id.isin(item_to_idx)].copy()
    train_ds = RecentQDataset(frame, args.q, split="train", item_to_idx=item_to_idx)
    valid_ds = RecentQDataset(frame, args.q, split="validation", item_to_idx=item_to_idx)
    test_ds = RecentQDataset(frame, args.q, split="test", item_to_idx=item_to_idx)
    if not len(train_ds):
        raise ValueError("Need users with at least three ordered positive interactions")
    device = torch.device("cuda" if torch.cuda.is_available() and not args.cpu else "cpu")
    if device.type == "cuda":
        torch.set_float32_matmul_precision("high")
    workers = args.workers if device.type == "cuda" else 0
    loader_kwargs = {"num_workers": workers, "pin_memory": device.type == "cuda"}
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True,
                              collate_fn=lambda batch: collate(batch, args.q), **loader_kwargs)
    valid_loader = DataLoader(valid_ds, batch_size=args.batch_size, shuffle=False,
                              collate_fn=lambda batch: collate(batch, args.q), **loader_kwargs) if len(valid_ds) else None
    test_loader = DataLoader(test_ds, batch_size=args.batch_size, shuffle=False,
                             collate_fn=lambda batch: collate(batch, args.q), **loader_kwargs) if len(test_ds) else None
    model = RecentQAttention(len(items), args.dim, args.heads, args.layers, args.q).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    history = []; best = -1.0; best_state = None
    for epoch in range(args.epochs):
        model.train(); total = 0.0; n_batches = 0
        for x, y in train_loader:
            x = x.to(device, non_blocking=True); y = y.to(device, non_blocking=True)
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=use_amp):
                logits = model(x); loss = nn.functional.cross_entropy(logits, y)
            scaler.scale(loss).backward(); scaler.unscale_(optimizer)
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer); scaler.update()
            total += float(loss.detach()); n_batches += 1
        valid_metrics = _metrics(model, valid_loader, device, args.eval_k)
        hit = valid_metrics[f"hit@{args.eval_k}"]
        if hit is not None and hit > best:
            best = hit
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
        history.append({"epoch": epoch + 1, "train_loss": total / max(1, n_batches), **valid_metrics})
        print(history[-1])
    if best_state is not None:
        model.load_state_dict(best_state)
    test_metrics = _metrics(model, test_loader, device, args.eval_k)
    output = Path(args.output); output.mkdir(parents=True, exist_ok=True)
    torch.save({
        "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
        "item_to_idx": item_to_idx, "item_ids": items,
        "config": {"n_items": len(items), "dim": args.dim, "heads": args.heads,
                   "layers": args.layers, "q": args.q, "eval_k": args.eval_k},
        "validation_best_hit": best, "history": history, "test_metrics": test_metrics,
    }, output / "recent_q_attention.pt")
    (output / "recent_q_metrics.json").write_text(json.dumps({"validation_best_hit": best,
        "history": history, "test": test_metrics, "device": str(device)}, indent=2))
    print({"saved": str(output / "recent_q_attention.pt"), "device": str(device),
           "train": len(train_ds), "validation": len(valid_ds), "test": len(test_ds), "test_metrics": test_metrics})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", required=True); p.add_argument("--output", default="models/sequence")
    p.add_argument("--q", type=int, default=20); p.add_argument("--dim", type=int, default=128)
    p.add_argument("--heads", type=int, default=4); p.add_argument("--layers", type=int, default=2)
    p.add_argument("--batch-size", type=int, default=128); p.add_argument("--epochs", type=int, default=10)
    p.add_argument("--lr", type=float, default=1e-3); p.add_argument("--weight-decay", type=float, default=1e-2)
    p.add_argument("--eval-k", type=int, default=10); p.add_argument("--seed", type=int, default=42)
    p.add_argument("--workers", type=int, default=2); p.add_argument("--cpu", action="store_true")
    train(p.parse_args())
