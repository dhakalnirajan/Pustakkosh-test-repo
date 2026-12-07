#!/usr/bin/env bash
set -euo pipefail

: "${MODEL_RELEASE_ID:?Set a unique MODEL_RELEASE_ID for every training run}"
: "${CATALOG_PATH:=/workspace/data/catalog.csv}"
: "${INTERACTIONS_PATH:=/workspace/data/interactions.csv}"
: "${MODEL_ROOT:=/workspace/models}"

if [[ ! "$MODEL_RELEASE_ID" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$ ]]; then
  echo "MODEL_RELEASE_ID may contain only letters, numbers, dot, underscore, and hyphen." >&2
  exit 64
fi
[[ -f "$CATALOG_PATH" ]] || { echo "Catalog file not found: $CATALOG_PATH" >&2; exit 66; }
[[ -f "$INTERACTIONS_PATH" ]] || { echo "Interactions file not found: $INTERACTIONS_PATH" >&2; exit 66; }
release_dir="$MODEL_ROOT/releases/$MODEL_RELEASE_ID"
[[ ! -e "$release_dir" ]] || { echo "Release already exists; choose a new immutable ID: $release_dir" >&2; exit 73; }
mkdir -p "$release_dir"

python /workspace/ml/scripts/train_all.py \
  --catalog "$CATALOG_PATH" \
  --interactions "$INTERACTIONS_PATH" \
  --output "$release_dir"

python /opt/pustakosh/package-model-release.py \
  --release-dir "$release_dir" \
  --release-id "$MODEL_RELEASE_ID" \
  --catalog "$CATALOG_PATH" \
  --interactions "$INTERACTIONS_PATH"
