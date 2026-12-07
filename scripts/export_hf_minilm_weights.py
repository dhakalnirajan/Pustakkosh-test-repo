#!/usr/bin/env python3
"""Export a Hugging Face BERT-family embedding checkpoint to native PyTorch.

Hugging Face Hub is used only to download files. Serving uses our own PyTorch
encoder plus WordPiece or standalone SentencePiece tokenization.
"""
from __future__ import annotations
import argparse, json, shutil, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import torch
from huggingface_hub import snapshot_download
from safetensors.torch import load_file
from ml.pustakosh_ml.models.native_minilm import NativeMiniLMEncoder


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model-id', default='intfloat/multilingual-e5-small')
    ap.add_argument('--revision', default='main')
    ap.add_argument('--output', default='models/pretrained/multilingual-e5-small-native')
    args = ap.parse_args()
    snapshot = Path(snapshot_download(repo_id=args.model_id, revision=args.revision,
        allow_patterns=['config.json', 'model.safetensors', 'pytorch_model.bin', 'vocab.txt', '*.model']))
    config = json.loads((snapshot / 'config.json').read_text(encoding='utf-8'))
    if config.get('model_type') != 'bert':
        raise SystemExit(f"Only BERT-compatible HF encoder checkpoints are supported; got {config.get('model_type')!r}")
    weight_path = snapshot / 'model.safetensors'
    if weight_path.exists():
        state = load_file(str(weight_path), device='cpu')
    elif (snapshot / 'pytorch_model.bin').exists():
        state = torch.load(snapshot / 'pytorch_model.bin', map_location='cpu', weights_only=True)
    else:
        raise SystemExit('No model.safetensors or pytorch_model.bin found in model snapshot')
    normalized = {}
    for key, value in state.items():
        name = key
        for prefix in ('bert.', 'auto_model.', '0.auto_model.'):
            if name.startswith(prefix):
                name = name[len(prefix):]
        if name.startswith(('embeddings.', 'encoder.layer.')):
            normalized[name] = value
    model = NativeMiniLMEncoder(config)
    expected = set(model.state_dict())
    provided = set(normalized)
    missing = sorted(expected - provided)
    if missing:
        raise SystemExit(f'Checkpoint is not compatible with the native BERT encoder; missing {missing[:12]}')
    model.load_state_dict({k: v for k, v in normalized.items() if k in expected}, strict=True)
    out = Path(args.output); out.mkdir(parents=True, exist_ok=True)
    torch.save({'config': config, 'state_dict': model.state_dict(), 'source_model': args.model_id,
                'source_revision': args.revision}, out / 'model.pt')
    sentencepiece_model = next(iter(snapshot.glob('*.model')), None)
    if sentencepiece_model is not None:
        tokenizer_type = 'sentencepiece'
        shutil.copy2(sentencepiece_model, out / 'sentencepiece.bpe.model')
    else:
        vocab = snapshot / 'vocab.txt'
        if not vocab.exists():
            raise SystemExit('Checkpoint must contain a SentencePiece .model or BERT vocab.txt')
        tokenizer_type = 'wordpiece'
        shutil.copy2(vocab, out / 'vocab.txt')
    manifest = {
        'architecture': 'native-bert-sdpa-mean-pooling', 'source_model': args.model_id,
        'source_revision': args.revision, 'tokenizer_type': tokenizer_type,
        'inference_dependencies': ['PyTorch'] + (['sentencepiece'] if tokenizer_type == 'sentencepiece' else []),
        'build_dependencies': ['huggingface_hub', 'safetensors'],
        'transformers_required_at_inference': False, 'sentence_transformers_required_at_inference': False,
        'embedding_dimension': int(config['hidden_size']),
        'max_sequence_length': int(config.get('max_position_embeddings', 512)),
        'passage_prefix': 'passage: ' if 'e5' in args.model_id.lower() else '',
        'query_prefix': 'query: ' if 'e5' in args.model_id.lower() else '',
    }
    (out / 'native_encoder_manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({'output': str(out), 'tokenizer_type': tokenizer_type,
        'embedding_dimension': manifest['embedding_dimension'], 'missing_weights': 0}, indent=2))

if __name__ == '__main__': main()
