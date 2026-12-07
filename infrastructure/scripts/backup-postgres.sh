#!/usr/bin/env bash
set -euo pipefail

backup_dir=${BACKUP_DIR:-./backups}
keep_days=${BACKUP_KEEP_DAYS:-14}
mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
umask 077
stamp=$(date -u +%Y%m%dT%H%M%SZ)
file="$backup_dir/pustakosh-$stamp.dump"
tmp="$file.partial"
cleanup() { rm -f "$tmp"; }
trap cleanup EXIT

docker compose exec -T db pg_dump -U pustakosh -d pustakosh -Fc > "$tmp"
test -s "$tmp"
mv "$tmp" "$file"
chmod 600 "$file"
sha256sum "$file" > "$file.sha256"
chmod 600 "$file.sha256"
find "$backup_dir" -type f -name 'pustakosh-*.dump' -mtime "+$keep_days" -delete
find "$backup_dir" -type f -name 'pustakosh-*.dump.sha256' -mtime "+$keep_days" -delete
trap - EXIT
echo "Backup created: $file"
echo "Copy it to encrypted off-site storage and test restoration regularly."
