from __future__ import annotations

from app import inference_client
from app.config import settings


class _Response:
    def __init__(self, payload):
        self.payload = payload
    def raise_for_status(self):
        return None
    def json(self):
        return self.payload


class _Client:
    payload = None
    calls = []
    def __init__(self, *args, **kwargs):
        pass
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def post(self, url, json, headers):
        self.calls.append((url, json, headers))
        return _Response(self.payload)


def test_query_embedding_contract_validates_and_normalizes(monkeypatch):
    monkeypatch.setattr(settings, "model_inference_url", "http://inference:8080")
    monkeypatch.setattr(settings, "inference_shared_secret", "internal-secret")
    monkeypatch.setattr(settings, "query_embedding_model_id", "test-encoder")
    monkeypatch.setattr(settings, "query_embedding_dimension", 384)
    _Client.payload = {"model_id": "test-encoder", "dimension": 384, "embedding": [3.0] + [0.0] * 383}
    monkeypatch.setattr(inference_client.httpx, "Client", _Client)

    result = inference_client.embed_query_with_model_service(query="  science books  ")

    assert result is not None
    assert result["embedding"][0] == 1.0
    assert len(result["embedding"]) == 384
    url, payload, headers = _Client.calls[-1]
    assert url.endswith("/internal/v1/embed-query")
    assert payload == {"text": "  science books  ", "model_id": "test-encoder"}
    assert headers["X-Pustakosh-Internal"] == "internal-secret"


def test_query_embedding_rejects_wrong_model_and_nonfinite_values(monkeypatch):
    monkeypatch.setattr(settings, "model_inference_url", "http://inference:8080")
    monkeypatch.setattr(settings, "inference_shared_secret", "internal-secret")
    monkeypatch.setattr(settings, "query_embedding_model_id", "test-encoder")
    monkeypatch.setattr(settings, "query_embedding_dimension", 384)
    monkeypatch.setattr(inference_client.httpx, "Client", _Client)
    _Client.payload = {"model_id": "other-model", "dimension": 384, "embedding": [1.0] * 384}
    assert inference_client.embed_query_with_model_service(query="test") is None
    _Client.payload = {"model_id": "test-encoder", "dimension": 384, "embedding": [float("nan")] + [0.0] * 383}
    assert inference_client.embed_query_with_model_service(query="test") is None
