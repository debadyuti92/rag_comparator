"""Offline validation tests for azure_store (no network calls)."""
import pytest

from azure_store import upsert_chunks, vector_search_chunks, write_trace


def test_upsert_rejects_missing_tenant():
    with pytest.raises(ValueError):
        upsert_chunks([{"id": "x", "embedding": [0.0] * 1536}])


def test_upsert_rejects_wrong_embedding_dims():
    with pytest.raises(ValueError, match="dims"):
        upsert_chunks([{"id": "x", "tenant_id": "t", "embedding": [0.0] * 768}])


def test_trace_requires_tenant():
    with pytest.raises(ValueError):
        write_trace({"id": "t1"})


def test_vector_search_clamps_top_k(monkeypatch):
    captured = {}

    class FakeContainer:
        def query_items(self, query, parameters, partition_key):
            captured["params"] = parameters
            captured["pk"] = partition_key
            return iter([])

    import azure_store
    monkeypatch.setattr(azure_store, "get_cosmos_container", lambda name: FakeContainer())
    vector_search_chunks("tenant-a", "grc", [0.0] * 1536, top_k=500)
    k = next(p["value"] for p in captured["params"] if p["name"] == "@k")
    assert k == 20
    assert captured["pk"] == "tenant-a"
