"""Offline tests for the reranker integration (a fake scorer stands in for the cross-encoder)."""
import hybrid_graph
from config import settings
from hybrid_graph import WORKFLOW, rerank_contexts


class FakeCrossEncoder:
    def __init__(self, scores):
        self.scores = scores

    def predict(self, pairs, show_progress_bar=False):
        return [self.scores[text] for _, text in pairs]


def _cands():
    return [{"id": "a", "text": "weak"}, {"id": "b", "text": "strong"}, {"id": "c", "text": "medium"}]


def test_disabled_reranker_keeps_input_order(monkeypatch):
    monkeypatch.setattr(settings, "rerank_enabled", False)
    out = rerank_contexts("q", _cands(), keep=2)
    assert [c["id"] for c in out] == ["a", "b"]
    assert "rerank_score" not in out[0]


def test_enabled_reranker_sorts_by_score_and_respects_budget(monkeypatch):
    monkeypatch.setattr(settings, "rerank_enabled", True)
    monkeypatch.setattr(hybrid_graph, "_reranker", lambda: FakeCrossEncoder({"weak": 0.1, "strong": 0.9, "medium": 0.5}))
    out = rerank_contexts("q", _cands(), keep=2)
    assert [c["id"] for c in out] == ["b", "c"]
    assert out[0]["rerank_score"] == 0.9


def test_empty_candidates_return_empty(monkeypatch):
    monkeypatch.setattr(settings, "rerank_enabled", True)
    assert rerank_contexts("q", [], keep=5) == []


def test_workflow_reports_reranker_as_implemented():
    rerank = next(n for n in WORKFLOW["nodes"] if n["id"] == "rerank")
    assert rerank["pipeline"] == "shared" and rerank["stage"] == "rerank"
    assert not any(e["planned"] for e in WORKFLOW["edges"])
