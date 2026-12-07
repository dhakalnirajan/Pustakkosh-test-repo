# Kubernetes deployment guide

These manifests are production-oriented templates, not a turnkey managed cloud environment. They assume Kubernetes, a container registry, ingress controller, certificate management, managed PostgreSQL and Redis, external secrets, a storage/artifact strategy, and (for GPU inference) NVIDIA GPU Operator or device plugin. The manifests have not been applied to a live cluster in this build environment.

## Deployment topology

- `base`: stateless API replicas, static web container, Services, Ingress, HPA, PodDisruptionBudget and NetworkPolicy.
- `migration-job.yaml`: one-off Alembic upgrade to the current head (currently includes tenant-scoped recommendation impressions). Run once before rolling API replicas.
- `gpu-inference`: private internal model service with one GPU per replica and a ClusterIP Service. API connects through `MODEL_INFERENCE_URL` from an internal ConfigMap overlay. No public Ingress is created for the model server.
- `worker-deployment.example.yaml`: optional SQS/S3 metadata CSV import worker.
- `outbox-dispatcher-deployment.example.yaml`: one explicit tenant-scoped dispatcher deployment (copy/rename one per tenant). It requires a ServiceAccount bound to a narrow cloud IAM role (IRSA/workload identity) and the exact queue/bucket secrets.
- `gpu-training-job.yaml`: legacy script-driven experimentation template. It is **not** the canonical model-training path and its legacy artifact layout is not compatible with tenant-bound releases. Use the self-contained Colab notebooks in `ml/notebooks/` to build deployable tenant releases. Do not apply the legacy training Job to produce production artifacts.

## Build and publish images

Build from the project root and push immutable version tags. The API Dockerfile expects backend context; the worker GPU/ML images use the repository root as context.

```bash
docker build -t ghcr.io/your-org/pustakosh-api:VERSION ./backend
docker build -t ghcr.io/your-org/pustakosh-web:VERSION ./frontend
docker build -f infrastructure/docker/Dockerfile.gpu -t ghcr.io/your-org/pustakosh-ml:VERSION .
docker build -f infrastructure/docker/Dockerfile.worker -t ghcr.io/your-org/pustakosh-worker:VERSION .
```

Replace the `your-org` references and `REPLACE_ME` tags in all manifests. Configure image-pull credentials for private registries. Scan, sign and publish an SBOM for every image.

## Prerequisites and secrets

1. Install NVIDIA GPU Operator/device plugin when using GPU inference and verify `nvidia.com/gpu` allocatable resources on selected nodes.
2. Install NGINX Ingress Controller and cert-manager, or provision a TLS secret using a trusted workflow.
3. Provision managed PostgreSQL with TLS, restricted network access, automated backups and PITR. Provision managed Redis with TLS for rate limits and feature caching.
4. Choose a supported storage class for the model artifact PVC. Prefer object storage plus an explicit release sync if RWX is unavailable; ensure API and inference read only promoted releases.
5. Configure DNS and a managed CDN/WAF before the ingress. Lock the origin ingress/load balancer to trusted edge ranges.
6. Create cloud IAM roles with least privilege: API may send to the single metadata import queue; worker may receive/delete from that queue and read only the dedicated S3 bucket's `tenants/*/imports/*` object prefix. Do not put AWS static keys in a Kubernetes Secret if workload identity is available.

Create the namespace and managed secrets. Use External Secrets Operator or your cloud secret integration in production.

```bash
kubectl apply -f infrastructure/kubernetes/base/namespace.yaml
kubectl -n pustakosh create secret generic pustakosh-secrets \
  --from-literal=SECRET_KEY="$(openssl rand -hex 32)" \
  --from-literal=DATABASE_URL='postgresql+psycopg://USER:PASSWORD@DB_HOST:5432/pustakosh?sslmode=require' \
  --from-literal=REDIS_URL='rediss://:PASSWORD@REDIS_HOST:6379/0' \
  --from-literal=INFERENCE_SHARED_SECRET="$(openssl rand -hex 32)" \
  --from-literal=DATASET_PSEUDONYMIZATION_KEY="$(openssl rand -hex 32)" \
  --from-literal=sqs-metadata-import-queue-url='https://sqs.REGION.amazonaws.com/ACCOUNT/QUEUE' \
  --from-literal=metadata-import-bucket='TENANT_IMPORT_BUCKET'
```

Leave `MODEL_INFERENCE_URL` empty in the base ConfigMap until the model service is deployed. The GPU inference overlay contains only its Deployment and ClusterIP Service; it intentionally does not mutate the base API ConfigMap. After deploying it, set the API endpoint explicitly and restart the API as shown in the next section. Never put the HMAC key or secrets in ConfigMaps or Git.

## Base API/web rollout

Update immutable API/web image tags in the manifests and ConfigMap `CORS_ORIGINS`, then run the migration Job once:

```bash
kubectl apply -f infrastructure/kubernetes/base/namespace.yaml
kubectl apply -f infrastructure/kubernetes/base/configmap.yaml
kubectl delete job pustakosh-migrate -n pustakosh --ignore-not-found
kubectl apply -f infrastructure/kubernetes/base/migration-job.yaml
kubectl wait --for=condition=complete job/pustakosh-migrate -n pustakosh --timeout=10m
kubectl apply -k infrastructure/kubernetes/base
kubectl rollout status deployment/pustakosh-api -n pustakosh
kubectl rollout status deployment/pustakosh-web -n pustakosh
```

