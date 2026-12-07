"""Tenant-isolated, stateless recommendation model service.

The API gateway owns authentication, tenant validation, request rate limits and conversion
between database IDs and HMAC pseudonyms. This service has no database connection. A trained
release is loaded only when its manifest tenant pseudonym exactly matches the request tenant.
No Hugging Face, scikit-learn, or training-time dependency is imported at serving time.
"""
from __future__ import annotations

import hmac
import hashlib
import json
import os
import time
from collections import OrderedDict, Counter
from pathlib import Path
from typing import Any

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from pustakosh_ml.models.native_minilm import NativeMiniLMEncoder, WordPieceTokenizer, SentencePieceTokenizer, encode_texts
from pustakosh_ml.models.rbm import BernoulliRBM


def _model_root() -> Path:
    explicit = os.getenv("MODEL_ROOT")
    if explicit:
        return Path(explicit).resolve()
    configured = Path(os.getenv("MODEL_DIR", "/workspace/models")).resolve()
    # Backward-compatible when MODEL_DIR points directly at releases/current.
    if configured.name == "current" and configured.parent.name == "releases":
        return configured.parent.parent
    return configured


MODEL_ROOT = _model_root()
INTERNAL_SECRET = os.getenv("INFERENCE_SHARED_SECRET", "")
DEVICE = torch.device("cuda" if torch.cuda.is_available() and os.getenv("CUDA_VISIBLE_DEVICES", "") != "-1" else "cpu")
if DEVICE.type == "cuda":
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    try:
        torch.set_float32_matmul_precision("high")
    except Exception:
        pass
else:
    torch.set_num_threads(max(1, int(os.getenv("INFERENCE_CPU_THREADS", str(os.cpu_count() or 2)))))

app = FastAPI(title="Pustakosh Internal Inference", version="1.2.0", docs_url=None, redoc_url=None, openapi_url=None)


class Candidate(BaseModel):
    work_id: str = Field(pattern=r"^work_[0-9a-f]{24}$")
    title: str = Field(default="", max_length=500)
    description: str = Field(default="", max_length=3000)
    authors: list[str] = Field(default_factory=list, max_length=50)
    subjects: list[str] = Field(default_factory=list, max_length=100)
    language: str | None = Field(default=None, max_length=16)


class EmbedRequest(BaseModel):
    tenant_id: str = Field(pattern=r"^tenant_[0-9a-f]{24}$")
    texts: list[str] = Field(min_length=1, max_length=64)
    input_type: str = Field(default="passage", pattern=r"^(query|passage)$")


class RecommendRequest(BaseModel):
    tenant_id: str = Field(pattern=r"^tenant_[0-9a-f]{24}$")
    user_id: str = Field(pattern=r"^user_[0-9a-f]{24}$")
    request_id: str = Field(min_length=8, max_length=64)
    request_context: dict[str, Any]
    features: dict[str, Any] = Field(default_factory=dict)
    preferences: dict[str, Any] = Field(default_factory=dict)
    candidates: list[Candidate] = Field(min_length=1, max_length=5000)
    limit: int = Field(default=20, ge=1, le=100)


class RankerMLP(nn.Module):
    def __init__(self, input_dim: int = 7):
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(input_dim, 64), nn.GELU(), nn.Dropout(0.15),
            nn.Linear(64, 32), nn.GELU(), nn.Linear(32, 1),
        )

    def forward(self, x):
        return self.net(x).squeeze(-1)


class TwoTower(nn.Module):
    def __init__(self, feature_dim: int, dim: int = 96):
        super().__init__()
        self.user = nn.Sequential(nn.Linear(feature_dim, 128), nn.GELU(), nn.Linear(128, dim))
        self.item = nn.Sequential(nn.Linear(feature_dim, 128), nn.GELU(), nn.Linear(128, dim))

    def forward(self, user_features, item_features):
        return (F.normalize(self.user(user_features), dim=-1) * F.normalize(self.item(item_features), dim=-1)).sum(-1)


class RecentQAttention(nn.Module):
    def __init__(self, n_items: int, dim: int = 96, heads: int = 4, layers: int = 2, q: int = 20):
        super().__init__()
        self.q = q
        self.item = nn.Embedding(n_items + 1, dim, padding_idx=0)
        self.pos = nn.Embedding(q, dim)
        block = nn.TransformerEncoderLayer(dim, heads, 4 * dim, batch_first=True, norm_first=True, activation="gelu")
        self.encoder = nn.TransformerEncoder(block, layers)
        self.query = nn.Parameter(torch.randn(1, 1, dim) * 0.02)
        self.attn = nn.MultiheadAttention(dim, heads, batch_first=True)
        self.norm = nn.LayerNorm(dim)
        self.out = nn.Linear(dim, n_items + 1)

    def forward(self, x):
        x = x[:, -self.q:]
        p = torch.arange(x.size(1), device=x.device).unsqueeze(0)
        mask = x.eq(0)
        h = self.encoder(self.item(x) + self.pos(p), src_key_padding_mask=mask)
        q = self.query.expand(x.size(0), -1, -1)
        z, _ = self.attn(q, h, h, key_padding_mask=mask, need_weights=False)
        logits = self.out(self.norm(z[:, 0]))
        logits[:, 0] = torch.finfo(logits.dtype).min
        return logits


