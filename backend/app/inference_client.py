"""Authenticated internal model gateway client with HMAC-stable ID redaction."""
from __future__ import annotations

import hashlib
import hmac
import math
import httpx

from .config import settings


def _redact(kind: str, value: object) -> str:
    key = (settings.dataset_pseudonymization_key or "").encode("utf-8")
    if len(key) < 32:
        raise ValueError("DATASET_PSEUDONYMIZATION_KEY (32+ bytes) is required for model inference")
    digest = hmac.new(
        key,
        f"pustakosh:v1:{kind}:{value}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{kind}_{digest[:24]}"


def _build_timeout() -> httpx.Timeout:
    timeout = max(0.05, float(settings.model_inference_timeout_ms) / 1000.0)
    connect_timeout = min(0.5, timeout)
    return httpx.Timeout(timeout, connect=connect_timeout)


def rank_with_model_service(
    *,
    tenant_id: int,
    user_id: int,
    request_id: str,
    request_context: dict,
    features: dict,
    preferences: dict,
    candidates: list[dict],
    limit: int,
) -> dict | None:
    base = (settings.model_inference_url or "").strip().rstrip("/")
    secret = (settings.inference_shared_secret or "").strip()
    if not base or not secret or not candidates:
        return None

    try:
        local_to_pseudo = {
            int(item["work_id"]): _redact("work", item["work_id"])
            for item in candidates
        }
        pseudo_to_local = {pseudo: local_id for local_id, pseudo in local_to_pseudo.items()}

        safe_features = dict(features or {})
        safe_features["recent_work_ids"] = [
            _redact("work", wid) for wid in (features or {}).get("recent_work_ids", [])
        ]

        safe_context = dict(request_context or {})
        safe_context["tenant_id"] = _redact("tenant", tenant_id)
        safe_context["user_id"] = _redact("user", user_id)

        payload = {
            "tenant_id": _redact("tenant", tenant_id),
            "user_id": _redact("user", user_id),
            "request_id": request_id,
            "request_context": safe_context,
            "features": safe_features,
            "preferences": preferences or {},
            "candidates": [
                {**item, "work_id": local_to_pseudo[int(item["work_id"])]}
                for item in candidates
            ],
            "limit": limit,
        }

        with httpx.Client(timeout=_build_timeout()) as client:
            response = client.post(
                f"{base}/internal/v1/recommend",
                json=payload,
                headers={
                    "X-Pustakosh-Internal": secret,
                    "X-Request-ID": request_id,
                },
            )
            response.raise_for_status()
            data = response.json()

        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return None

        remapped_items = []
        for item in data["items"]:
            if not isinstance(item, dict):
                return None
            pseudo = item.get("work_id")
            if pseudo not in pseudo_to_local:
                return None
            remapped_items.append({**item, "work_id": pseudo_to_local[pseudo]})

        return {**data, "items": remapped_items}
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def embed_query_with_model_service(*, query: str) -> dict | None:
    """Request a query vector from the private embedding service.

    Contract: POST /internal/v1/embed-query with {text, model_id}; response
    must contain {model_id, dimension, embedding}. No tenant/user identity or
    book metadata is sent to this endpoint.
    """
    base = (settings.model_inference_url or "").strip().rstrip("/")
    secret = (settings.inference_shared_secret or "").strip()
    if not base or not secret:
        return None

    try:
        with httpx.Client(timeout=_build_timeout()) as client:
            response = client.post(
                f"{base}/internal/v1/embed-query",
                json={
                    "text": (query or "")[:2000],
                    "model_id": settings.query_embedding_model_id,
                },
                headers={"X-Pustakosh-Internal": secret},
            )
            response.raise_for_status()
            data = response.json()

        if not isinstance(data, dict):
            return None

        vector = data.get("embedding")
        dimension = int(data.get("dimension", 0))
        if data.get("model_id") != settings.query_embedding_model_id:
            return None
        if dimension != settings.query_embedding_dimension or dimension not in (384, 768):
            return None
        if not isinstance(vector, list) or len(vector) != dimension:
            return None

        values = [float(x) for x in vector]
        if not all(math.isfinite(x) for x in values):
            return None

        norm = math.sqrt(sum(x * x for x in values))
        if norm <= 1e-12:
            return None

        values = [x / norm for x in values]
        return {
            "model_id": settings.query_embedding_model_id,
            "dimension": dimension,
            "embedding": values,
        }
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        return None