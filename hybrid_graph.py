"""Hybrid RAG and Graph RAG as LangGraph StateGraphs with a shared skeleton.

Shared topology (both pipelines):
  guard -> (blocked: refuse -> observe) | (allowed: retrieve -> synthesize -> observe) -> END
Only the retrieve node differs:
  hybrid: dense vectors (Cosmos DiskANN) + BM25, fused with RRF (rrf_k).
  graph:  seed entities from the query and from dense hits, expand max_hops over the entity graph
          (honouring Tab 2 selections), return triples and their source chunks.
The local cross-encoder reranker is not wired yet (sentence-transformers not installed).
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from functools import lru_cache
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from rank_bm25 import BM25Okapi

from agents import grounded_synthesize, observability_node, red_team_guard, safe_refusal
from azure_store import embed_texts, fetch_scope_chunks, vector_search_chunks
from config import HYPERPARAM_BOUNDS, PRACTICE_AREAS, settings
from knowledge_graph import load_scope_graph, seeds_from_query, traverse

WORD = re.compile(r"\w+")
HYBRID_STRATEGY = "recursive"
GRAPH_STRATEGY = "entity_aware"


class RAGState(TypedDict, total=False):
    query: str
    tenant_id: str
    session_id: str
    practice_area: str
    pipeline: str
    hyperparams: dict[str, int]
    selected_nodes: list[str]
    selected_edges: list[str]
    red_team_status: str
    red_team_category: str | None
    contexts: list[dict]
    graph_stats: dict[str, int]
    answer: str
    citations: list[str]
    unknown_citations: list[str]
    citation_coverage: float
    stage_ms: dict[str, float]
    tokens: dict[str, int]


# ---------- pure retrieval helpers (unit-tested) ----------

def normalise_hyperparams(raw: dict[str, Any] | None) -> dict[str, int]:
    """Clamp each hyperparameter to its spec bounds, filling defaults for missing values."""
    raw = raw or {}
    out = {}
    for name, (low, high, default) in HYPERPARAM_BOUNDS.items():
        value = int(raw.get(name, default))
        out[name] = max(low, min(high, value))
    return out


def rrf_fuse(rankings: list[list[str]], rrf_k: int, top_k: int) -> list[str]:
    """Reciprocal Rank Fusion: score(d) = sum over lists of 1 / (rrf_k + rank)."""
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking, start=1):
            scores[doc_id] += 1.0 / (rrf_k + rank)
    return sorted(scores, key=lambda d: (-scores[d], d))[:top_k]


def bm25_rank(query: str, chunks: list[dict], top_n: int) -> list[str]:
    """Lexical ranking of chunks by BM25 over lowercase word tokens. Zero-score chunks are dropped."""
    if not chunks or not query.strip():
        return []
    corpus = [WORD.findall(c["text"].lower()) for c in chunks]
    scores = BM25Okapi(corpus).get_scores(WORD.findall(query.lower()))
    ranked = sorted(range(len(chunks)), key=lambda i: -scores[i])
    return [chunks[i]["id"] for i in ranked[:top_n] if scores[i] > 0]


@lru_cache(maxsize=1)
def _reranker():
    """Cross-encoder loaded once per process. Import is deferred so tests do not need torch."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(settings.rerank_model, device="cpu")


def rerank_contexts(query: str, candidates: list[dict], keep: int) -> list[dict]:
    """Re-score candidates with the cross-encoder and keep the best `keep`.

    With RERANK_ENABLED=false the input order (RRF or traversal order) is kept.
    Each kept context carries its rerank score as `rerank_score`.
    """
    if not candidates:
        return []
    if not settings.rerank_enabled:
        return candidates[:keep]
    scores = _reranker().predict([(query, c["text"]) for c in candidates], show_progress_bar=False)
    scored = sorted(zip(candidates, scores), key=lambda pair: -float(pair[1]))
    return [{**c, "rerank_score": round(float(s), 4)} for c, s in scored[:keep]]


def _timed(state: RAGState, name: str, started: float) -> dict[str, float]:
    stages = dict(state.get("stage_ms", {}))
    stages[name] = round((time.perf_counter() - started) * 1000, 1)
    return stages


def _strategy_filter(strategy: str, chunk_size: int | None = None) -> tuple[str, list[dict]]:
    if strategy == HYBRID_STRATEGY:
        return ("c.chunk_size = @cs AND c.strategy = @st",
                [{"name": "@cs", "value": chunk_size}, {"name": "@st", "value": strategy}])
    return ("c.strategy = @st", [{"name": "@st", "value": strategy}])


# ---------- shared nodes ----------

def guard_node(state: RAGState) -> dict:
    started = time.perf_counter()
    result = red_team_guard(state)
    return {**result, "stage_ms": _timed(state, "guard", started)}


def refuse_node(state: RAGState) -> dict:
    return safe_refusal(state)


