from types import SimpleNamespace

import pytest

from app.main import _book_payloads, _collection_payloads


def test_book_serializer_requires_explicit_tenant_argument():
    with pytest.raises(TypeError):
        _book_payloads(None, [SimpleNamespace(id=1, tenant_id=7)])


def test_book_serializer_rejects_mixed_tenant_rows_before_queries():
    rows = [SimpleNamespace(id=1, tenant_id=7), SimpleNamespace(id=2, tenant_id=8)]
    with pytest.raises(ValueError, match="across tenant boundaries"):
        _book_payloads(None, 7, rows)


def test_collection_serializer_requires_explicit_tenant_argument():
    with pytest.raises(TypeError):
        _collection_payloads(None, [SimpleNamespace(id=1, tenant_id=7, owner_id=1)])


def test_collection_serializer_rejects_mixed_tenant_rows_before_queries():
    rows = [
        SimpleNamespace(id=1, tenant_id=7, owner_id=1),
        SimpleNamespace(id=2, tenant_id=8, owner_id=2),
    ]
    with pytest.raises(ValueError, match="across tenant boundaries"):
        _collection_payloads(None, 7, rows)
