"""Evaluation harness: runs the golden set through both pipelines and computes the KPIs.

Metrics (deterministic, no LLM judge, so runs are reproducible and cost only the answers):
- context_recall_at_k: share of expected facts found in the retrieved contexts (substring, case-insensitive).
- faithfulness: sentence-level citation coverage from synthesis, a proxy for claims backed by evidence.
- single_hop_accuracy / multi_hop_accuracy: share of questions whose answer contains all answer keywords.
- p95_latency_ms: 95th percentile of end-to-end time per question.
- tokens: total OpenRouter prompt and completion tokens.
"""
from __future__ import annotations

import io
import json
import math
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import HYPERPARAM_BOUNDS

ROOT = Path(__file__).parent
GOLDEN_PATH = ROOT / "eval" / "golden_set.json"
CORPUS_DIR = ROOT / "eval" / "corpus"
RESULTS_BLOB = "eval/latest.json"


def load_golden() -> dict[str, Any]:
    return json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))


def _contains_all(text: str, keywords: list[str]) -> bool:
    lower = text.lower()
    return all(k.lower() in lower for k in keywords)


def recall_at_k(contexts: list[dict], expected_facts: list[str]) -> float:
    if not expected_facts:
        return 1.0
    blob = " ".join(f"{c.get('text', '')}" for c in contexts)
    found = sum(1 for fact in expected_facts if fact.lower() in blob.lower())
    return round(found / len(expected_facts), 3)


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return round(ordered[index], 1)


def score_question(question: dict, state: dict) -> dict[str, Any]:
    answer = state.get("answer", "")
    contexts = state.get("contexts", [])
    total_ms = round(sum(state.get("stage_ms", {}).values()), 1)
    tokens = state.get("tokens", {}) or {}
    return {
        "id": question["id"],
        "type": question["type"],
        "context_recall_at_k": recall_at_k(contexts, question["expected_facts"]),
        "faithfulness": state.get("citation_coverage", 0.0),
        "answer_correct": _contains_all(answer, question["answer_keywords"]),
        "latency_ms": total_ms,
        "tokens": {"prompt": tokens.get("prompt", 0), "completion": tokens.get("completion", 0)},
        "unknown_citations": len(state.get("unknown_citations", [])),
        "answer": answer,
        "context_count": len(contexts),
    }


def summarise(rows: list[dict]) -> dict[str, Any]:
    def mean(key: str, subset: list[dict]) -> float:
        return round(sum(r[key] for r in subset) / len(subset), 3) if subset else 0.0

    single = [r for r in rows if r["type"] == "single_hop"]
    multi = [r for r in rows if r["type"] == "multi_hop"]
    return {
        "questions": len(rows),
        "context_recall_at_k": mean("context_recall_at_k", rows),
        "faithfulness": mean("faithfulness", rows),
        "single_hop_accuracy": round(sum(r["answer_correct"] for r in single) / len(single), 3) if single else 0.0,
        "multi_hop_accuracy": round(sum(r["answer_correct"] for r in multi) / len(multi), 3) if multi else 0.0,
        "p95_latency_ms": p95([r["latency_ms"] for r in rows]),
        "total_tokens": sum(r["tokens"]["prompt"] + r["tokens"]["completion"] for r in rows),
        "unknown_citations": sum(r["unknown_citations"] for r in rows),
    }


def seed_demo_corpus() -> dict[str, Any]:
    """Upload the synthetic corpus and build both indexes (hybrid chunks and entity graph)."""
    from azure_store import get_blob_service
    from ingestion import ingest_blob
    from knowledge_graph import build_graph

    golden = load_golden()
    tenant, area = golden["tenant_id"], golden["practice_area"]
    container = get_blob_service().get_container_client("raw-docs")
    ingested = []
    for path in sorted(CORPUS_DIR.glob("*.md")):
        blob_name = f"{tenant}/{path.name}"
        container.upload_blob(name=blob_name, data=path.read_bytes(), overwrite=True)
        hybrid = ingest_blob(blob_name, tenant, area, chunk_size=512, strategy="recursive")
        graph_chunks = ingest_blob(blob_name, tenant, area, strategy="entity_aware")
        ingested.append({"blob": blob_name, "hybrid_chunks": hybrid["chunks"], "graph_chunks": graph_chunks["chunks"]})
    graph = build_graph(tenant, area)
    return {"tenant_id": tenant, "practice_area": area, "documents": ingested, "graph": graph}


def run_evaluation(hyperparams: dict[str, int] | None = None, workers: int = 4) -> dict[str, Any]:
    """Run every golden question through both pipelines and persist the run."""
    from hybrid_graph import run_graph_query, run_hybrid_query

    golden = load_golden()
    tenant, area = golden["tenant_id"], golden["practice_area"]
    hp = {name: hyperparams.get(name, default) for name, (_, _, default) in HYPERPARAM_BOUNDS.items()} if hyperparams else None
    questions = golden["questions"]

    def run_one(question: dict, pipeline: str) -> dict[str, Any]:
        runner = run_hybrid_query if pipeline == "hybrid" else run_graph_query
        state = runner(question["question"], tenant_id=tenant, practice_area=area, hyperparams=hp)
        return {"pipeline": pipeline, **score_question(question, state)}

    jobs = [(q, p) for q in questions for p in ("hybrid", "graph")]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda job: run_one(*job), jobs))

    per_pipeline = {p: [r for r in results if r["pipeline"] == p] for p in ("hybrid", "graph")}
    report = {
        "run_id": uuid.uuid4().hex[:12],
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "tenant_id": tenant,
        "practice_area": area,
        "hyperparams": hp or {k: v[2] for k, v in HYPERPARAM_BOUNDS.items()},
        "summary": {p: summarise(rows) for p, rows in per_pipeline.items()},
        "per_question": results,
    }
    save_report(report)
    return report


def save_report(report: dict[str, Any]) -> None:
    from azure_store import get_blob_service

    data = json.dumps(report, ensure_ascii=False).encode("utf-8")
    get_blob_service().get_blob_client(container="graph-snapshots", blob=RESULTS_BLOB).upload_blob(data, overwrite=True)


def load_latest_report() -> dict[str, Any] | None:
    from azure_store import get_blob_service
    from azure.core.exceptions import ResourceNotFoundError

    try:
        raw = get_blob_service().get_blob_client(container="graph-snapshots", blob=RESULTS_BLOB).download_blob().readall()
    except ResourceNotFoundError:
        return None
    return json.loads(raw)