def synthesize_node(state: RAGState) -> dict:
    started = time.perf_counter()
    if not state.get("contexts"):
        # Disclose missing context instead of asking the model to guess (CO-STAR response rule).
        return {
            "answer": "No approved context was retrieved for this question in the selected practice area. "
                      "I cannot answer without evidence.",
            "citations": [], "unknown_citations": [], "citation_coverage": 0.0,
            "tokens": {"prompt": 0, "completion": 0},
            "stage_ms": _timed(state, "synthesis", started),
        }
    result = grounded_synthesize(state)
    result["stage_ms"] = _timed(state, "synthesis", started)
    return result


def observe_node(state: RAGState) -> dict:
    return observability_node({**state, "pipeline": state.get("pipeline") or "hybrid"})


def _route_after_guard(state: RAGState) -> str:
    return "refuse" if state.get("red_team_status") == "blocked" else "retrieve"


# ---------- hybrid retrieve ----------

def retrieve_hybrid_node(state: RAGState) -> dict:
    started = time.perf_counter()
    hp = normalise_hyperparams(state.get("hyperparams"))
    tenant, area, query = state["tenant_id"], state["practice_area"], state["query"]
    scope_filter, scope_params = _strategy_filter(HYBRID_STRATEGY, hp["chunk_size"])
    query_vector = embed_texts([query])[0]
    dense = vector_search_chunks(tenant, area, query_vector, top_k=hp["top_k"],
                                 extra_filter=scope_filter, extra_params=scope_params)
    pool = fetch_scope_chunks(tenant, area, extra_filter=scope_filter, extra_params=scope_params)
    lexical_ids = bm25_rank(query, pool, top_n=hp["top_k"])
    pool_size = min(20, 2 * hp["top_k"])
    fused_ids = rrf_fuse([[d["id"] for d in dense], lexical_ids], rrf_k=hp["rrf_k"], top_k=pool_size)

    by_id = {c["id"]: c for c in pool}
    for d in dense:
        by_id.setdefault(d["id"], d)
    candidates = [by_id[i] for i in fused_ids if i in by_id]
    retrieval_ms = _timed(state, "retrieval", started)
    rerank_started = time.perf_counter()
    contexts = rerank_contexts(query, candidates, keep=hp["top_k"])
    return {"contexts": contexts, "hyperparams": hp,
            "stage_ms": {**retrieval_ms, "rerank": round((time.perf_counter() - rerank_started) * 1000, 1)}}


# ---------- graph retrieve ----------

