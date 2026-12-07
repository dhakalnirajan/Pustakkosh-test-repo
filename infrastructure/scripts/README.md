# Operational scripts

- `check-gpu.py`: verifies PyTorch CUDA visibility and launches a CUDA matrix-multiply kernel.
- `run-training-release.sh`: runs the repository's existing training orchestrator into a new immutable release directory and writes a SHA-256 manifest. It does not change model code.
- `package-model-release.py`: creates the release manifest with artifact sizes/checksums and optional source-data checksums.
- `promote-model-release.sh`: verifies the manifest and TF-IDF serving artifacts, then atomically switches `MODEL_ROOT/content` to the selected release's `content/` directory. This is the path consumed by the current API recommender.
- `backup-postgres.sh`: creates a permission-restricted PostgreSQL custom-format backup from the Compose database.
- `restore-postgres.sh`: destructive restore helper; requires `RESTORE_CONFIRM=YES` and stops API/proxy first.

The backup helper creates a local backup only. Copy backups to encrypted, access-controlled off-site storage and test restore. Kubernetes production databases should use provider-managed backups/PITR and provider-specific restore procedures.
