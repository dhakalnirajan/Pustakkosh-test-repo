#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 MODEL_ROOT RELEASE_ID" >&2
  exit 64
fi
model_root=$(cd "$1" && pwd)
release_id=$2
if [[ ! "$release_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$ ]]; then
  echo "Invalid release ID." >&2
  exit 64
fi
release_dir="$model_root/releases/$release_id"
manifest="$release_dir/manifest.json"
content="$release_dir/content"
for required in work_tfidf.npz tfidf_vectorizer.joblib metadata.json; do
  [[ -s "$content/$required" ]] || { echo "Required content artifact missing: $content/$required" >&2; exit 66; }
done
[[ -s "$manifest" ]] || { echo "Release manifest missing: $manifest" >&2; exit 66; }
python - "$release_dir" "$manifest" <<'PY'
import hashlib, json, pathlib, sys
root=pathlib.Path(sys.argv[1]).resolve(); manifest=json.loads(pathlib.Path(sys.argv[2]).read_text())
if manifest.get("release_id") != root.name:
    raise SystemExit("Release ID in manifest does not match selected release directory")
listed={item.get("path") for item in manifest.get("artifacts", [])}
required={"content/work_tfidf.npz", "content/tfidf_vectorizer.joblib", "content/metadata.json"}
if not required.issubset(listed):
    raise SystemExit("Manifest does not checksum all required online content artifacts")
for item in manifest.get("artifacts", []):
    path=(root/item["path"]).resolve()
    if not path.is_relative_to(root): raise SystemExit(f"Unsafe artifact path: {item['path']}")
    if not path.is_file(): raise SystemExit(f"Missing artifact: {path}")
    digest=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""): digest.update(chunk)
    if digest.hexdigest() != item["sha256"]: raise SystemExit(f"Checksum mismatch: {path}")
print(f"Verified {len(manifest.get('artifacts', []))} artifact checksums")
PY

# API reads MODEL_DIR/content. Replace the symlink atomically on the same filesystem.
if [[ -e "$model_root/content" && ! -L "$model_root/content" ]]; then
  echo "$model_root/content exists and is not a symlink; move it aside manually before promotion." >&2
  exit 73
fi
tmp_link="$model_root/.content.next.$$"
ln -s "releases/$release_id/content" "$tmp_link"
mv -Tf "$tmp_link" "$model_root/content"
echo "Promoted $release_id. Restart/roll the API only after verifying the new artifact in staging."
