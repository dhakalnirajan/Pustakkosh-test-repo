.PHONY: up down logs test backend-test ml-test frontend-build gpu-build gpu-check gpu-train k8s-render

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f --tail=200

backend-test:
	cd backend && python -m pytest -q

ml-test:
	cd ml && python -m pytest -q tests

frontend-build:
	cd frontend && npm install --no-audit --no-fund && npm run build

test: backend-test ml-test

gpu-build:
	docker build -f infrastructure/docker/Dockerfile.gpu -t pustakosh-ml:local .

gpu-check: gpu-build
	docker run --rm --gpus all pustakosh-ml:local

gpu-train:
	docker compose --profile gpu-training run --rm ml-train

k8s-render:
	kubectl kustomize infrastructure/kubernetes/base
