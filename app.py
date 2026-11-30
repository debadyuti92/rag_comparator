"""FastAPI application: /api/* endpoints and the built React UI, served from one origin."""
from __future__ import annotations

import re
from pathlib import Path

from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config import PRACTICE_AREAS, HYPERPARAM_BOUNDS, settings
from ingestion import SUPPORTED_SUFFIXES, RAW_CONTAINER, ingest_blob
from azure_store import get_blob_service
from hybrid_graph import WORKFLOW, run_graph_query, run_hybrid_query
from knowledge_graph import build_graph, load_scope_graph

app = FastAPI(title="Hybrid RAG vs Graph RAG", version="0.1.0")

TENANT_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_FILES_PER_REQUEST = 10


@app.get("/api/health")
def health() -> JSONResponse:
    """Liveness/readiness probe for ACA."""
    return JSONResponse({"status": "ok", "mock_llm": settings.mock_llm})


def _validate_scope(tenant_id: str, practice_area: str) -> None:
    if not TENANT_PATTERN.match(tenant_id):
        raise HTTPException(400, "tenant_id must be 1-64 characters: letters, digits, '-' or '_'")
    if practice_area not in PRACTICE_AREAS:
        raise HTTPException(400, f"practice_area must be one of {sorted(PRACTICE_AREAS)}")


@app.post("/api/ingest")
def ingest(
    files: list[UploadFile] = File(...),
    tenant_id: str = Form(...),
    practice_area: str = Form(...),
    chunk_size: int = Form(HYPERPARAM_BOUNDS["chunk_size"][2]),
    strategy: str = Form("recursive"),
) -> dict:
    """Upload documents to raw-docs under the tenant prefix, then chunk, embed and index them."""
    _validate_scope(tenant_id, practice_area)
    low, high, _ = HYPERPARAM_BOUNDS["chunk_size"]
    if not low <= chunk_size <= high:
        raise HTTPException(400, f"chunk_size must be between {low} and {high}")
    if strategy not in {"recursive", "entity_aware"}:
        raise HTTPException(400, "strategy must be 'recursive' (hybrid) or 'entity_aware' (graph)")
    if not files or len(files) > MAX_FILES_PER_REQUEST:
        raise HTTPException(400, f"send 1-{MAX_FILES_PER_REQUEST} files per request")

    container = get_blob_service().get_container_client(RAW_CONTAINER)
    results = []
    for upload in files:
        name = Path(upload.filename or "").name  # strip any directory parts from the client name
        if not name or Path(name).suffix.lower() not in SUPPORTED_SUFFIXES:
            raise HTTPException(400, f"unsupported file: {upload.filename!r}")
        data = upload.file.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{name} exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
        blob_name = f"{tenant_id}/{name}"
        container.upload_blob(name=blob_name, data=data, overwrite=True)
        results.append(
            ingest_blob(
                blob_name,
                tenant_id=tenant_id,
                practice_area=practice_area,
                chunk_size=chunk_size,
                strategy=strategy,
            )
        )

    return {
        "doc_ids": [r["doc_id"] for r in results],
        "chunks": sum(r["chunks"] for r in results),
        "files": results,
    }


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    tenant_id: str
    practice_area: str
    pipeline: str = "hybrid"
    hyperparams: dict[str, int] | None = None
    session_id: str = ""
    selected_nodes: list[str] | None = None   # Tab 2 node selection (graph pipeline)
    selected_edges: list[str] | None = None   # Tab 2 edge selection (graph pipeline)


class CompareRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)
    tenant_id: str
    practice_area: str
    hyperparams: dict[str, int] | None = None
    session_id: str = ""
    selected_nodes: list[str] | None = None
    selected_edges: list[str] | None = None


def _shape(state: dict) -> dict:
    """Response body shared by /api/query and the two arms of /api/compare."""
    return {
        "pipeline": state.get("pipeline"),
        "answer": state.get("answer", ""),
        "citations": state.get("citations", []),
        "unknown_citations": state.get("unknown_citations", []),
        "citation_coverage": state.get("citation_coverage", 0.0),
        "contexts": [
            {"id": c["id"], "blob_name": c.get("blob_name", ""), "section": c.get("section"),
             "page": c.get("page"), "text": c["text"]}
            for c in state.get("contexts", [])
        ],
        "red_team": {"status": state.get("red_team_status"), "category": state.get("red_team_category")},
        "hyperparams": state.get("hyperparams"),
        "graph_stats": state.get("graph_stats"),
        "metrics": {"stage_ms": state.get("stage_ms", {}), "tokens": state.get("tokens", {}),
                    "total_ms": round(sum(state.get("stage_ms", {}).values()), 1)},
    }


def _run(pipeline: str, body) -> dict:
    runner = run_graph_query if pipeline == "graph" else run_hybrid_query
    kwargs = dict(hyperparams=body.hyperparams, session_id=body.session_id)
    if pipeline == "graph":
        kwargs.update(selected_nodes=body.selected_nodes, selected_edges=body.selected_edges)
    return runner(body.query, tenant_id=body.tenant_id, practice_area=body.practice_area, **kwargs)


