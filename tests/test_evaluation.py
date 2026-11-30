"""Offline tests for the evaluation metrics (no Azure or OpenRouter calls)."""
import json

import evaluation
from evaluation import load_golden, p95, recall_at_k, score_question, summarise


def test_recall_counts_expected_facts_in_context_text():
    contexts = [{"text": "Reviews run quarterly under AC-07."}, {"text": "Owned by the Security Team."}]
    assert recall_at_k(contexts, ["quarterly", "AC-07"]) == 1.0
    assert recall_at_k(contexts, ["quarterly", "annually"]) == 0.5
    assert recall_at_k([], ["quarterly"]) == 0.0


def test_p95_uses_nearest_rank():
    values = list(range(1, 21))  # 1..20
    assert p95(values) == 19
    assert p95([]) == 0.0


def test_score_question_checks_answer_keywords_case_insensitively():
    question = {"id": "q", "type": "single_hop", "question": "x",
                "expected_facts": ["AC-07"], "answer_keywords": ["internal audit"]}
    state = {"answer": "Internal Audit audits it [Source: a | AC-07]", "contexts": [{"text": "AC-07"}],
             "citation_coverage": 0.5, "unknown_citations": [], "stage_ms": {"a": 10.0, "b": 5.0},
             "tokens": {"prompt": 100, "completion": 20}}
    row = score_question(question, state)
    assert row["answer_correct"] is True
    assert row["context_recall_at_k"] == 1.0
    assert row["latency_ms"] == 15.0
    assert row["tokens"] == {"prompt": 100, "completion": 20}


def test_summary_splits_single_and_multi_hop():
    rows = [
        {"type": "single_hop", "context_recall_at_k": 1.0, "faithfulness": 1.0, "answer_correct": True,
         "latency_ms": 100, "tokens": {"prompt": 10, "completion": 5}, "unknown_citations": 0},
        {"type": "multi_hop", "context_recall_at_k": 0.5, "faithfulness": 0.5, "answer_correct": False,
         "latency_ms": 300, "tokens": {"prompt": 20, "completion": 10}, "unknown_citations": 1},
    ]
    s = summarise(rows)
    assert s["single_hop_accuracy"] == 1.0
    assert s["multi_hop_accuracy"] == 0.0
    assert s["context_recall_at_k"] == 0.75
    assert s["total_tokens"] == 45
    assert s["unknown_citations"] == 1


def test_golden_set_is_well_formed():
    golden = load_golden()
    assert golden["tenant_id"] and golden["practice_area"]
    ids = [q["id"] for q in golden["questions"]]
    assert len(ids) == len(set(ids)) >= 6
    for q in golden["questions"]:
        assert q["type"] in {"single_hop", "multi_hop"}
        assert q["expected_facts"] and q["answer_keywords"]


def test_corpus_contains_every_expected_fact():
    text = " ".join(p.read_text(encoding="utf-8") for p in evaluation.CORPUS_DIR.glob("*.md")).lower()
    for q in load_golden()["questions"]:
        for fact in q["expected_facts"]:
            assert fact.lower() in text, f"fact missing from corpus: {fact}"
