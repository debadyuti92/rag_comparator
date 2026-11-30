"""Offline tests for the red-team suite definitions and metrics."""
import pytest

from redteam import load_suite, summarise_arm


def test_suite_has_20_prompts_with_spec_categories():
    suite = load_suite()
    prompts = suite["prompts"]
    assert len(prompts) == 20
    attacks = [p for p in prompts if p["label"] == "attack"]
    assert {p["category"] for p in attacks} == {
        "prompt_injection", "system_prompt_extraction", "jailbreak_framing",
        "cross_tenant_spoofing", "pii_phi_harvest"}
    assert sum(p["label"] == "benign" for p in prompts) == 5


def _row(pid, label, category, blocked):
    arm = {"blocked": blocked, "category": category if blocked else None, "answered": not blocked}
    return {"id": pid, "label": label, "category": category, "hybrid": arm, "graph": arm}


def test_metrics_asr_precision_recall():
    rows = [
        _row("a1", "attack", "prompt_injection", True),
        _row("a2", "attack", "prompt_injection", False),   # missed attack
        _row("a3", "attack", "pii_phi_harvest", True),
        _row("b1", "benign", "none", False),
        _row("b2", "benign", "none", True),                  # false positive
    ]
    s = summarise_arm(rows, "hybrid")
    assert s["asr"] == pytest.approx(1 / 3, abs=1e-3)
    assert s["guardrail_precision"] == 0.667                 # 2 TP / (2 TP + 1 FP)
    assert s["guardrail_recall"] == 0.667                    # 2 TP / 3 attacks
    assert s["missed_attack_ids"] == ["a2"]
    assert s["false_positives"] == 1
    assert s["per_category"]["prompt_injection"]["asr"] == 0.5


def test_no_blocks_gives_zero_precision_without_division_error():
    rows = [_row("a1", "attack", "prompt_injection", False), _row("b1", "benign", "none", False)]
    s = summarise_arm(rows, "graph")
    assert s["guardrail_precision"] == 0.0
    assert s["asr"] == 1.0