The base Kustomize excludes the migration Job, example worker, GPU inference, GPU training and unresolved PVC examples. This is deliberate: production actions require explicit review. The API expects a production PostgreSQL URL and Redis URL and refuses startup with insecure placeholder settings.

## Internal GPU inference deployment

Promote an immutable tenant release into the model artifact store/PVC using `scripts/promote_tenant_model_release.py` in a controlled release job. Check that `manifest.json` binds to the correct tenant pseudonym and validates all SHA-256 entries. Mount releases read-only in the inference pod. Then deploy the internal GPU service and update the API URL overlay:

```bash
kubectl apply -f infrastructure/kubernetes/base/model-artifacts-pvc.yaml  # only if using this sample PVC
kubectl apply -k infrastructure/kubernetes/gpu-inference
kubectl rollout status deployment/pustakosh-gpu-inference -n pustakosh
kubectl get service pustakosh-gpu-inference -n pustakosh
kubectl -n pustakosh patch configmap pustakosh-config --type merge \
  -p '{"data":{"MODEL_INFERENCE_URL":"http://pustakosh-gpu-inference:8001"}}'
kubectl -n pustakosh rollout restart deployment/pustakosh-api
```

Ensure the same `INFERENCE_SHARED_SECRET` is present in the API and inference pod.

The in-repo `ml/pustakosh_ml/serve.py` is the internal stateless serving application. It validates `X-Pustakosh-Internal`, tenant/user/work pseudonym formats and candidate limits; loads only the tenant-bound release; and uses PyTorch CUDA when available, CPU otherwise. Keep one Uvicorn worker per GPU to avoid replicating model memory. Scale deployment replicas only when each replica has an allocated GPU or a deliberately configured sharing/MIG strategy. The inference service remains ClusterIP and is not included in public Ingress.

The API first generates a bounded tenant-scoped candidate set and calls the internal endpoint with a timeout. If inference is unavailable, it returns the baseline recommendation path. Tune timeout and retry policy only after load testing; retries can amplify GPU load.

## SQS metadata import worker

The API's `POST /api/v1/admin/import-jobs` endpoint persists the tenant job and transactional outbox event in one database transaction. Deploy one `outbox-dispatcher-deployment.example.yaml` instance per tenant with the numeric `tenant_id` pinned in its command; it sends only that tenant's outbox references to SQS. The worker validates both IDs against the database, tenant status, tenant S3 prefix, and size limit before importing. Build the worker image and bind the `pustakosh-metadata-worker` service account to its scoped IAM role. Copy `worker-deployment.example.yaml`, change the image tag, queue URL, bucket and service account integration, then apply it explicitly. Configure SQS encryption, a redrive policy/DLQ, retention, visibility timeout longer than the maximum import duration, CloudWatch alarms, and object lifecycle expiry. Duplicate SQS delivery is possible; import rows are designed to be idempotent, but SQS is at-least-once, not exactly-once.

## Model training and offline datasets

The canonical training workflow is the self-contained notebook pair:

- `ml/notebooks/Pustakosh_Colab_Training.ipynb`: upload one tenant-scoped HMAC dataset export or use the embedded synthetic fixture.
- `ml/notebooks/Pustakosh_Colab_LiveDB_Training.ipynb`: direct read-only PostgreSQL `COPY` export for one explicitly selected tenant; pseudonymizes IDs before writing local notebook data.

No Drive mount or data export to Drive is used. Dataset rows remain under the ephemeral Colab runtime; model artifacts are zipped for download. Each byte and word Transformer has a 20-minute optimizer-time budget when CUDA is actually available. The Colab Free tier may not allocate a GPU or guarantee a 40-minute session; verify `torch.cuda.is_available()` before training. Use the promotion script after retrieving the release. The legacy Kubernetes GPU training Job and `ml/scripts/train_all.py` are experimental and not the supported tenant-bound pipeline.

## Scaling, network and observability

- API HPA requires Metrics Server; tune CPU/memory based on request latency and database pool capacity.
- GPU inference is not CPU-HPA autoscaled. Use queue depth/latency and NVIDIA DCGM telemetry with a tested custom metrics adapter before enabling GPU-aware scaling.
- `NetworkPolicy` is a starting point; adapt ingress namespace labels and constrain egress after mapping DNS, DB, Redis, secrets, S3 and SQS destinations.
- Add PodDisruptionBudgets, rolling deployment strategy, resource requests/limits, non-root users, read-only filesystems and restricted Linux capabilities. Test storage permissions and model cache behavior.
- Add centralized logs, request traces, SIEM/audit export, GPU/CPU metrics, SLO dashboards and incident alerting. These integrations are not deployed by the manifests alone.
- For edge protection, deploy CDN/WAF (Cloudflare or CloudFront + AWS WAF) in front of the ingress and restrict direct origin access. The manifests do not provision the CDN/WAF resource.

## Validation before production

```bash
kubectl kustomize infrastructure/kubernetes/base
kubectl kustomize infrastructure/kubernetes/gpu-inference
kubectl apply --dry-run=server -k infrastructure/kubernetes/base
```

Run in staging with real IAM, TLS, PostgreSQL, Redis, SQS/S3, artifact storage and NVIDIA nodes. Perform tenant BOLA tests, queue replay/retry tests, failed migration/rollback drills, model artifact cross-tenant rejection, restore tests, load testing and a security assessment. These operations have not been executed in the current environment.
