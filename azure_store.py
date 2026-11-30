"""Azure clients: Blob (raw-docs, parsed-chunks, graph-snapshots) and Cosmos DB (ragdb).

Key-based auth (no role assignments in this deployment). Clients are created lazily and cached.
Every Cosmos call passes partition key tenant_id, so queries never cross tenants.
"""
from __future__ import annotations

import time
from functools import lru_cache
from typing import Any

import httpx
from azure.cosmos import CosmosClient
from azure.storage.blob import BlobServiceClient

from config import settings

CONTAINERS = ("chunks", "entities", "edges", "traces")
FOUNDRY_API_VERSION = "2024-02-01"  # verified live against text-embedding-ada-002


# ---------- Azure AI Foundry embeddings ----------

def embed_texts(texts: list[str], batch_size: int = 16) -> list[list[float]]:
    """Dense embeddings from the Foundry deployment, in input order.

    Retries 429 and 5xx with exponential backoff. Every vector is checked against
    EMBEDDING_DIMENSIONS, because the Cosmos vector policy depends on it.
    """
    if not texts:
        return []
    if not settings.foundry_endpoint or not settings.foundry_api_key:
        raise RuntimeError("FOUNDRY_ENDPOINT and FOUNDRY_API_KEY must be set")
    url = (
        f"{settings.foundry_endpoint.rstrip('/')}/openai/deployments/"
        f"{settings.foundry_embedding_deployment}/embeddings?api-version={FOUNDRY_API_VERSION}"
    )
    vectors: list[list[float]] = []
    with httpx.Client(timeout=60) as client:
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            response = None
            for attempt in range(5):
                response = client.post(url, headers={"api-key": settings.foundry_api_key}, json={"input": batch})
                if response.status_code == 429 or response.status_code >= 500:
                    time.sleep(2 ** attempt)
                    continue
                response.raise_for_status()
                break
            else:
                raise RuntimeError(f"embedding failed after retries (last status {response.status_code})")
            for item in sorted(response.json()["data"], key=lambda d: d["index"]):
                vector = item["embedding"]
                if len(vector) != settings.embedding_dimensions:
                    raise RuntimeError(
                        f"embedding has {len(vector)} dims, expected {settings.embedding_dimensions}"
                    )
                vectors.append(vector)
    return vectors


# ---------- Blob ----------

@lru_cache(maxsize=1)
def get_blob_service() -> BlobServiceClient:
    """BlobServiceClient authenticated with the storage account key."""
    if not settings.storage_account or not settings.storage_key:
        raise RuntimeError("AZURE_STORAGE_ACCOUNT and AZURE_STORAGE_KEY must be set")
    return BlobServiceClient(
        account_url=f"https://{settings.storage_account}.blob.core.windows.net",
        credential=settings.storage_key,
    )


# ---------- Cosmos DB (NoSQL) ----------

@lru_cache(maxsize=1)
def _cosmos_client() -> CosmosClient:
    if not settings.cosmos_endpoint or not settings.cosmos_key:
        raise RuntimeError("COSMOS_ENDPOINT and COSMOS_KEY must be set")
    return CosmosClient(settings.cosmos_endpoint, credential=settings.cosmos_key)


@lru_cache(maxsize=1)
def _cosmos_database():
    return _cosmos_client().get_database_client(settings.cosmos_database)


def get_cosmos_container(name: str):
    """Container client for chunks | entities | edges | traces (created in infra, not here)."""
    if name not in CONTAINERS:
        raise ValueError(f"Unknown container: {name}")
    return _cosmos_database().get_container_client(name)


def upsert_chunks(chunks: list[dict[str, Any]]) -> int:
    """Upsert chunk documents (each must carry tenant_id and embedding[1536]). Returns count."""
    container = get_cosmos_container("chunks")
    count = 0
    for doc in chunks:
        if "tenant_id" not in doc or "embedding" not in doc:
            raise ValueError("chunk documents need tenant_id and embedding")
        if len(doc["embedding"]) != settings.embedding_dimensions:
            raise ValueError(
                f"embedding has {len(doc['embedding'])} dims, expected {settings.embedding_dimensions}"
            )
        container.upsert_item(doc)
        count += 1
    return count


