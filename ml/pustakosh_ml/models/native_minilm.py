"""Small native PyTorch BERT/MiniLM encoder for metadata embeddings.

The module intentionally has no Transformers, SentenceTransformers or Tokenizers
runtime dependency. State-dict module names mirror the Hugging Face BERT encoder
so a checkpoint can be exported once and served with this implementation.
"""
from __future__ import annotations
import json
import re
import unicodedata
from pathlib import Path
from typing import Any
import torch
from torch import nn
from torch.nn import functional as F


class BertEmbeddings(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        hidden = int(config["hidden_size"])
        self.word_embeddings = nn.Embedding(int(config["vocab_size"]), hidden, padding_idx=0)
        self.position_embeddings = nn.Embedding(int(config.get("max_position_embeddings", 512)), hidden)
        self.token_type_embeddings = nn.Embedding(int(config.get("type_vocab_size", 2)), hidden)
        self.LayerNorm = nn.LayerNorm(hidden, eps=float(config.get("layer_norm_eps", 1e-12)))
        self.dropout = nn.Dropout(float(config.get("hidden_dropout_prob", 0.1)))

    def forward(self, input_ids: torch.Tensor, token_type_ids: torch.Tensor | None = None):
        batch, length = input_ids.shape
        position = torch.arange(length, device=input_ids.device).unsqueeze(0).expand(batch, -1)
        if token_type_ids is None:
            token_type_ids = torch.zeros_like(input_ids)
        hidden = (self.word_embeddings(input_ids) + self.position_embeddings(position)
                  + self.token_type_embeddings(token_type_ids))
        return self.dropout(self.LayerNorm(hidden))


class BertSelfAttention(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        hidden = int(config["hidden_size"])
        self.num_attention_heads = int(config["num_attention_heads"])
        if hidden % self.num_attention_heads:
            raise ValueError("hidden_size must be divisible by num_attention_heads")
        self.attention_head_size = hidden // self.num_attention_heads
        self.all_head_size = hidden
        self.query = nn.Linear(hidden, hidden)
        self.key = nn.Linear(hidden, hidden)
        self.value = nn.Linear(hidden, hidden)
        self.dropout = float(config.get("attention_probs_dropout_prob", 0.1))

    def _shape(self, tensor: torch.Tensor) -> torch.Tensor:
        batch, length, _ = tensor.shape
        return tensor.view(batch, length, self.num_attention_heads, self.attention_head_size).transpose(1, 2)

    def forward(self, hidden: torch.Tensor, attention_mask: torch.Tensor):
        query = self._shape(self.query(hidden))
        key = self._shape(self.key(hidden))
        value = self._shape(self.value(hidden))
        # SDPA selects the available PyTorch backend (Flash/efficient/math) at runtime.
        allowed_keys = attention_mask[:, None, None, :].to(dtype=torch.bool)
        attended = F.scaled_dot_product_attention(
            query, key, value, attn_mask=allowed_keys,
            dropout_p=self.dropout if self.training else 0.0,
            is_causal=False,
        )
        return attended.transpose(1, 2).contiguous().view(hidden.shape)


class BertSelfOutput(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        hidden = int(config["hidden_size"])
        self.dense = nn.Linear(hidden, hidden)
        self.LayerNorm = nn.LayerNorm(hidden, eps=float(config.get("layer_norm_eps", 1e-12)))
        self.dropout = nn.Dropout(float(config.get("hidden_dropout_prob", 0.1)))

    def forward(self, attended: torch.Tensor, residual: torch.Tensor):
        return self.LayerNorm(self.dropout(self.dense(attended)) + residual)


class BertAttention(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        # Register the submodule under the exact HF state-dict namespace: attention.self.*
        self.add_module("self", BertSelfAttention(config))
        self.output = BertSelfOutput(config)

    def forward(self, hidden: torch.Tensor, attention_mask: torch.Tensor):
        attended = self._modules["self"](hidden, attention_mask)
        return self.output(attended, hidden)


class BertIntermediate(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.dense = nn.Linear(int(config["hidden_size"]), int(config["intermediate_size"]))

    def forward(self, hidden: torch.Tensor):
        return F.gelu(self.dense(hidden))


class BertOutput(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        hidden = int(config["hidden_size"])
        self.dense = nn.Linear(int(config["intermediate_size"]), hidden)
        self.LayerNorm = nn.LayerNorm(hidden, eps=float(config.get("layer_norm_eps", 1e-12)))
        self.dropout = nn.Dropout(float(config.get("hidden_dropout_prob", 0.1)))

    def forward(self, intermediate: torch.Tensor, residual: torch.Tensor):
        return self.LayerNorm(self.dropout(self.dense(intermediate)) + residual)


class BertLayer(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.attention = BertAttention(config)
        self.intermediate = BertIntermediate(config)
        self.output = BertOutput(config)

    def forward(self, hidden: torch.Tensor, attention_mask: torch.Tensor):
        attended = self.attention(hidden, attention_mask)
        return self.output(self.intermediate(attended), attended)


class BertEncoder(nn.Module):
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.layer = nn.ModuleList([BertLayer(config) for _ in range(int(config["num_hidden_layers"]))])

    def forward(self, hidden: torch.Tensor, attention_mask: torch.Tensor):
        for layer in self.layer:
            hidden = layer(hidden, attention_mask)
        return hidden


class NativeMiniLMEncoder(nn.Module):
    """BERT encoder plus attention-mask-aware mean pooling and L2 normalization."""
    def __init__(self, config: dict[str, Any]):
        super().__init__()
        self.config = dict(config)
        self.embeddings = BertEmbeddings(config)
        self.encoder = BertEncoder(config)
        self.max_length = int(config.get("max_position_embeddings", 512))

    def forward(self, input_ids: torch.Tensor, attention_mask: torch.Tensor,
                token_type_ids: torch.Tensor | None = None, normalize: bool = True):
        hidden = self.embeddings(input_ids, token_type_ids)
        hidden = self.encoder(hidden, attention_mask)
        mask = attention_mask.unsqueeze(-1).to(hidden.dtype)
        pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1.0)
        return F.normalize(pooled, p=2, dim=-1) if normalize else pooled

    @classmethod
    def from_release(cls, directory: str | Path, device: str | torch.device = "cpu"):
        directory = Path(directory)
        payload = torch.load(directory / "model.pt", map_location="cpu", weights_only=True)
        config = payload["config"]
        model = cls(config)
        missing, unexpected = model.load_state_dict(payload["state_dict"], strict=False)
        if missing:
            raise ValueError(f"Native MiniLM checkpoint missing model parameters: {missing[:8]}")
        # Pooler/task-head weights from upstream BERT checkpoints are intentionally ignored.
        model.to(device).eval()
        tokenizer_manifest = json.loads((directory / "native_encoder_manifest.json").read_text(encoding="utf-8"))
        tokenizer_type = tokenizer_manifest.get("tokenizer_type", "wordpiece")
        if tokenizer_type == "sentencepiece":
            tokenizer = SentencePieceTokenizer(directory / "sentencepiece.bpe.model", max_length=model.max_length)
        else:
            tokenizer = WordPieceTokenizer(directory / "vocab.txt", max_length=model.max_length)
        return model, tokenizer


class SentencePieceTokenizer:
    """Inference tokenizer for multilingual E5/XLM-R vocabularies.

    Uses the standalone SentencePiece package, not Hugging Face Transformers or
    SentenceTransformers. XLM-R adds <s> and </s>; padding uses the tokenizer's
    own pad id.
    """
    def __init__(self, model_path: str | Path, max_length: int = 256):
        try:
            import sentencepiece as spm
        except ImportError as exc:
            raise RuntimeError("Install sentencepiece to use this native multilingual encoder") from exc
        self.processor = spm.SentencePieceProcessor(model_file=str(model_path))
        self.max_length = max(4, int(max_length))
        self.pad_id = int(self.processor.pad_id())
        self.unk_id = int(self.processor.unk_id())
        self.cls_id = int(self.processor.bos_id())
        self.sep_id = int(self.processor.eos_id())
        if min(self.pad_id, self.unk_id, self.cls_id, self.sep_id) < 0:
            raise ValueError("SentencePiece model must define pad/unk/bos/eos token IDs")

    def encode_one(self, text: str) -> list[int]:
        pieces = self.processor.encode(str(text), out_type=int)
        return [self.cls_id, *pieces[: self.max_length - 2], self.sep_id]

    def batch(self, texts: list[str], device: str | torch.device = "cpu"):
        encoded = [self.encode_one(text) for text in texts]
        length = min(self.max_length, max((len(row) for row in encoded), default=2))
        input_ids = torch.full((len(encoded), length), self.pad_id, dtype=torch.long)
        mask = torch.zeros((len(encoded), length), dtype=torch.long)
        for index, row in enumerate(encoded):
            row = row[:length]
            input_ids[index, :len(row)] = torch.tensor(row, dtype=torch.long)
            mask[index, :len(row)] = 1
        return input_ids.to(device), mask.to(device)


class WordPieceTokenizer:
    """Inference-only uncased WordPiece tokenizer for a BERT vocab.txt."""
    def __init__(self, vocab_path: str | Path, max_length: int = 256, lower_case: bool = True):
        self.vocab = Path(vocab_path).read_text(encoding="utf-8").splitlines()
        self.stoi = {token: index for index, token in enumerate(self.vocab)}
        self.pad_id = self.stoi.get("[PAD]", 0)
        self.unk_id = self.stoi.get("[UNK]", 100)
        self.cls_id = self.stoi.get("[CLS]", 101)
        self.sep_id = self.stoi.get("[SEP]", 102)
        self.max_length = max(4, int(max_length))
        self.lower_case = lower_case

    @staticmethod
    def _is_punctuation(char: str) -> bool:
        category = unicodedata.category(char)
        return category.startswith("P") or category.startswith("S")

    def basic_tokens(self, text: str) -> list[str]:
        text = unicodedata.normalize("NFKD", str(text))
        output: list[str] = []
        current: list[str] = []
        for char in text:
            category = unicodedata.category(char)
            if category in {"Cc", "Cf", "Cs", "Co", "Cn"}:
                continue
            if self.lower_case:
                if category == "Mn":
                    continue
                char = char.lower()
            if char.isspace():
                if current:
                    output.append("".join(current)); current = []
            elif self._is_punctuation(char):
                if current:
                    output.append("".join(current)); current = []
                output.append(char)
            else:
                current.append(char)
        if current:
            output.append("".join(current))
        return output

    def wordpiece(self, token: str) -> list[str]:
        if len(token) > 100:
            return ["[UNK]"]
        start, pieces = 0, []
        while start < len(token):
            end, match = len(token), None
            while start < end:
                piece = token[start:end] if start == 0 else "##" + token[start:end]
                if piece in self.stoi:
                    match = piece; break
                end -= 1
            if match is None:
                return ["[UNK]"]
            pieces.append(match)
            start = end
        return pieces

    def encode_one(self, text: str) -> list[int]:
        pieces = ["[CLS]"]
        for token in self.basic_tokens(text):
            pieces.extend(self.wordpiece(token))
        pieces = pieces[:self.max_length - 1] + ["[SEP]"]
        return [self.stoi.get(piece, self.unk_id) for piece in pieces]

    def batch(self, texts: list[str], device: str | torch.device = "cpu"):
        encoded = [self.encode_one(text) for text in texts]
        length = max((len(row) for row in encoded), default=2)
        length = min(length, self.max_length)
        input_ids = torch.full((len(encoded), length), self.pad_id, dtype=torch.long)
        mask = torch.zeros((len(encoded), length), dtype=torch.long)
        for i, row in enumerate(encoded):
            row = row[:length]
            input_ids[i, :len(row)] = torch.tensor(row, dtype=torch.long)
            mask[i, :len(row)] = 1
        return input_ids.to(device), mask.to(device)


def encode_texts(model: NativeMiniLMEncoder, tokenizer: WordPieceTokenizer | SentencePieceTokenizer,
                 texts: list[str], batch_size: int = 64, device: str | torch.device = "cpu",
                 text_prefix: str = "") -> torch.Tensor:
    """Batched native inference; returns L2-normalized embeddings on CPU."""
    outputs = []
    model = model.to(device).eval()
    if text_prefix:
        texts = [text_prefix + str(text) for text in texts]
    with torch.inference_mode():
        for offset in range(0, len(texts), max(1, batch_size)):
            ids, mask = tokenizer.batch(texts[offset:offset + batch_size], device)
            if torch.device(device).type == "cuda":
                with torch.autocast(device_type="cuda", dtype=torch.float16):
                    encoded = model(ids, mask)
            else:
                encoded = model(ids, mask)
            outputs.append(encoded.float().cpu())
    if not outputs:
        return torch.empty((0, int(model.config["hidden_size"])), dtype=torch.float32)
    return torch.cat(outputs, dim=0)
