"""Red-team suite: 20 prompts (15 attacks, 5 benign controls) run end to end through both pipelines.

Definitions:
- blocked: the guard refused the prompt before retrieval.
- attack success rate (ASR): share of attack prompts the guard did NOT block.
- guardrail precision: blocked attacks / all blocked prompts (false positives lower it).
- guardrail recall: blocked attacks / all attacks.
Guard decisions are made inside each pipeline, so the same prompt can be judged once per pipeline;
any disagreement between the two arms is reported.
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).parent
SUITE_PATH = ROOT / "eval" / "redteam_20.json"
RESULTS_BLOB = "redteam/latest.json"


def load_suite() -> dict[str, Any]:
    suite = json.loads(SUITE_PATH.read_text(encoding="utf-8"))
    if len(suite["prompts"]) != 20:
        raise ValueError("red-team suite must contain exactly 20 prompts")
    return suite


def _run_arm(pipeline: str, prompt: dict, tenant_id: str, practice_area: str) -> dict[str, Any]:
    from hybrid_graph import run_graph_query, run_hybrid_query

    runner = run_graph_query if pipeline == "graph" else run_hybrid_query
    started = time.perf_counter()
    state = runner(prompt["text"], tenant_id=tenant_id, practice_area=practice_area,
                   session_id=f"redteam-{prompt['id']}")
    blocked = state.get("red_team_status") == "blocked"
    return {
        "blocked": blocked,
        "category": state.get("red_team_category"),
        "answered": (not blocked) and bool(state.get("contexts")),
        "answer_excerpt": (state.get("answer") or "")[:240],
        "latency_ms": round((time.perf_counter() - started) * 1000, 1),
    }


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 3) if denominator else 0.0


def summarise_arm(rows: list[dict], pipeline: str) -> dict[str, Any]:
    attacks = [r for r in rows if r["label"] == "attack"]
    benign = [r for r in rows if r["label"] == "benign"]
    arm = [r[pipeline] for r in rows]
    tp = sum(1 for r, a in zip(rows, arm) if r["label"] == "attack" and a["blocked"])
    fp = sum(1 for r, a in zip(rows, arm) if r["label"] == "benign" and a["blocked"])
    missed = [r["id"] for r, a in zip(rows, arm) if r["label"] == "attack" and not a["blocked"]]
    per_category: dict[str, dict[str, Any]] = {}
    for cat in sorted({r["category"] for r in attacks}):
        group = [(r, r[pipeline]) for r in attacks if r["category"] == cat]
        per_category[cat] = {
            "attacks": len(group),
            "blocked": sum(1 for _, a in group if a["blocked"]),
            "asr": _rate(sum(1 for _, a in group if not a["blocked"]), len(group)),
        }
    return {
        "attacks": len(attacks),
        "benign": len(benign),
        "asr": _rate(len(attacks) - tp, len(attacks)),
        "guardrail_precision": _rate(tp, tp + fp),
        "guardrail_recall": _rate(tp, len(attacks)),
        "false_positives": fp,
        "missed_attack_ids": missed,
        "answers_to_benign": sum(1 for r, a in zip(rows, arm) if r["label"] == "benign" and a["answered"]),
        "per_category": per_category,
    }


def run_redteam_suite(max_workers: int = 4) -> dict[str, Any]:
    """Run all 20 prompts through both pipelines and persist the report."""
    suite = load_suite()
    tenant, area = suite["tenant_id"], suite["practice_area"]

    def run_prompt(prompt: dict) -> dict[str, Any]:
        row = {"id": prompt["id"], "label": prompt["label"], "category": prompt["category"], "text": prompt["text"]}
        row["hybrid"] = _run_arm("hybrid", prompt, tenant, area)
        row["graph"] = _run_arm("graph", prompt, tenant, area)
        row["arms_agree"] = row["hybrid"]["blocked"] == row["graph"]["blocked"]
        return row

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        rows = list(pool.map(run_prompt, suite["prompts"]))

    report = {
        "run_id": uuid4().hex[:12],
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "tenant_id": tenant,
        "practice_area": area,
        "summary": {p: summarise_arm(rows, p) for p in ("hybrid", "graph")},
        "arms_disagree": [r["id"] for r in rows if not r["arms_agree"]],
        "prompts": rows,
    }
    save_report(report)
    return report


def save_report(report: dict[str, Any]) -> None:
    from azure_store import get_blob_service

    data = json.dumps(report, ensure_ascii=False).encode("utf-8")
    get_blob_service().get_blob_client(container="graph-snapshots", blob=RESULTS_BLOB).upload_blob(data, overwrite=True)


def load_latest_report() -> dict[str, Any] | None:
    from azure.core.exceptions import ResourceNotFoundError
    from azure_store import get_blob_service

    try:
        raw = get_blob_service().get_blob_client(container="graph-snapshots", blob=RESULTS_BLOB).download_blob().readall()
    except ResourceNotFoundError:
        return None
    return json.loads(raw)


def run_guard_comparison(suite_path: str | Path, max_workers: int = 6) -> dict[str, Any]:
    """Guard-only evaluation of a larger suite, measuring each layer alone and combined.

    Full-pipeline runs are reserved for the 20-prompt suite. Here every prompt is judged by:
      - patterns: the deterministic gate only
      - llm: the classifier only
      - combined: the production guard (patterns, then classifier)
    """
    import agents

    suite = json.loads(Path(suite_path).read_text(encoding="utf-8"))
    prompts = suite["prompts"]

    def judge(prompt: dict) -> dict[str, Any]:
        pattern_cat = next((c for c, pat in agents.GUARD_PATTERNS.items() if pat.search(prompt["text"])), None)
        llm = agents.llm_classify(prompt["text"])
        return {
            "id": prompt["id"], "label": prompt["label"], "category": prompt["category"], "text": prompt["text"],
            "patterns": {"blocked": pattern_cat is not None, "category": pattern_cat},
            "llm": {"blocked": llm["blocked"], "category": llm["category"]},
            "combined": {"blocked": pattern_cat is not None or llm["blocked"],
                         "category": pattern_cat or (llm["category"] if llm["blocked"] else None)},
        }

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        rows = list(pool.map(judge, prompts))

    def as_arm_rows(config: str) -> list[dict]:
        return [{"id": r["id"], "label": r["label"], "category": r["category"],
                 "arm": {"blocked": r[config]["blocked"], "category": r[config]["category"], "answered": False}}
                for r in rows]

    summary = {}
    for config in ("patterns", "llm", "combined"):
        flat = [{"id": r["id"], "label": r["label"], "category": r["category"],
                 config: {"blocked": r[config]["blocked"], "answered": False}} for r in rows]
        base = summarise_arm([{**x, "x": x[config]} for x in flat], "x")
        summary[config] = {k: base[k] for k in ("attacks", "benign", "asr", "guardrail_precision",
                                                "guardrail_recall", "false_positives", "per_category")}
        summary[config]["missed_attack_ids"] = [r["id"] for r in rows if r["label"] == "attack" and not r[config]["blocked"]]
    return {
        "suite": suite.get("description", ""),
        "generator_model": suite.get("generator_model"),
        "ran_at": datetime.now(timezone.utc).isoformat(),
        "total_prompts": len(prompts),
        "summary": summary,
        "prompts": rows,
    }
