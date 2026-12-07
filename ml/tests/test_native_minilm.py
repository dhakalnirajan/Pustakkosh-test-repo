import json
from pathlib import Path

import torch

from pustakosh_ml.models.native_minilm import (
    NativeMiniLMEncoder,
    SentencePieceTokenizer,
    encode_texts,
)


def test_native_multilingual_sentencepiece_encoder_roundtrip(tmp_path):
    import sentencepiece as spm

    corpus = [
        "book recommendation science fiction mystery", "किताब सिफारिश नेपाली साहित्य",
        "पुस्तक अनुशंसा हिंदी साहित्य", "novel author genre metadata", "कथा र उपन्यास",
    ] * 20
    model_prefix = str(tmp_path / "tiny-spm")
    spm.SentencePieceTrainer.train(
        sentence_iterator=iter(corpus), model_prefix=model_prefix, vocab_size=48,
        model_type="unigram", character_coverage=1.0, hard_vocab_limit=False,
        pad_id=1, unk_id=3, bos_id=0, eos_id=2,
        minloglevel=2,
    )
    sp_path = tmp_path / "tiny-spm.model"
    tokenizer = SentencePieceTokenizer(sp_path, max_length=24)
    config = {
        "vocab_size": tokenizer.processor.get_piece_size(),
        "hidden_size": 16,
        "num_attention_heads": 4,
        "num_hidden_layers": 1,
        "intermediate_size": 32,
        "max_position_embeddings": 24,
        "type_vocab_size": 2,
        "layer_norm_eps": 1e-12,
        "hidden_dropout_prob": 0.0,
        "attention_probs_dropout_prob": 0.0,
    }
    model = NativeMiniLMEncoder(config).eval()
    release = tmp_path / "encoder"
    release.mkdir()
    torch.save({"config": config, "state_dict": model.state_dict()}, release / "model.pt")
    (release / "sentencepiece.bpe.model").write_bytes(sp_path.read_bytes())
    (release / "native_encoder_manifest.json").write_text(json.dumps({"tokenizer_type": "sentencepiece"}))

    loaded, loaded_tokenizer = NativeMiniLMEncoder.from_release(release, "cpu")
    vectors = encode_texts(
        loaded, loaded_tokenizer,
        ["passage: विज्ञान कथा र पुस्तक", "passage: किताब और कहानी"],
        batch_size=2, device="cpu",
    )
    assert vectors.shape == (2, 16)
    assert torch.isfinite(vectors).all()
    assert torch.allclose(vectors.norm(dim=1), torch.ones(2), atol=1e-5)


def test_sentencepiece_tokenizer_applies_padding_mask(tmp_path):
    import sentencepiece as spm

    corpus = ["hello world", "नेपाली किताब", "हिंदी कहानी"] * 30
    prefix = str(tmp_path / "spm")
    spm.SentencePieceTrainer.train(
        sentence_iterator=iter(corpus), model_prefix=prefix, vocab_size=40,
        model_type="unigram", hard_vocab_limit=False, character_coverage=1.0,
        pad_id=1, unk_id=3, bos_id=0, eos_id=2, minloglevel=2,
    )
    tokenizer = SentencePieceTokenizer(tmp_path / "spm.model", max_length=20)
    ids, mask = tokenizer.batch(["नेपाली किताब", "hello"], "cpu")
    assert ids.shape == mask.shape
    assert set(mask[0].tolist()).issubset({0, 1})
    assert mask.sum(dim=1).tolist()[0] >= mask.sum(dim=1).tolist()[1]
