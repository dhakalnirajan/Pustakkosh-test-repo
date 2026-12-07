#!/usr/bin/env python3
"""Build item_embeddings.npy with Pustakosh's native pretrained MiniLM inference."""
from __future__ import annotations
import argparse, json, shutil, sys
from pathlib import Path
import numpy as np
import pandas as pd
import torch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'ml'))
from pustakosh_ml.models.native_minilm import NativeMiniLMEncoder, encode_texts


def row_text(row):
    def val(key):
        item=row.get(key,'')
        if isinstance(item,list): return ' '.join(map(str,item))
        if isinstance(item,str) and item.startswith('['):
            try: return ' '.join(map(str,json.loads(item)))
            except Exception: pass
        return str(item or '')
    return ' [SEP] '.join(x for x in [val('title'),val('authors'),val('subjects'),val('description')] if x.strip())[:6000]

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--catalog-csv',required=True)
    ap.add_argument('--encoder-dir',default='models/pretrained/multilingual-e5-small-native')
    ap.add_argument('--output-dir',required=True,help='Tenant-specific immutable model release directory')
    ap.add_argument('--batch-size',type=int,default=64)
    ap.add_argument('--device',choices=['auto','cpu','cuda'],default='auto')
    args=ap.parse_args()
    frame=pd.read_csv(args.catalog_csv).fillna('')
    if not {'work_id','title'}.issubset(frame.columns): raise SystemExit('catalog CSV requires work_id and title')
    device=args.device
    if device=='auto': device='cuda' if torch.cuda.is_available() else 'cpu'
    if device=='cuda' and not torch.cuda.is_available(): raise SystemExit('CUDA requested but torch.cuda.is_available() is false')
    model,tokenizer=NativeMiniLMEncoder.from_release(args.encoder_dir,device)
    texts=[row_text(row) for row in frame.to_dict(orient='records')]
    encoder_manifest=json.loads((Path(args.encoder_dir)/'native_encoder_manifest.json').read_text(encoding='utf-8'))
    passage_prefix=encoder_manifest.get('passage_prefix','')
    matrix=encode_texts(model,tokenizer,texts,batch_size=args.batch_size,device=device,text_prefix=passage_prefix).numpy().astype(np.float32)
    ids=frame.work_id.astype(str).tolist()
    out=Path(args.output_dir);out.mkdir(parents=True,exist_ok=True)
    np.save(out/'item_embeddings.npy',matrix,allow_pickle=False)
    (out/'item_ids.json').write_text(json.dumps(ids,ensure_ascii=False),encoding='utf-8')
    encoder_out=out/'metadata_encoder';encoder_out.mkdir(exist_ok=True)
    for filename in ('model.pt','vocab.txt','sentencepiece.bpe.model','native_encoder_manifest.json'):
        source=Path(args.encoder_dir)/filename
        if source.is_file(): shutil.copy2(source,encoder_out/filename)
    result={'rows':len(ids),'dimension':int(matrix.shape[1]),'device':device,'encoder':encoder_manifest.get('source_model'), 'tokenizer_type':encoder_manifest.get('tokenizer_type'), 'output':str(out)}
    (out/'metadata_embeddings_manifest.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))
if __name__=='__main__': main()
