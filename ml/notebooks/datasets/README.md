# Notebook dataset workspace

This is the default destination for local immutable exports created by `scripts/export_training_data.py`.

- The export writes `tenant_<HMAC pseudonym>/<UTC version>/catalog.csv`, `interactions.csv`, and `manifest.json`.
- `tenant_<pseudonym>/latest` is an atomic symlink to the latest immutable version.
- Small manifest copies are written under `manifests/` and can be committed to Git.
- Raw CSV exports and all dataset files are ignored by `.gitignore`; do not commit behavioral data.
- The Colab upload notebook accepts the zipped version folder. The Live DB notebook uses tenant-scoped PostgreSQL `COPY` queries and pseudonymizes before persistent writes.

No real tenant data is prepopulated here. Seed an isolated tenant in your database and run the export command to create it.
