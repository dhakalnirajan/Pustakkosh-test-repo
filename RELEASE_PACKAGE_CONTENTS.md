# Pustakosh full source package

This archive contains the complete Pustakosh project source tree available for this handoff, not a patch or a set of changed files.

Included:
- FastAPI backend, SQLAlchemy models, Alembic migrations, API routes, authentication/session code, tenant-aware services, and backend tests.
- React/TypeScript/Vite frontend source, components, styles, and frontend tests/configuration.
- Recommendation and ML source, including RBM, collaborative/content/sequence/attention/transformer model code, training scripts, inference runtime, tests, and Colab notebooks.
- Metadata source adapters/importers, dataset/source registry, seed data, export/load utilities, and rights/configuration examples.
- Docker Compose and Dockerfiles, Nginx/HAProxy, Kubernetes manifests, systemd examples, operational scripts, and project documentation.

Not bundled:
- Secrets, `.env` files, private credentials, virtual environments, `node_modules`, build caches, and generated runtime data.
- Downloaded third-party datasets, book files, user data, and trained model checkpoints/weights. These must be obtained/generated under the relevant source licences and configured storage policies.

Verification recorded in `BUILD_STATUS.md` is the verification actually performed. It does not imply that unavailable external services, a live PostgreSQL/pgvector instance, Docker/Kubernetes, frontend dependency installation/build, or a physical NVIDIA GPU were tested. Consult `docs/RELEASE_CHECKLIST.md` before production deployment.