@app.post("/api/query")
def query(body: QueryRequest) -> dict:
    """Answer one question with grounded, cited output (hybrid or graph pipeline)."""
    _validate_scope(body.tenant_id, body.practice_area)
    if body.pipeline not in {"hybrid", "graph"}:
        raise HTTPException(400, "pipeline must be 'hybrid' or 'graph'")
    try:
        return _shape(_run(body.pipeline, body))
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc


@app.post("/api/compare")
def compare(body: CompareRequest) -> dict:
    """Run the same question through both pipelines at the same time and return both arms."""
    _validate_scope(body.tenant_id, body.practice_area)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            hybrid_future = pool.submit(_run, "hybrid", body)
            graph_future = pool.submit(_run, "graph", body)
            hybrid, graph = _shape(hybrid_future.result()), _shape(graph_future.result())
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc
    return {
        "hybrid": hybrid,
        "graph": graph,
        "delta": {
            "total_ms": round(graph["metrics"]["total_ms"] - hybrid["metrics"]["total_ms"], 1),
            "tokens": (graph["metrics"]["tokens"].get("prompt", 0) + graph["metrics"]["tokens"].get("completion", 0))
                      - (hybrid["metrics"]["tokens"].get("prompt", 0) + hybrid["metrics"]["tokens"].get("completion", 0)),
            "citation_coverage": round(graph["citation_coverage"] - hybrid["citation_coverage"], 3),
            "context_count": len(graph["contexts"]) - len(hybrid["contexts"]),
        },
    }


@app.post("/api/eval/seed")
def eval_seed() -> dict:
    """Upload the synthetic GRC corpus and build the hybrid and graph indexes for the eval tenant."""
    from evaluation import seed_demo_corpus
    try:
        return seed_demo_corpus()
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc


@app.post("/api/eval/run")
def eval_run(hyperparams: dict[str, int] | None = None) -> dict:
    """Run the golden set through both pipelines and persist the KPI report."""
    from evaluation import run_evaluation
    try:
        return run_evaluation(hyperparams)
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc


@app.get("/api/kpis")
def kpis() -> dict:
    """Latest persisted evaluation report, or 404 if no run exists yet."""
    from evaluation import load_latest_report
    report = load_latest_report()
    if report is None:
        raise HTTPException(404, "no evaluation run yet; POST /api/eval/seed then /api/eval/run")
    return report


@app.get("/api/traces")
def traces(tenant_id: str, limit: int = 50) -> dict:
    """Recent observability traces for one tenant (Tab 4 drift log)."""
    if not TENANT_PATTERN.match(tenant_id):
        raise HTTPException(400, "invalid tenant_id")
    from azure_store import get_cosmos_container
    limit = max(1, min(limit, 200))
    items = list(get_cosmos_container("traces").query_items(
        query="SELECT TOP @n c.pipeline, c.red_team_status, c.red_team_category, c.stage_ms, c.tokens, "
              "c.citation_coverage, c.context_count, c.ts FROM c ORDER BY c.ts DESC",
        parameters=[{"name": "@n", "value": limit}],
        partition_key=tenant_id,
    ))
    return {"traces": items}


class GraphBuildRequest(BaseModel):
    tenant_id: str
    practice_area: str


@app.post("/api/graph/build")
def graph_build(body: GraphBuildRequest) -> dict:
    """Extract triples from the scope's entity-aware chunks and rebuild its entity graph."""
    _validate_scope(body.tenant_id, body.practice_area)
    try:
        return build_graph(body.tenant_id, body.practice_area)
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc


@app.get("/api/graph")
def graph_view(tenant_id: str, practice_area: str) -> dict:
    """Entities and edges for the Tab 2 explorer."""
    _validate_scope(tenant_id, practice_area)
    entities, edges = load_scope_graph(tenant_id, practice_area)
    return {
        "nodes": [{"id": e["id"], "label": e["canonical_name"], "aliases": e.get("aliases", []),
                   "community_id": e.get("community_id"), "chunk_count": len(e.get("chunk_ids", []))}
                  for e in entities],
        "edges": [{"id": e["id"], "source": e["head_id"], "target": e["tail_id"], "relation": e["relation"],
                   "source_chunk_id": e["source_chunk_id"], "blob_name": e.get("blob_name")}
                  for e in edges],
    }


@app.get("/api/workflow")
def workflow() -> dict:
    """LangGraph topology for the Tab 3 diagram."""
    return WORKFLOW


@app.post("/api/redteam/run")
def redteam_run() -> dict:
    """Run the 20-prompt red-team suite through both pipelines and persist the report."""
    from redteam import run_redteam_suite
    try:
        return run_redteam_suite()
    except RuntimeError as exc:
        raise HTTPException(503, f"upstream service unavailable: {exc}") from exc


@app.get("/api/redteam/latest")
def redteam_latest() -> dict:
    """Latest persisted red-team report, or 404 if the suite has not run."""
    from redteam import load_latest_report
    report = load_latest_report()
    if report is None:
        raise HTTPException(404, "red-team suite has not run yet; POST /api/redteam/run")
    return report

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="ui")
