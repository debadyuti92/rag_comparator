"""Offline validation tests for /api/ingest (rejected before any Azure call)."""
import io

from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def _post(**overrides):
    data = {"tenant_id": "tenant-a", "practice_area": "grc", "chunk_size": "512", "strategy": "recursive"}
    data.update(overrides)
    files = {"files": ("policy.md", io.BytesIO(b"# Policy\nbody"), "text/markdown")}
    return client.post("/api/ingest", data=data, files=files)


def test_health_ok():
    assert client.get("/api/health").json()["status"] == "ok"


def test_rejects_bad_tenant():
    assert _post(tenant_id="bad tenant!").status_code == 400


def test_rejects_unknown_practice_area():
    assert _post(practice_area="finance").status_code == 400


def test_rejects_chunk_size_out_of_range():
    assert _post(chunk_size="2000").status_code == 400
    assert _post(chunk_size="100").status_code == 400


def test_rejects_unknown_strategy():
    assert _post(strategy="random").status_code == 400


def test_rejects_unsupported_file_type():
    files = {"files": ("image.png", io.BytesIO(b"\x89PNG"), "image/png")}
    data = {"tenant_id": "tenant-a", "practice_area": "grc"}
    assert client.post("/api/ingest", data=data, files=files).status_code == 400
