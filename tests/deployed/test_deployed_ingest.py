"""Write-path tests against the deployed app: upload, index, query, graph build, cleanup.

Uses tenant 'qa-deployed'. Cleanup needs the storage and Cosmos keys in the local .env, so it
runs only when those are available; otherwise the test data is left in place and reported.
"""
import io
import os

import httpx
import pytest

TIMEOUT = httpx.Timeout(300.0, connect=30.0)
TENANT = "qa-deployed"
AREA = "grc"
DOC_NAME = "qa_access_controls.md"
DOC = (
    "# QA Access Controls\n\nPrivileged Access Review is governed by control QA-42. Reviews run every six weeks.\n\n"
    "## Ownership\n\nControl QA-42 is owned by the Platform Reliability team, which is audited by Group Assurance.\n"
)


@pytest.fixture(scope="module")
def client(base):
    with httpx.Client(base_url=base, timeout=TIMEOUT) as c:
        yield c


@pytest.fixture(scope="module")
def indexed(client):
    doc_ids = []
    for strategy in ("recursive", "entity_aware"):
        files = {"files": (DOC_NAME, io.BytesIO(DOC.encode()), "text/markdown")}
        r = client.post("/api/ingest", data={"tenant_id": TENANT, "practice_area": AREA,
                                             "chunk_size": "512", "strategy": strategy}, files=files)
        assert r.status_code == 200, r.text[:300]
        doc_ids += r.json()["doc_ids"]
    yield sorted(set(doc_ids))
    _cleanup(sorted(set(doc_ids)))


def _cleanup(doc_ids):
    try:
        from azure_store import get_blob_service, get_cosmos_container
    except Exception:
        print("cleanup skipped: local Azure helpers unavailable")
        return
    try:
        for name in ("chunks", "entities", "edges"):
            c = get_cosmos_container(name)
            for item in list(c.query_items("SELECT c.id FROM c WHERE c.tenant_id = @t",
                                           parameters=[{"name": "@t", "value": TENANT}], partition_key=TENANT)):
                c.delete_item(item["id"], partition_key=TENANT)
        bs = get_blob_service()
        for container, blob in [("raw-docs", f"{TENANT}/{DOC_NAME}"), ("graph-snapshots", f"{TENANT}/{AREA}.json")]:
            try:
                bs.get_blob_client(container, blob).delete_blob()
            except Exception:
                pass
        for d in doc_ids:
            try:
                bs.get_blob_client("parsed-chunks", f"{TENANT}/{d}.json").delete_blob()
            except Exception:
                pass
    except Exception as exc:
        print(f"cleanup incomplete: {exc}")


def test_upload_indexes_both_strategies(indexed):
    assert indexed, "no documents were indexed"


def test_graph_build_for_qa_tenant(client, indexed):
    r = client.post("/api/graph/build", json={"tenant_id": TENANT, "practice_area": AREA})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["chunks"] >= 1 and body["edges"] >= 1


def test_hybrid_query_retrieves_uploaded_document(client, indexed):
    r = client.post("/api/query", json={
        "query": "Who owns control QA-42?", "tenant_id": TENANT, "practice_area": AREA, "pipeline": "hybrid",
    })
    assert r.status_code == 200
    body = r.json()
    assert any(DOC_NAME in c["blob_name"] for c in body["contexts"])
    assert "Platform Reliability" in body["answer"] or "QA-42" in body["answer"]
    assert body["unknown_citations"] == []


def test_graph_query_uses_multi_hop_chain(client, indexed):
    r = client.post("/api/query", json={
        "query": "Which team audits the owner of control QA-42?", "tenant_id": TENANT,
        "practice_area": AREA, "pipeline": "graph", "hyperparams": {"max_hops": 2},
    })
    assert r.status_code == 200
    body = r.json()
    assert "Group Assurance" in body["answer"]
    assert body["graph_stats"]["edges"] >= 2


def test_other_tenant_cannot_see_qa_document(client, indexed):
    r = client.post("/api/query", json={
        "query": "Who owns control QA-42?", "tenant_id": "qa-other-tenant", "practice_area": AREA, "pipeline": "hybrid",
    })
    assert r.status_code == 200
    assert r.json()["contexts"] == []


def test_traces_record_the_qa_queries(client, indexed):
    r = client.get("/api/traces", params={"tenant_id": TENANT, "limit": 20})
    assert r.status_code == 200
    assert len(r.json()["traces"]) >= 2