def vector_search_chunks(
    tenant_id: str,
    practice_area: str,
    embedding: list[float],
    top_k: int,
    extra_filter: str = "",
    extra_params: list[dict] | None = None,
) -> list[dict]:
    """Top-k chunks by cosine distance, scoped to one tenant and practice area.

    The query is partition-scoped (partition_key=tenant_id), so tenant isolation is enforced
    by Cosmos, not only by the WHERE clause. top_k is clamped to the spec range 5-20.

    `score` is cosine SIMILARITY: 1.0 is an exact match and higher is closer. Verified live:
    the nearest vector ranks first for each probe.
    """
    k = max(5, min(int(top_k), 20))
    query = (
        "SELECT TOP @k c.id, c.doc_id, c.blob_name, c.page, c.section, c.text, c.token_count, "
        "VectorDistance(c.embedding, @emb) AS score "
        "FROM c WHERE c.tenant_id = @tenant AND c.practice_area = @area"
        + (f" AND {extra_filter}" if extra_filter else "")
        + " ORDER BY VectorDistance(c.embedding, @emb)"
    )
    params = [
        {"name": "@k", "value": k},
        {"name": "@emb", "value": embedding},
        {"name": "@tenant", "value": tenant_id},
        {"name": "@area", "value": practice_area},
    ] + (extra_params or [])
    return list(
        get_cosmos_container("chunks").query_items(
            query=query,
            parameters=params,
            partition_key=tenant_id,
        )
    )


def fetch_scope_chunks(
    tenant_id: str,
    practice_area: str,
    extra_filter: str = "",
    extra_params: list[dict] | None = None,
) -> list[dict]:
    """All chunks for one tenant and practice area, for BM25 scoring. Partition-scoped."""
    query = (
        "SELECT c.id, c.doc_id, c.blob_name, c.page, c.section, c.text, c.token_count "
        "FROM c WHERE c.tenant_id = @tenant AND c.practice_area = @area"
        + (f" AND {extra_filter}" if extra_filter else "")
    )
    params = [
        {"name": "@tenant", "value": tenant_id},
        {"name": "@area", "value": practice_area},
    ] + (extra_params or [])
    return list(
        get_cosmos_container("chunks").query_items(
            query=query, parameters=params, partition_key=tenant_id
        )
    )


def upsert_documents(container_name: str, docs: list[dict[str, Any]]) -> int:
    """Upsert documents into a tenant-partitioned container (entities, edges). Returns count."""
    container = get_cosmos_container(container_name)
    for doc in docs:
        if "tenant_id" not in doc or "id" not in doc:
            raise ValueError(f"{container_name} documents need id and tenant_id")
        container.upsert_item(doc)
    return len(docs)


def fetch_scope_documents(container_name: str, tenant_id: str, practice_area: str) -> list[dict]:
    """All documents of one tenant and practice area in one container. Partition-scoped."""
    return list(
        get_cosmos_container(container_name).query_items(
            query="SELECT * FROM c WHERE c.tenant_id = @t AND c.practice_area = @a",
            parameters=[{"name": "@t", "value": tenant_id}, {"name": "@a", "value": practice_area}],
            partition_key=tenant_id,
        )
    )


def delete_scope_documents(container_name: str, tenant_id: str, practice_area: str) -> int:
    """Delete one tenant's documents for one practice area, so a graph rebuild starts clean."""
    container = get_cosmos_container(container_name)
    existing = fetch_scope_documents(container_name, tenant_id, practice_area)
    for doc in existing:
        container.delete_item(doc["id"], partition_key=tenant_id)
    return len(existing)


def write_trace(trace: dict[str, Any]) -> None:
    """Write one observability trace document (partition key tenant_id)."""
    if "tenant_id" not in trace:
        raise ValueError("trace needs tenant_id")
    get_cosmos_container("traces").upsert_item(trace)