def safe_torch_load(path: Path):
    try:
        return torch.load(path, map_location="cpu", weights_only=True)
    except TypeError:  # Older PyTorch versions without weights_only.
        return torch.load(path, map_location="cpu")


class BPRMF(nn.Module):
    def __init__(self, n_users: int, n_items: int, dim: int = 64):
        super().__init__()
        self.user = nn.Embedding(n_users + 1, dim, padding_idx=0)
        self.item = nn.Embedding(n_items + 1, dim, padding_idx=0)
        self.ub = nn.Embedding(n_users + 1, 1)
        self.ib = nn.Embedding(n_items + 1, 1)

    def score(self, user_index, item_index):
        return ((self.user(user_index) * self.item(item_index)).sum(-1)
                + self.ub(user_index).squeeze(-1) + self.ib(item_index).squeeze(-1))


class HistoryTokenizer:
    """Small inference-only tokenizer; no Transformers/Hugging Face dependency."""
    def __init__(self, payload: dict):
        self.level = str(payload.get("level", "word"))
        self.stoi = {str(k): int(v) for k, v in payload.get("stoi", {}).items()}

    def split(self, text: str) -> list[str]:
        import re, unicodedata
        text = unicodedata.normalize("NFKC", str(text)).lower()
        if self.level == "byte":
            return [f"b{x:02x}" for x in text.encode("utf-8")]
        return re.findall(r"[\w]+|[^\w\s]", text, flags=re.UNICODE)

    def encode_history(self, history: list[str], metadata: dict, max_len: int) -> list[int]:
        ids: list[int] = []
        for position, work_id in enumerate(history[-20:]):
            if position:
                ids.append(self.stoi.get("<sep>", 2))
            item = metadata.get(work_id, {})
            text = item.get("text") or " ".join([
                str(item.get("title", "")), str(item.get("authors", "")),
                " ".join(item.get("subjects", [])), str(item.get("description", "")),
            ])
            ids.extend(self.stoi.get(token, 1) for token in self.split(text))
        ids = ids[-max_len:]
        return ids or [1]


class SDPASelfAttention(nn.Module):
    def __init__(self, dim: int, heads: int, dropout: float = 0.1):
        super().__init__()
        self.heads = heads
        self.head_dim = dim // heads
        self.qkv = nn.Linear(dim, 3 * dim)
        self.proj = nn.Linear(dim, dim)
        self.drop = dropout

    def forward(self, x):
        b, t, c = x.shape
        qkv = self.qkv(x).reshape(b, t, 3, self.heads, self.head_dim).permute(2, 0, 3, 1, 4)
        q, k, v = qkv[0], qkv[1], qkv[2]
        z = F.scaled_dot_product_attention(q, k, v,
            dropout_p=self.drop if self.training else 0.0, is_causal=True)
        return self.proj(z.transpose(1, 2).contiguous().reshape(b, t, c))


class TransformerBlock(nn.Module):
    def __init__(self, dim: int, heads: int, drop: float = 0.1):
        super().__init__()
        self.n1 = nn.LayerNorm(dim)
        self.attn = SDPASelfAttention(dim, heads, drop)
        self.n2 = nn.LayerNorm(dim)
        self.ff = nn.Sequential(nn.Linear(dim, 4 * dim), nn.GELU(), nn.Dropout(drop),
                                nn.Linear(4 * dim, dim), nn.Dropout(drop))

    def forward(self, x):
        x = x + self.attn(self.n1(x))
        return x + self.ff(self.n2(x))


class HistoryTransformer(nn.Module):
    def __init__(self, vocab: int, n_items: int, dim: int = 128, heads: int = 4,
                 layers: int = 2, max_len: int = 96):
        super().__init__()
        self.token = nn.Embedding(vocab, dim, padding_idx=0)
        self.pos = nn.Embedding(max_len, dim)
        self.blocks = nn.Sequential(*[TransformerBlock(dim, heads) for _ in range(layers)])
        self.norm = nn.LayerNorm(dim)
        self.head = nn.Linear(dim, n_items + 1)
        self.max_len = max_len

    def forward(self, x, lengths):
        x = x[:, -self.max_len:]
        lengths = lengths.clamp(min=1, max=x.size(1))
        pos = torch.arange(x.size(1), device=x.device).unsqueeze(0)
        h = self.blocks(self.token(x) + self.pos(pos))
        last = h[torch.arange(h.size(0), device=h.device), lengths.to(h.device) - 1]
        logits = self.head(self.norm(last))
        logits[:, 0] = torch.finfo(logits.dtype).min
        return logits