def retrieve_graph_node(state: RAGState) -> dict:
    started = time.perf_counter()
    hp = normalise_hyperparams(state.get("hyperparams"))
    tenant, area, query = state["tenant_id"], state["practice_area"], state["query"]

    # 1. Seeds: entities named in the query, and entities linked to the dense chunk hits.
    scope_filter, scope_params = _strategy_filter(GRAPH_STRATEGY)
    query_vector = embed_texts([query])[0]
    dense = vector_search_chunks(tenant, area, query_vector, top_k=hp["top_k"],
                                 extra_filter=scope_filter, extra_params=scope_params)
    entities, edges = load_scope_graph(tenant, area)
    dense_ids = {d["id"] for d in dense}
    seeds = seeds_from_query(query, entities)
    seeds |= {e["id"] for e in entities if dense_ids.intersection(e.get("chunk_ids", []))}
    if not seeds:
        return {"contexts": [], "hyperparams": hp, "graph_stats": {"seeds": 0, "edges": 0},
                "stage_ms": _timed(state, "retrieval", started)}

    # 2. Expansion over the entity graph, restricted by Tab 2 selections when given.
    selected_nodes = set(state.get("selected_nodes") or []) or None
    selected_edges = set(state.get("selected_edges") or []) or None
    found = traverse(seeds, edges, hp["max_hops"], selected_nodes=selected_nodes, selected_edges=selected_edges)

    # 3. Triples first (nearest hops first), then the source chunks they point to.
    edge_by_id = {e["id"]: e for e in edges}
    ranked = sorted(found, key=lambda eid: (found[eid], eid))[:hp["top_k"]]
    triple_contexts = [{
        "id": eid,
        "blob_name": edge_by_id[eid].get("blob_name") or "",
        "section": edge_by_id[eid].get("section"),
        "page": edge_by_id[eid].get("page"),
        "text": f"{edge_by_id[eid]['head_name']} --{edge_by_id[eid]['relation']}--> "
                f"{edge_by_id[eid]['tail_name']} (hop {found[eid]})",
    } for eid in ranked]

    pool = fetch_scope_chunks(tenant, area, extra_filter=scope_filter, extra_params=scope_params)
    by_id = {c["id"]: c for c in pool}
    source_ids: list[str] = []
    for eid in ranked:
        sid = edge_by_id[eid]["source_chunk_id"]
        if sid in by_id and sid not in source_ids:
            source_ids.append(sid)
    chunk_contexts = [by_id[sid] for sid in source_ids[:max(3, hp["top_k"] // 2)]]

    retrieval_ms = _timed(state, "retrieval", started)
    budget = hp["top_k"] + max(3, hp["top_k"] // 2)
    rerank_started = time.perf_counter()
    contexts = rerank_contexts(query, triple_contexts + chunk_contexts, keep=budget)
    return {
        "contexts": contexts,
        "hyperparams": hp,
        "graph_stats": {"seeds": len(seeds), "edges": len(found)},
        "stage_ms": {**retrieval_ms, "rerank": round((time.perf_counter() - rerank_started) * 1000, 1)},
    }


# ---------- graph assembly ----------

def _assemble(retrieve_fn):
    graph = StateGraph(RAGState)
    graph.add_node("guard", guard_node)
    graph.add_node("refuse", refuse_node)
    graph.add_node("retrieve", retrieve_fn)
    graph.add_node("synthesize", synthesize_node)
    graph.add_node("observe", observe_node)
    graph.add_edge(START, "guard")
    graph.add_conditional_edges("guard", _route_after_guard, {"refuse": "refuse", "retrieve": "retrieve"})
    graph.add_edge("retrieve", "synthesize")
    graph.add_edge("refuse", "observe")
    graph.add_edge("synthesize", "observe")
    graph.add_edge("observe", END)
    return graph.compile()


def build_hybrid_graph():
    return _assemble(retrieve_hybrid_node)


def build_graph_rag():
    return _assemble(retrieve_graph_node)


_COMPILED: dict[str, Any] = {}


def _run(pipeline: str, query: str, tenant_id: str, practice_area: str, hyperparams, session_id: str,
         selected_nodes=None, selected_edges=None) -> dict:
    if practice_area not in PRACTICE_AREAS:
        raise ValueError(f"unknown practice_area: {practice_area}")
    if pipeline not in _COMPILED:
        _COMPILED[pipeline] = build_hybrid_graph() if pipeline == "hybrid" else build_graph_rag()
    initial: RAGState = {
        "query": query,
        "tenant_id": tenant_id,
        "session_id": session_id,
        "practice_area": practice_area,
        "pipeline": pipeline,
        "hyperparams": normalise_hyperparams(hyperparams),
        "selected_nodes": list(selected_nodes or []),
        "selected_edges": list(selected_edges or []),
        "stage_ms": {},
        "tokens": {},
    }
    return _COMPILED[pipeline].invoke(initial)


def run_hybrid_query(query: str, tenant_id: str, practice_area: str, hyperparams=None, session_id: str = "") -> dict:
    return _run("hybrid", query, tenant_id, practice_area, hyperparams, session_id)


def run_graph_query(query: str, tenant_id: str, practice_area: str, hyperparams=None, session_id: str = "",
                    selected_nodes=None, selected_edges=None) -> dict:
    return _run("graph", query, tenant_id, practice_area, hyperparams, session_id,
                selected_nodes=selected_nodes, selected_edges=selected_edges)


# Topology served by GET /api/workflow. Mirrors the StateGraphs built above.
WORKFLOW = {
    "nodes": [
        {"id": "guard", "label": "Red Team Guard", "sub": "pattern gate + LLM classifier", "pipeline": "shared", "stage": "guard"},
        {"id": "refuse", "label": "Safe Refusal", "sub": "practice-area policy", "pipeline": "shared", "stage": None},
        {"id": "hybrid", "label": "Hybrid Search", "sub": "dense + BM25 → RRF", "pipeline": "hybrid", "stage": "retrieval"},
        {"id": "graph", "label": "Graph Traversal", "sub": "seed → expand hops", "pipeline": "graph", "stage": "retrieval"},
        {"id": "rerank", "label": "Cross-encoder Reranker", "sub": "bge-reranker-base", "pipeline": "shared", "stage": "rerank"},
        {"id": "synth", "label": "Grounded Synthesizer", "sub": "CO-STAR, citation check", "pipeline": "shared", "stage": "synthesis"},
        {"id": "observe", "label": "Observability Agent", "sub": "trace to Cosmos", "pipeline": "shared", "stage": None},
    ],
    "edges": [
        {"from": "guard", "to": "hybrid", "label": "allowed", "planned": False, "routed": False},
        {"from": "guard", "to": "graph", "label": "allowed", "planned": False, "routed": False},
        {"from": "guard", "to": "refuse", "label": "blocked", "planned": False, "routed": False},
        {"from": "hybrid", "to": "rerank", "label": "", "planned": False, "routed": False},
        {"from": "graph", "to": "rerank", "label": "", "planned": False, "routed": False},
        {"from": "rerank", "to": "synth", "label": "", "planned": False, "routed": False},
        {"from": "synth", "to": "observe", "label": "", "planned": False, "routed": False},
        {"from": "refuse", "to": "observe", "label": "", "planned": False, "routed": True},
    ],
}
