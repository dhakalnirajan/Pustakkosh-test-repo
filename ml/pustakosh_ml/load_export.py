"""Load and validate one immutable tenant-pseudonymized export for experiments."""
from __future__ import annotations
import argparse, hashlib, json, re
from pathlib import Path
import pandas as pd

EXPECTED_CATALOG = {"tenant_id", "work_id", "title", "description", "language", "subjects", "cover_url", "authors"}
EXPECTED_INTERACTIONS = {"tenant_id", "user_id", "work_id", "event_type", "dwell_seconds", "rating_value", "timestamp"}
PSEUDO = re.compile(r"^(tenant|user|work)_[0-9a-f]{24}$")

def sha256(path: Path) -> str:
    digest=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): digest.update(chunk)
    return digest.hexdigest()

def load_export(path: str | Path):
    root=Path(path).resolve()
    if root.is_symlink(): root=root.resolve()
    manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8"))
    if (manifest.get("schema_version") != 3 or manifest.get("tenant_id_redacted") is not True
            or manifest.get("metadata_training_authorized") is not True
            or "training_allowed=true" not in str(manifest.get("metadata_training_permission", ""))):
        raise ValueError("Unsupported export manifest, unapproved metadata, or raw tenant identifier detected")
    catalog_path=root/"catalog.csv"; events_path=root/"interactions.csv"
    if sha256(catalog_path) != manifest["catalog_sha256"] or sha256(events_path) != manifest["interactions_sha256"]:
        raise ValueError("Dataset checksum mismatch; export may have been modified")
    catalog=pd.read_csv(catalog_path,dtype={"tenant_id":"string","work_id":"string"}).fillna("")
    events=pd.read_csv(events_path,dtype={"tenant_id":"string","user_id":"string","work_id":"string"}).fillna("")
    if not EXPECTED_CATALOG.issubset(catalog.columns) or not EXPECTED_INTERACTIONS.issubset(events.columns):
        raise ValueError("Dataset columns do not match the declared schema")
    tenant_pseudo=manifest["tenant_pseudonym"]
    if set(catalog.tenant_id.astype(str).unique()) - {tenant_pseudo}:
        raise ValueError("Catalog contains more than one pseudonymized tenant")
    if len(events) and set(events.tenant_id.astype(str).unique()) - {tenant_pseudo}:
        raise ValueError("Interactions contain more than one pseudonymized tenant")
    for col, kind in (("tenant_id","tenant"),("work_id","work")):
        if not catalog[col].astype(str).map(lambda v: bool(PSEUDO.match(v)) and v.startswith(kind+"_")).all():
            raise ValueError(f"Catalog {col} contains a non-pseudonymized identifier")
    for col, kind in (("tenant_id","tenant"),("user_id","user"),("work_id","work")):
        if len(events) and not events[col].astype(str).map(lambda v: bool(PSEUDO.match(v)) and v.startswith(kind+"_")).all():
            raise ValueError(f"Interactions {col} contains a non-pseudonymized identifier")
    catalog["work_id"] = catalog.work_id.astype(str)
    events["timestamp"] = pd.to_datetime(events.timestamp, utc=True, errors="coerce")
    events = events.dropna(subset=["timestamp"])
    return catalog, events, manifest

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path",required=True,help="Version directory or tenant latest symlink")
    args=parser.parse_args()
    catalog,events,manifest=load_export(args.path)
    print(json.dumps({"version":manifest["version"],"tenant":manifest["tenant_pseudonym"],"catalog_rows":len(catalog),"interaction_rows":len(events),"book_files_included":False},indent=2))
