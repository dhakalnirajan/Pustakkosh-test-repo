#!/usr/bin/env python3
"""Verify and promote an immutable Colab model release into a tenant-specific model pool.

Usage: python scripts/promote_tenant_model_release.py --release-dir /path/to/release \
       --tenant-pseudonym tenant_<24 hex> --model-root models
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, tempfile
from pathlib import Path

PSEUDO = re.compile(r"^tenant_[0-9a-f]{24}$")
RELEASE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$")

def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda:f.read(1024*1024),b""): h.update(block)
    return h.hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release-dir",required=True,type=Path)
    p.add_argument("--tenant-pseudonym",required=True)
    p.add_argument("--model-root",default="models",type=Path)
    p.add_argument("--allow-synthetic",action="store_true",
                   help="allow synthetic-interaction artifacts for isolated development only; never use in production")
    a=p.parse_args()
    if not PSEUDO.fullmatch(a.tenant_pseudonym): p.error("invalid tenant pseudonym")
    src=a.release_dir.resolve(); manifest_path=src/"manifest.json"
    if not manifest_path.is_file(): p.error("release manifest missing")
    manifest=json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("synthetic_interactions", False) and not a.allow_synthetic:
        p.error("release was trained with synthetic interactions; production promotion is blocked (use --allow-synthetic only for isolated development)")
    if manifest.get("tenant_pseudonym") != a.tenant_pseudonym:
        p.error("manifest tenant_pseudonym does not match requested tenant; cross-tenant promotion refused")
    release_id=str(manifest.get("release_id",src.name))
    if not RELEASE_ID.fullmatch(release_id): p.error("invalid release_id in manifest")
    files=manifest.get("files") or manifest.get("artifacts") or []
    if not files: p.error("manifest has no checksum entries")
    for item in files:
        rel=Path(str(item.get("path","")))
        candidate=(src/rel).resolve()
        if rel.is_absolute() or not candidate.is_relative_to(src): p.error(f"unsafe artifact path: {rel}")
        if not candidate.is_file(): p.error(f"missing artifact: {rel}")
        expected=item.get("sha256")
        if not expected or sha256(candidate)!=expected: p.error(f"checksum mismatch: {rel}")
    required=["item_ids.json","item_embeddings.npy","popularity.json","manifest.json"]
    missing=[x for x in required if not (src/x).is_file()]
    if missing: p.error("required inference artifacts missing: "+", ".join(missing))
    root=a.model_root.resolve(); tenant_root=root/"tenants"/a.tenant_pseudonym
    releases=tenant_root/"releases"; final=releases/release_id
    releases.mkdir(parents=True,exist_ok=True)
    if final.exists(): p.error(f"immutable release already exists: {final}")
    stage=releases/("."+release_id+".staging")
    if stage.exists(): shutil.rmtree(stage)
    shutil.copytree(src,stage,symlinks=False)
    os.replace(stage,final)
    current=tenant_root/"current";tmp=tenant_root/(".current."+str(os.getpid()))
    tmp.symlink_to(Path("releases")/release_id,target_is_directory=True)
    if current.exists() and not current.is_symlink(): p.error("current exists and is not a symlink; refusing replacement")
    os.replace(tmp,current)
    print(json.dumps({"tenant_pseudonym":a.tenant_pseudonym,"release_id":release_id,"promoted_path":str(final),"current":str(current),"verified_files":len(files)},indent=2))
if __name__=="__main__": main()
