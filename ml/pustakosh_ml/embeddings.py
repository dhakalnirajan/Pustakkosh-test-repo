"""Custom MiniLM metadata embedding helpers (PyTorch-only at inference time)."""
from pathlib import Path
import torch
from .models.native_minilm import NativeMiniLMEncoder, encode_texts as _encode

def encode_texts(texts, model_dir="models/pretrained/multilingual-e5-small-native", batch_size=64, device="auto"):
    selected = ("cuda" if torch.cuda.is_available() else "cpu") if device == "auto" else device
    if selected == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA requested but not available")
    model, tokenizer = NativeMiniLMEncoder.from_release(Path(model_dir), selected)
    return _encode(model, tokenizer, list(texts), batch_size=batch_size, device=selected).numpy()
