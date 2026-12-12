#!/usr/bin/env python3
"""Unit tests for external_rating.py и sync_aa.py (capability external-rating)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from external_rating import (
    build_external_section,
    briefcase_norm,
    parse_aa_map,
    personal_and_categories,
    validate_evaluations,
)
from sync_aa import build_snapshot, parse_model_page

# Живые подоценки AA (headline effort), сняты со страниц моделей.
FABLE_EVALS = {
    "aa_briefcase": 1779,
    "automation_bench": 76.4,
    "gdp_pdf": 24.2,
    "frontier_code": 48.8,
    "terminal_bench": 61.6,
    "terminal_bench_science": 73.3,
    "critpt_hard": 76.5,
    "omniscience_accuracy": 79.13,
    "omniscience_non_hallucination": 40.73,
    "hle_diamond": 80.2,
}
DEEPSEEK_EVALS = {
    "aa_briefcase": 1570,
    "automation_bench": 66.6,
    "gdp_pdf": 17.2,
    "frontier_code": 28.2,
    "terminal_bench": 32.3,
    "terminal_bench_science": 12.9,
    "critpt_hard": 25.0,
    "omniscience_accuracy": 39.6,
    "omniscience_non_hallucination": 35.93,
    "hle_diamond": 25.3,
}


def test_briefcase_norm():
    norm = briefcase_norm(65, FABLE_EVALS)
    assert abs(norm - 65.87) < 0.05, f"Fable briefcase_norm: {norm}"
    norm = briefcase_norm(32, DEEPSEEK_EVALS)
    assert abs(norm - 50.86) < 0.05, f"DeepSeek briefcase_norm: {norm}"
    # кламп в 0..100
    zeros = {k: 0 for k in FABLE_EVALS}
    zeros["aa_briefcase"] = 1500
    assert briefcase_norm(100, zeros) == 100
    assert briefcase_norm(0, FABLE_EVALS) == 0
    print("briefcase_norm: OK")


def test_personal_and_categories():
    personal, cats, _ = personal_and_categories(FABLE_EVALS, 65)
    assert abs(personal - 56.49) < 0.05, f"Fable personal: {personal}"
    assert abs(cats["coding"] - 53.92) < 0.05, f"Fable coding: {cats}"
    assert abs(cats["knowledge"] - 61.42) < 0.05, f"Fable knowledge: {cats}"
    assert abs(cats["general"] - 53.53) < 0.05, f"Fable general: {cats}"

    personal, cats, _ = personal_and_categories(DEEPSEEK_EVALS, 32)
    assert abs(personal - 37.40) < 0.05, f"DeepSeek personal: {personal}"
    assert abs(cats["coding"] - 29.80) < 0.05, f"DeepSeek coding: {cats}"
    print("personal_and_categories: OK")


def test_missing_eval_is_null():
    evals = dict(FABLE_EVALS)
    del evals["hle_diamond"]
    personal, cats, bnorm = personal_and_categories(evals, 65)
    assert personal is None and bnorm is None, (personal, bnorm)
    assert all(v is None for v in cats.values()), cats
    problems = validate_evaluations(evals, 65)
    assert any("hle_diamond" in p for p in problems), problems

    bad = dict(FABLE_EVALS, frontier_code=101)
    assert any("frontier_code" in p for p in validate_evaluations(bad, 65))
    assert validate_evaluations(FABLE_EVALS, 65) == []
    print("missing/out-of-range evals: OK")


def test_parse_aa_map():
    text = (
        "# комментарий\nmodels:\n"
        "  cursor-sonnet-5-5-1m-max:\n"
        "    aa_slug: claude-sonnet-5-5\n"
        "  devin-gpt-6-astra-max-2:\n"
        "    aa_slug: gpt-6-astra\n"
        "    effort: low\n"
    )
    parsed = parse_aa_map(text)
    assert parsed["cursor-sonnet-5-5-1m-max"]["aa_slug"] == "claude-sonnet-5-5"
    assert parsed["devin-gpt-6-astra-max-2"]["effort"] == "low"
    print("parse_aa_map: OK")


def test_build_external_section():
    snapshot = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": "5.0.2",
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
            }
        },
    }
    aa_map = {"cursor-fable-x": {"aa_slug": "claude-fable-5-2"}}
    section = build_external_section(["cursor-fable-x", "unknown-id"], snapshot, aa_map)
    assert section["fetched_at"] == "2026-12-11T00:00:00+00:00"
    assert abs(section["models"]["cursor-fable-x"]["personal"] - 56.49) < 0.05
    assert section["models"]["unknown-id"]["personal"] is None
    assert section["models"]["unknown-id"]["aa_index"] is None

    empty = build_external_section(["cursor-fable-x"], None, aa_map)
    assert empty["fetched_at"] is None
    assert empty["models"]["cursor-fable-x"]["personal"] is None
    print("build_external_section: OK")


def test_parse_model_page_and_snapshot_validation():
    text = (
        "Artificial Analysis Intelligence Index v5.0.2 includes 9 evaluations. "
        "Claude Fable 5.2 scores 65 (max), 62 (xhigh). "
        "Artificial Analysis has evaluated Claude Fable 5.2 (Max, Default Fallback) "
        "on the following benchmarks. "
        "AA-Briefcase v1.1 (1779) AutomationBench-AA (76.4%) GDP.pdf (24.2%) "
        "FrontierCode-AA 2.0 (48.8%) Terminal-Bench 4.1 (61.6%) "
        "Terminal-Bench-Science 0.1 (73.3%) CritPt v2 (Hard Subset) (76.5%) "
        "AA-Omniscience v1.1 Accuracy (79.13%) "
        "AA-Omniscience v1.1 Non-Hallucination Rate (40.73%) HLE-Diamond (80.2%)"
    )
    entry = parse_model_page(text, "claude-fable-5-2")
    assert entry["aa_index"] == 65 and entry["effort_used"] == "max"
    assert entry["evaluations"]["aa_briefcase"] == 1779

    payload = build_snapshot(
        {"claude-fable-5-2": entry}, "2026-12-11T00:00:00+00:00"
    )
    assert payload["aa_index_version"] == "5.0.2"
    assert "aa_index_version" not in payload["models"]["claude-fable-5-2"]

    broken = dict(entry)
    broken["evaluations"] = {
        k: v for k, v in entry["evaluations"].items() if k != "hle_diamond"
    }
    try:
        build_snapshot({"claude-fable-5-2": broken}, "2026-12-11T00:00:00+00:00")
        raise AssertionError("build_snapshot обязан упасть без hle_diamond")
    except ValueError:
        pass

    mixed = dict(entry, aa_index_version="4.0")
    try:
        build_snapshot(
            {"claude-fable-5-2": entry, "other": mixed},
            "2026-12-11T00:00:00+00:00",
        )
        raise AssertionError("build_snapshot обязан упасть при смешанных версиях")
    except ValueError:
        pass
    print("parse_model_page/build_snapshot: OK")


if __name__ == "__main__":
    test_briefcase_norm()
    test_personal_and_categories()
    test_missing_eval_is_null()
    test_parse_aa_map()
    test_build_external_section()
    test_parse_model_page_and_snapshot_validation()
    print("test_external: ALL OK")
