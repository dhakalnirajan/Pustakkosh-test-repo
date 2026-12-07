#!/usr/bin/env python3
"""Load a validated metadata-embedding release into PostgreSQL/pgvector.

The input release must contain item_embeddings.npy, item_ids.json and
metadata_embeddings_manifest.json. IDs must be numeric work IDs in the target
tenant; no user-level or cross-tenant embedding data is accepted.
"""
from __future__ import annotations
import argparse, hashlib, json, os
from pathlib import Path
import numpy as np
from sqlalchemy import create_engine, text


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--release-dir', required=True)
    ap.add_argument('--database-url', default=os.getenv('DATABASE_URL'))
    ap.add_argument('--tenant-id', type=int, required=True)
    ap.add_argument('--model-id', default='pustakosh-metadata-encoder-v1')
    ap.add_argument('--batch-size', type=int, default=500)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args()
    if not args.database_url:
        ap.error('Set DATABASE_URL or pass --database-url')
    root = Path(args.release_dir)
    matrix_path, ids_path, manifest_path = (root/'item_embeddings.npy', root/'item_ids.json', root/'metadata_embeddings_manifest.json')
    if not all(p.is_file() for p in (matrix_path, ids_path, manifest_path)):
        ap.error('Release is missing item_embeddings.npy, item_ids.json or metadata_embeddings_manifest.json')
    matrix = np.load(matrix_path, mmap_mode='r', allow_pickle=False)
    ids = json.loads(ids_path.read_text(encoding='utf-8'))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if matrix.ndim != 2 or matrix.shape[0] != len(ids) or matrix.shape[1] != int(manifest.get('dimension', -1)):
        ap.error('Embedding matrix, ID list and manifest dimensions do not agree')
    for start in range(0, matrix.shape[0], args.batch_size):
        if not np.isfinite(matrix[start:start + args.batch_size]).all():
            ap.error('Embedding matrix contains NaN or infinite values')
    if matrix.shape[1] not in (384, 768):
        ap.error('No HNSW expression index is provisioned for this dimension; add and benchmark an index first')
    try:
        work_ids = [int(x) for x in ids]
    except (TypeError, ValueError):
        ap.error('item_ids.json must contain numeric tenant-local work IDs; pseudonymous export IDs cannot be loaded directly')
    if len(set(work_ids)) != len(work_ids):
        ap.error('Duplicate work IDs in embedding release')
    digest = hashlib.sha256()
    with matrix_path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    sha = digest.hexdigest()
    print(json.dumps({'rows': len(work_ids), 'dimension': matrix.shape[1], 'tenant_id': args.tenant_id,
                      'model_id': args.model_id, 'matrix_sha256': sha, 'dry_run': args.dry_run}, indent=2))
    if args.dry_run:
        return
    engine = create_engine(args.database_url, pool_pre_ping=True)
    with engine.begin() as conn:
        if conn.dialect.name != 'postgresql':
            raise RuntimeError('pgvector embedding load requires PostgreSQL')
        conn.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        # Validate every ID is a work belonging to the requested tenant before writing.
        valid = set(conn.execute(text('SELECT id FROM works WHERE tenant_id=:tenant AND id = ANY(:ids)'),
                                 {'tenant': args.tenant_id, 'ids': work_ids}).scalars())
        missing = sorted(set(work_ids) - valid)
        if missing:
            raise RuntimeError(f'{len(missing)} work IDs are absent from tenant {args.tenant_id}; first missing IDs: {missing[:10]}')
        for start in range(0, len(work_ids), args.batch_size):
            batch = []
            for idx in range(start, min(start + args.batch_size, len(work_ids))):
                vector = np.asarray(matrix[idx], dtype=np.float32)
                norm = float(np.linalg.norm(vector))
                if norm <= 1e-12:
                    raise RuntimeError(f'Zero vector at row {idx}')
                vector = vector / norm
                vector_text = '[' + ','.join(f'{float(v):.8g}' for v in vector) + ']'
                batch.append({'tenant': args.tenant_id, 'work': work_ids[idx], 'model': args.model_id,
                              'dim': int(matrix.shape[1]), 'embedding': vector_text,
                              'text_hash': hashlib.sha256(f'{args.model_id}:{work_ids[idx]}:{sha}'.encode()).hexdigest()})
            conn.execute(text('''INSERT INTO book_embeddings
                (tenant_id, work_id, model_id, dimension, embedding, text_hash, normalized, created_at, updated_at)
                VALUES (:tenant, :work, :model, :dim, CAST(:embedding AS vector), :text_hash, TRUE, NOW(), NOW())
                ON CONFLICT (tenant_id, work_id, model_id) DO UPDATE SET
                dimension=EXCLUDED.dimension, embedding=EXCLUDED.embedding,
                text_hash=EXCLUDED.text_hash, normalized=TRUE, updated_at=NOW()'''), batch)
    print('Embedding rows committed. Verify index usage and ANN recall before routing production traffic.')

if __name__ == '__main__':
    main()