class TenantRuntime:
    """One tenant-bound immutable model release. Never borrows another tenant's artifacts."""

    def __init__(self, tenant_pseudonym: str):
        self.tenant_pseudonym = tenant_pseudonym
        self.model_dir: Path | None = None
        self.model_version = "cold-start-baseline"
        self.item_ids: list[str] = []
        self.item_index: dict[str, int] = {}
        self.vectors: torch.Tensor | None = None
        self.two_tower_vectors: torch.Tensor | None = None
        self.item_svd_features: torch.Tensor | None = None
        self.two_tower: TwoTower | None = None
        self.popularity: dict[str, float] = {}
        self.bigram: dict[str, dict[str, float]] = {}
        self.trigram: dict[str, dict[str, float]] = {}
        self.metadata: dict[str, dict[str, Any]] = {}
        self.ranker: RankerMLP | None = None
        self.ranker_mean: np.ndarray | None = None
        self.ranker_scale: np.ndarray | None = None
        self.recent_q: RecentQAttention | None = None
        self.recent_q_item_to_idx: dict[str, int] = {}
        self.bpr: BPRMF | None = None
        self.bpr_user_to_idx: dict[str, int] = {}
        self.bpr_item_to_idx: dict[str, int] = {}
        self.rbm: BernoulliRBM | None = None
        self.rbm_item_to_idx: dict[str, int] = {}
        self.history_models: dict[str, HistoryTransformer] = {}
        self.history_tokenizers: dict[str, HistoryTokenizer] = {}
        self.history_item_to_idx: dict[str, int] = {}
        self.history_max_len: dict[str, int] = {}
        self.metadata_encoder: NativeMiniLMEncoder | None = None
        self.metadata_tokenizer: WordPieceTokenizer | SentencePieceTokenizer | None = None
        self.metadata_encoder_manifest: dict[str, Any] = {}
        self.loaded = False
        self.load()

    def _candidates(self) -> list[Path]:
        # Preferred production layout: models/tenants/<HMAC tenant>/releases/current.
        paths = [
            MODEL_ROOT / "tenants" / self.tenant_pseudonym / "releases" / "current",
            MODEL_ROOT / "tenants" / self.tenant_pseudonym / "current",
            MODEL_ROOT / "releases" / "current",  # compatibility for single-tenant local deployment
            MODEL_ROOT,
        ]
        configured = os.getenv("MODEL_DIR")
        if configured:
            paths.append(Path(configured).resolve())
        unique = []
        for item in paths:
            resolved = item.resolve()
            if resolved not in unique:
                unique.append(resolved)
        return unique

    @staticmethod
    def _manifest_is_intact(path: Path, manifest: dict) -> bool:
        """Verify immutable release checksums before loading any tensors onto the device."""
        entries = manifest.get("files")
        if not isinstance(entries, list) or not entries:
            return False
        root = path.resolve()
        for entry in entries:
            if not isinstance(entry, dict):
                return False
            relative = Path(str(entry.get("path", "")))
            candidate = (root / relative).resolve()
            if relative.is_absolute() or not candidate.is_relative_to(root) or not candidate.is_file():
                return False
            expected = str(entry.get("sha256", ""))
            if len(expected) != 64:
                return False
            digest = hashlib.sha256()
            try:
                with candidate.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
            except OSError:
                return False
            if not hmac.compare_digest(digest.hexdigest(), expected):
                return False
        required = ("item_ids.json", "item_embeddings.npy", "popularity.json")
        return all((root / name).is_file() for name in required)

    def _resolve_release(self) -> Path | None:
        for path in self._candidates():
            manifest_file = path / "manifest.json"
            if not manifest_file.is_file():
                continue
            try:
                manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            # Hard isolation boundary: tenant mismatch, synthetic training data or
            # an unverified/tampered artifact release is never eligible for serving.
            if manifest.get("tenant_pseudonym") != self.tenant_pseudonym:
                continue
            if manifest.get("synthetic_interactions", False):
                continue
            if not self._manifest_is_intact(path, manifest):
                continue
            self.model_version = str(manifest.get("release_id", path.name))
            return path
        return None

    def load(self):
        release = self._resolve_release()
        if release is None:
            self.loaded = True
            return
        self.model_dir = release
        ids_path, vectors_path = release / "item_ids.json", release / "item_embeddings.npy"
        if ids_path.exists() and vectors_path.exists():
            ids = json.loads(ids_path.read_text(encoding="utf-8"))
            matrix = np.load(vectors_path, mmap_mode="r")
            if matrix.ndim == 2 and len(ids) == matrix.shape[0]:
                self.item_ids = [str(x) for x in ids]
                self.item_index = {value: i for i, value in enumerate(self.item_ids)}
                self.vectors = F.normalize(torch.from_numpy(np.asarray(matrix, dtype=np.float32).copy()).to(DEVICE), dim=1)
        tower_path = release / "two_tower_item_embeddings.npy"
        svd_path = release / "item_svd_features.npy"
        tower_state_path = release / "two_tower.pt"
        if tower_path.exists() and svd_path.exists() and tower_state_path.exists() and self.item_ids:
            try:
                tower_matrix = np.load(tower_path, mmap_mode="r")
                svd_matrix = np.load(svd_path, mmap_mode="r")
                if tower_matrix.ndim == 2 and svd_matrix.ndim == 2 and tower_matrix.shape[0] == len(self.item_ids) and svd_matrix.shape[0] == len(self.item_ids):
                    saved_tower = safe_torch_load(tower_state_path)
                    cfg = saved_tower.get("config", {})
                    self.two_tower = TwoTower(int(cfg.get("feature_dim", svd_matrix.shape[1])), int(cfg.get("dim", 96))).to(DEVICE)
                    self.two_tower.load_state_dict(saved_tower["state_dict"]); self.two_tower.eval()
                    self.two_tower_vectors = F.normalize(torch.from_numpy(np.asarray(tower_matrix, dtype=np.float32).copy()).to(DEVICE), dim=1)
                    self.item_svd_features = torch.from_numpy(np.asarray(svd_matrix, dtype=np.float32).copy()).to(DEVICE)
            except Exception:
                self.two_tower = None; self.two_tower_vectors = None; self.item_svd_features = None
        native_encoder_dir = release / "metadata_encoder"
        if (native_encoder_dir / "model.pt").is_file() and (
            (native_encoder_dir / "vocab.txt").is_file() or
            (native_encoder_dir / "sentencepiece.bpe.model").is_file()
        ):
            try:
                self.metadata_encoder, self.metadata_tokenizer = NativeMiniLMEncoder.from_release(native_encoder_dir, DEVICE)
                self.metadata_encoder_manifest = json.loads((native_encoder_dir / "native_encoder_manifest.json").read_text(encoding="utf-8"))
            except Exception:
                self.metadata_encoder = None
                self.metadata_tokenizer = None
                self.metadata_encoder_manifest = {}
        for filename, attr in (
            ("popularity.json", "popularity"), ("ngram_transitions.json", "bigram"),
            ("trigram_transitions.json", "trigram"), ("item_metadata.json", "metadata"),
        ):
            path = release / filename
            if path.is_file():
                try:
                    setattr(self, attr, json.loads(path.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    pass
        ranker_path = release / "tier1_ranker.pt"
        scaler_path = release / "ranker_scaler.npz"
        if ranker_path.is_file() and scaler_path.is_file():
            try:
                saved = safe_torch_load(ranker_path)
                config = saved.get("config", {})
                self.ranker = RankerMLP(int(config.get("input_dim", 7))).to(DEVICE)
                self.ranker.load_state_dict(saved["state_dict"])
                self.ranker.eval()
                scaler = np.load(scaler_path)
                self.ranker_mean = np.asarray(scaler["mean"], dtype=np.float32)
                self.ranker_scale = np.maximum(np.asarray(scaler["scale"], dtype=np.float32), 1e-6)
            except Exception:
                self.ranker = None
        recent_path = release / "recent_q_attention.pt"
        if recent_path.is_file():
            try:
                saved = safe_torch_load(recent_path)
                cfg = saved.get("config", {})
                self.recent_q_item_to_idx = {str(k): int(v) for k, v in saved.get("item_to_idx", {}).items()}
                self.recent_q = RecentQAttention(
                    int(cfg.get("n_items", len(self.recent_q_item_to_idx))),
                    int(cfg.get("dim", 96)), int(cfg.get("heads", 4)),
                    int(cfg.get("layers", 2)), int(cfg.get("q", 20)),
                ).to(DEVICE)
                self.recent_q.load_state_dict(saved["state_dict"])
                self.recent_q.eval()
            except Exception:
                self.recent_q = None
                self.recent_q_item_to_idx = {}
        bpr_path = release / "bpr_mf.pt"
        if bpr_path.is_file():
            try:
                saved = safe_torch_load(bpr_path); cfg = saved.get("config", {})
                self.bpr = BPRMF(int(cfg.get("n_users", 0)), int(cfg.get("n_items", 0)), int(cfg.get("dim", 64))).to(DEVICE)
                self.bpr.load_state_dict(saved["state_dict"]); self.bpr.eval()
                self.bpr_user_to_idx = {str(k): int(v) for k, v in saved.get("user_to_idx", {}).items()}
                self.bpr_item_to_idx = {str(k): int(v) for k, v in saved.get("item_to_idx", {}).items()}
            except Exception:
                self.bpr = None; self.bpr_user_to_idx = {}; self.bpr_item_to_idx = {}

        # Bernoulli RBM uses a tenant-local visible item vocabulary. It conditions on
        # pseudonymized recent positive interactions and does not require a user embedding.
        rbm_path = release / "rbm.pt"
        if rbm_path.is_file():
            try:
                saved = safe_torch_load(rbm_path)
                cfg = saved.get("config", {})
                if saved.get("tenant_pseudonym") != self.tenant_pseudonym:
                    raise ValueError("RBM artifact must explicitly match the serving tenant")
                if saved.get("synthetic_interactions", False):
                    raise ValueError("Synthetic-interaction RBM cannot serve production traffic")
                item_map = {str(k): int(v) for k, v in saved.get("item_to_idx", {}).items()}
                n_items = int(cfg.get("n_items", len(item_map)))
                if not item_map or n_items != len(item_map) or set(item_map.values()) != set(range(n_items)):
                    raise ValueError("RBM item map/config mismatch; visible-unit indices must be contiguous and zero-based")
                model = BernoulliRBM(n_items, int(cfg.get("n_hidden", 128))).to(DEVICE)
                model.load_state_dict(saved["state_dict"])
                model.eval()
                self.rbm = model
                self.rbm_item_to_idx = item_map
            except Exception:
                self.rbm = None
                self.rbm_item_to_idx = {}

        # Both custom text-history Transformers are loaded from plain state_dicts and
        # locally saved token maps. Hugging Face is not a runtime dependency.
        for level in ("byte", "word"):
            checkpoint = release / f"{level}_history_transformer.pt"
            tokenizer_path = release / f"{level}_tokenizer.json"
            if not checkpoint.is_file() or not tokenizer_path.is_file():
                continue
            try:
                saved = safe_torch_load(checkpoint); cfg = saved.get("config", {})
                item_map = {str(k): int(v) for k, v in saved.get("item_to_idx", {}).items()}
                tokenizer_payload = json.loads(tokenizer_path.read_text(encoding="utf-8"))
                tokenizer = HistoryTokenizer(tokenizer_payload)
                model = HistoryTransformer(
                    int(cfg.get("vocab_size", len(tokenizer.stoi))),
                    int(cfg.get("n_items", len(item_map))),
                    int(cfg.get("dim", 128)), int(cfg.get("heads", 4)),
                    int(cfg.get("layers", 2)), int(cfg.get("max_len", 96)),
                ).to(DEVICE)
                model.load_state_dict(saved["state_dict"]); model.eval()
                if self.history_item_to_idx and self.history_item_to_idx != item_map:
                    # The two model variants in a release must share one item space.
                    continue
                self.history_item_to_idx = item_map
                self.history_models[level] = model
                self.history_tokenizers[level] = tokenizer
                self.history_max_len[level] = int(cfg.get("max_len", 96))
            except Exception:
                self.history_models.pop(level, None); self.history_tokenizers.pop(level, None); self.history_max_len.pop(level, None)
        self.loaded = True

    def _ranker_features(self, candidate: Candidate, popularity: float, affinity: float, author_affinity: float) -> list[float]:
        return [
            float(np.log1p(max(0.0, popularity))), affinity, author_affinity,
            float(len(candidate.subjects)), float(bool(candidate.subjects)),
            float(candidate.language in ("ne", "hi", "en")), float(len(candidate.title)),
        ]

    def score(self, payload: RecommendRequest) -> dict:
        if not self.loaded:
            self.load()
        candidates = payload.candidates
        features = payload.features or {}
        preferences = payload.preferences or {}
        recent = [str(x) for x in features.get("recent_work_ids", []) if isinstance(x, str)][-50:]
        recent_known = [x for x in recent if x in self.item_index]
        favorite = {str(x).casefold() for x in preferences.get("favorite_subjects", [])}
        favorite_authors = {str(x).casefold() for x in preferences.get("favorite_authors", [])}
        avoid = {str(x).casefold() for x in preferences.get("avoid_subjects", [])}
        preferred_languages = {str(x).casefold() for x in preferences.get("preferred_languages", [])}
        affinities = {str(k).casefold(): float(v) for k, v in (features.get("subject_scores") or {}).items()}
        author_affinities = {str(k).casefold(): float(v) for k, v in (features.get("author_scores") or {}).items()}
        total_affinity = sum(max(0.0, x) for x in affinities.values()) or 1.0
        total_author_affinity = sum(max(0.0, x) for x in author_affinities.values()) or 1.0
        last1 = recent[-1] if recent else None
        last2 = recent[-2] + "|" + recent[-1] if len(recent) >= 2 else None
        transitions1 = self.bigram.get(last1, {}) if last1 else {}
        transitions2 = self.trigram.get(last2, {}) if last2 else {}
        pop_values = [max(0.0, float(self.popularity.get(c.work_id, 0.0))) for c in candidates]
        pop_max = max(pop_values, default=1.0) or 1.0

        user_vector = None
        vectors = self.two_tower_vectors if self.two_tower_vectors is not None else self.vectors
        if self.two_tower is not None and self.item_svd_features is not None:
            seed_ids = recent_known[-20:]
            if not seed_ids:
                # New-user onboarding cold start: derive a profile from matching metadata, not a user-ID embedding.
                seed_ids = [wid for wid in self.item_ids if
                    ({str(x).casefold() for x in self.metadata.get(wid, {}).get("subjects", [])} & favorite) and
                    not ({str(x).casefold() for x in self.metadata.get(wid, {}).get("subjects", [])} & avoid)][:20]
            if seed_ids:
                positions = [self.item_index[x] for x in seed_ids]
                history_features = self.item_svd_features[positions].mean(dim=0, keepdim=True)
                with torch.inference_mode():
                    user_vector = F.normalize(self.two_tower.user(history_features), dim=1)[0]
        elif vectors is not None and recent_known:
            positions = [self.item_index[x] for x in recent_known[-20:]]
            user_vector = F.normalize(vectors[positions].mean(dim=0, keepdim=True), dim=1)[0]

        base_scores: list[float] = []
        ranker_features: list[list[float]] = []
        for i, candidate in enumerate(candidates):
            subjects = {str(x).casefold() for x in candidate.subjects}
            subject_affinity = sum(max(0.0, affinities.get(s, 0.0)) for s in subjects) / total_affinity
            subject_affinity += 1.0 if subjects & favorite else 0.0
            author_names = {str(x).casefold() for x in candidate.authors}
            author_affinity = sum(max(0.0, author_affinities.get(a, 0.0)) for a in author_names) / total_author_affinity
            author_affinity += 1.0 if author_names & favorite_authors else 0.0
            avoid_penalty = 1.0 if subjects & avoid else 0.0
            language_bonus = 0.08 if candidate.language and candidate.language.casefold() in preferred_languages else 0.0
            embedding_score = 0.0
            position = self.item_index.get(candidate.work_id)
            if user_vector is not None and position is not None:
                embedding_score = float(torch.dot(user_vector, vectors[position]).item())
                embedding_score = max(0.0, min(1.0, (embedding_score + 1.0) / 2.0))
            pop_score = float(np.log1p(pop_values[i]) / np.log1p(pop_max)) if pop_max > 0 else 0.0
            transition_score = max(float(transitions1.get(candidate.work_id, 0.0)), 1.5 * float(transitions2.get(candidate.work_id, 0.0)))
            base = 0.39 * embedding_score + 0.22 * subject_affinity + 0.08 * author_affinity + 0.15 * pop_score + 0.16 * transition_score + language_bonus - 0.4 * avoid_penalty
            base_scores.append(base)
            ranker_features.append(self._ranker_features(candidate, pop_values[i], subject_affinity, author_affinity))

        base_scores_np = np.asarray(base_scores, dtype=np.float32)
        # Tier-1 small MLP executes on the selected device; deterministic fallback remains available.
        tier1_scores = base_scores_np.copy()
        model_components = ["metadata-content", "tenant-popularity", "transitions"]
        # RBM is a user-history-conditioned reconstruction model. It contributes only
        # when at least two recent works exist in this tenant-bound RBM vocabulary.
        rbm_history = [self.rbm_item_to_idx[x] for x in recent if x in self.rbm_item_to_idx]
        if self.rbm is not None and len(set(rbm_history)) >= 2:
            try:
                rbm_values = np.full(len(candidates), -1.0, dtype=np.float32)
                valid_rbm = [(i, self.rbm_item_to_idx.get(c.work_id)) for i, c in enumerate(candidates)]
                valid_rbm = [(i, idx) for i, idx in valid_rbm if idx is not None]
                if valid_rbm:
                    candidate_indices = [idx for _, idx in valid_rbm]
                    with torch.inference_mode():
                        values = self.rbm.score_history(rbm_history[-50:], candidate_indices, device=DEVICE).float().cpu().numpy()
                    for (candidate_pos, _), value in zip(valid_rbm, values):
                        rbm_values[candidate_pos] = float(value)
                    valid_mask = rbm_values >= 0
                    if valid_mask.any():
                        lo, hi = float(rbm_values[valid_mask].min()), float(rbm_values[valid_mask].max())
                        normalized_rbm = np.full_like(rbm_values, -1.0)
                        normalized_rbm[valid_mask] = (rbm_values[valid_mask] - lo) / max(1e-6, hi - lo)
                        # Items outside the RBM vocabulary (for example newly imported works)
                        # keep their metadata score; absence from training is not a negative label.
                        tier1_scores[valid_mask] = 0.88 * tier1_scores[valid_mask] + 0.12 * normalized_rbm[valid_mask]
                        model_components.append("bernoulli-rbm-cd")
            except (RuntimeError, ValueError, IndexError):
                # RBM is optional: malformed/incompatible releases must degrade to the
                # deterministic hybrid path rather than taking down recommendations.
                pass
        # Tenant-specific BPR contributes only for users and items present in this exact
        # pseudonymized training export. Unknown users take the content/onboarding path.
        bpr_user_index = self.bpr_user_to_idx.get(payload.user_id)
        if self.bpr is not None and bpr_user_index is not None:
            item_positions = [(i, self.bpr_item_to_idx.get(c.work_id)) for i, c in enumerate(candidates)]
            valid = [(i, idx) for i, idx in item_positions if idx is not None]
            if valid:
                with torch.inference_mode():
                    users = torch.full((len(valid),), bpr_user_index, dtype=torch.long, device=DEVICE)
                    items = torch.tensor([idx for _, idx in valid], dtype=torch.long, device=DEVICE)
                    bpr_values = self.bpr.score(users, items).float().cpu().numpy()
                lo, hi = float(bpr_values.min()), float(bpr_values.max())
                for (candidate_pos, _), value in zip(valid, bpr_values):
                    tier1_scores[candidate_pos] = 0.85 * tier1_scores[candidate_pos] + 0.15 * ((float(value) - lo) / max(1e-6, hi - lo))
                model_components.append("bpr-mf")
        if self.ranker is not None and self.ranker_mean is not None and self.ranker_scale is not None:
            x = (np.asarray(ranker_features, dtype=np.float32) - self.ranker_mean) / self.ranker_scale
            with torch.inference_mode():
                neural = torch.sigmoid(self.ranker(torch.from_numpy(x).to(DEVICE))).float().cpu().numpy()
            tier1_scores = 0.68 * neural + 0.32 * tier1_scores
            model_components.append("tier-1-mlp")
        ranked_indices = np.argsort(-tier1_scores)[: max(payload.limit, 2)]
        top_values = tier1_scores[ranked_indices]
        margin = float(top_values[0] - top_values[1]) if len(top_values) > 1 else 1.0
        tier = "tier-1-mlp" if self.ranker is not None else "tier-1-hybrid-fallback"
        escalated = False

        # Tier-2 cascade: escalate only low-margin requests with enough recent sequence context.
        # Every model artifact is tenant-bound; the score map only contains candidate IDs
        # supplied by the tenant-scoped API after authorization and retrieval.
        threshold = float(os.getenv("TIER2_MARGIN_THRESHOLD", "0.035"))
        if len(recent) >= 2 and margin < threshold:
            deep_model_scores: list[np.ndarray] = []
            if self.recent_q is not None:
                sequence = [self.recent_q_item_to_idx[x] for x in recent[-self.recent_q.q:]
                            if x in self.recent_q_item_to_idx]
                if len(sequence) >= 2:
                    x = torch.zeros((1, self.recent_q.q), dtype=torch.long, device=DEVICE)
                    x[0, -len(sequence):] = torch.tensor(sequence, dtype=torch.long, device=DEVICE)
                    with torch.inference_mode():
                        logits = self.recent_q(x)[0]
                    values = np.asarray([float(logits[self.recent_q_item_to_idx[c.work_id]].item())
                                         if c.work_id in self.recent_q_item_to_idx else -1e9
                                         for c in candidates], dtype=np.float32)
                    if np.any(values > -1e8): deep_model_scores.append(values)
            for level, model in self.history_models.items():
                if not self.history_item_to_idx:
                    continue
                history = [wid for wid in recent[-20:] if wid in self.history_item_to_idx]
                if len(history) < 2:
                    continue
                tokenizer = self.history_tokenizers[level]
                max_len = self.history_max_len.get(level, 96)
                encoded = tokenizer.encode_history(history, self.metadata, max_len)
                x = torch.zeros((1, max_len), dtype=torch.long, device=DEVICE)
                length = min(len(encoded), max_len)
                x[0, :length] = torch.tensor(encoded[-length:], dtype=torch.long, device=DEVICE)
                lengths = torch.tensor([length], dtype=torch.long, device=DEVICE)
                with torch.inference_mode():
                    logits = model(x, lengths)[0]
                values = np.asarray([float(logits[self.history_item_to_idx[c.work_id]].item())
                                     if c.work_id in self.history_item_to_idx else -1e9
                                     for c in candidates], dtype=np.float32)
                if np.any(values > -1e8): deep_model_scores.append(values)
            if deep_model_scores:
                normalized = []
                for values in deep_model_scores:
                    valid = values > -1e8
                    scaled = np.zeros_like(values)
                    if valid.any():
                        lo, hi = float(values[valid].min()), float(values[valid].max())
                        scaled[valid] = (values[valid] - lo) / max(1e-6, hi - lo)
                        scaled[~valid] = -1.0
                    normalized.append(scaled)
                deep = np.mean(np.stack(normalized), axis=0)
                base_lo, base_hi = float(tier1_scores.min()), float(tier1_scores.max())
                base_norm = (tier1_scores - base_lo) / max(1e-6, base_hi - base_lo)
                tier1_scores = 0.35 * base_norm + 0.65 * deep
                ranked_indices = np.argsort(-tier1_scores)[:payload.limit]
                model_names = []
                if self.recent_q is not None: model_names.append("recent-q")
                if self.rbm is not None and len(set(rbm_history)) >= 2: model_names.append("bernoulli-rbm")
                model_names.extend(self.history_models.keys())
                tier = "tier-2-" + "+".join(model_names)
                escalated = True

        scored = []
        for index in ranked_indices[:payload.limit]:
            candidate = candidates[int(index)]
            score = float(tier1_scores[int(index)])
            scored.append({
                "work_id": candidate.work_id, "score": score,
                "reason": "recent reading sequence" if escalated else "metadata, preference and interaction ranking",
            })
        return {
            "items": scored, "tier": tier, "model_version": self.model_version,
            "device": str(DEVICE), "candidate_count": len(candidates),
            "escalated": escalated, "tenant_model_loaded": self.model_dir is not None,
            "model_components": model_components,
        }


class RuntimeRegistry:
    """Small LRU cache bounds GPU memory; each runtime is pinned to one tenant pseudonym."""
    def __init__(self, maximum: int = 2):
        self.maximum = max(1, maximum)
        self.cache: OrderedDict[str, TenantRuntime] = OrderedDict()

    def get(self, tenant_pseudonym: str) -> TenantRuntime:
        runtime = self.cache.pop(tenant_pseudonym, None)
        if runtime is None:
            runtime = TenantRuntime(tenant_pseudonym)
        self.cache[tenant_pseudonym] = runtime
        while len(self.cache) > self.maximum:
            self.cache.popitem(last=False)
            if DEVICE.type == "cuda":
                torch.cuda.empty_cache()
        return runtime


registry = RuntimeRegistry(int(os.getenv("MAX_TENANT_MODEL_CACHE", "2")))


@app.get("/health")
def health():
    return {"status": "ok", "service": "pustakosh-inference", "device": str(DEVICE),
            "cuda_available": torch.cuda.is_available(), "cached_tenant_models": len(registry.cache),
            "model_root_exists": MODEL_ROOT.exists()}


def context_input_type(payload: EmbedRequest) -> str:
    return payload.input_type


@app.post("/internal/v1/embed")
def embed_metadata(payload: EmbedRequest, x_pustakosh_internal: str = Header(default="")):
    if not INTERNAL_SECRET or not hmac.compare_digest(x_pustakosh_internal, INTERNAL_SECRET):
        raise HTTPException(401, "Invalid internal service credential")
    runtime = registry.get(payload.tenant_id)
    if runtime.metadata_encoder is None or runtime.metadata_tokenizer is None:
        raise HTTPException(503, "Native metadata encoder is not included in this tenant's model release")
    cleaned = [str(text).strip()[:12000] for text in payload.texts]
    if not any(cleaned):
        raise HTTPException(422, "At least one non-empty text is required")
    started = time.perf_counter()
    encoder_prefix = (runtime.metadata_encoder_manifest.get("query_prefix", "")
                      if context_input_type(payload) == "query" else
                      runtime.metadata_encoder_manifest.get("passage_prefix", ""))
    vectors = encode_texts(runtime.metadata_encoder, runtime.metadata_tokenizer,
                           cleaned, batch_size=min(32, len(cleaned)), device=DEVICE,
                           text_prefix=encoder_prefix)
    return {"model_version": runtime.model_version, "device": str(DEVICE),
            "dimension": int(vectors.shape[1]), "embeddings": vectors.tolist(),
            "latency_ms": round((time.perf_counter() - started) * 1000, 3)}


@app.post("/internal/v1/recommend")
def recommend(payload: RecommendRequest, x_pustakosh_internal: str = Header(default="")):
    if not INTERNAL_SECRET or not hmac.compare_digest(x_pustakosh_internal, INTERNAL_SECRET):
        raise HTTPException(401, "Invalid internal service credential")
    context = payload.request_context
    if context.get("tenant_id") != payload.tenant_id or context.get("user_id") != payload.user_id:
        raise HTTPException(400, "Request context envelope does not match authenticated identifiers")
    if context.get("catalog_scope") != "tenant" or context.get("request_type") != "recommendation":
        raise HTTPException(400, "Invalid internal request scope")
    started = time.perf_counter()
    try:
        runtime = registry.get(payload.tenant_id)
        result = runtime.score(payload)
    except Exception as exc:
        # Do not log identifiers or payloads; outer API retains its deterministic fallback.
        raise HTTPException(503, "Model scorer unavailable") from exc
    result["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
    return result
