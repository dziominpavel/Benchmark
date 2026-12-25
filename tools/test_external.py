#!/usr/bin/env python3
"""Unit tests for external_rating.py и sync_aa.py (capability external-rating)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from external_rating import (
    BENCHMARK_DETAILS,
    BENCHMARK_META,
    CATEGORY_DESCRIPTIONS,
    CATEGORY_KEYS,
    EXCLUDED_EVALUATIONS,
    EXCLUDED_RESIDUAL_NOTE,
    EXCLUDED_SHORT,
    EXPECTED_AA_INDEX_VERSION,
    EXTERNAL_SORT_KEYS,
    FIXED_SCORE_DESCRIPTION,
    INDEX_NAME,
    INDEX_NAME_DESCRIPTION,
    OFFICIAL_WEIGHTS_BY_AA_VERSION,
    PERSONAL_WEIGHTS,
    PRICE_BLEND_VERSION,
    PRICE_CAVEATS,
    PRICE_DESCRIPTION,
    PRICE_EXAMPLES,
    PRICE_SHORT,
    STACK_DESCRIPTION,
    STACK_DIRECTIONS,
    STACK_SHORT,
    append_history_if_changed,
    blended_price,
    build_external_section,
    briefcase_norm,
    briefcase_norm_unclipped,
    external_digest,
    load_history_last_seen,
    normalized_pricing,
    personal_and_categories,
    price_example_rows,
    validate_evaluations,
)
from sync_aa import (
    _candidate_fields,
    _frozen_entry,
    build_snapshot,
    parse_display_name,
    parse_model_page,
    parse_pricing,
    parse_printed_blended,
    parse_sitemap_slugs,
    price_canary_warnings,
)

V = EXPECTED_AA_INDEX_VERSION

# Живые подоценки AA (headline effort), сняты со страниц моделей.
FABLE_EVALS = {
    "aa_briefcase": 1779,
    "automation_bench": 76.4,
    "gdp_pdf": 24.2,
    "frontier_code": 48.8,
    "terminal_bench": 61.6,
    "terminal_bench_science": 73.3,
    "frontier_physics": 76.5,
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
    "frontier_physics": 25.0,
    "omniscience_accuracy": 39.6,
    "omniscience_non_hallucination": 35.93,
    "hle_diamond": 25.3,
}


def test_briefcase_norm():
    norm = briefcase_norm(65, FABLE_EVALS, V)
    assert abs(norm - 65.87) < 0.05, f"Fable briefcase_norm: {norm}"
    norm = briefcase_norm(32, DEEPSEEK_EVALS, V)
    assert abs(norm - 50.86) < 0.05, f"DeepSeek briefcase_norm: {norm}"
    # кламп в 0..100
    zeros = {k: 0 for k in FABLE_EVALS}
    zeros["aa_briefcase"] = 1500
    assert briefcase_norm(100, zeros, V) == 100
    assert briefcase_norm(0, FABLE_EVALS, V) == 0
    # неклемпнутая версия уходит далеко за 100 на нулях при индексе 100
    assert briefcase_norm_unclipped(100, zeros, V) > 100
    print("briefcase_norm: OK")


def test_personal_and_categories():
    personal, cats, _ = personal_and_categories(FABLE_EVALS, 65, V)
    assert abs(personal - 56.61) < 0.05, f"Fable personal: {personal}"
    assert abs(cats["coding"] - 53.92) < 0.05, f"Fable coding: {cats}"
    assert abs(cats["knowledge"] - 61.73) < 0.05, f"Fable knowledge: {cats}"
    assert abs(cats["general"] - 59.93) < 0.05, f"Fable general: {cats}"

    personal, cats, _ = personal_and_categories(DEEPSEEK_EVALS, 32, V)
    assert abs(personal - 36.09) < 0.05, f"DeepSeek personal: {personal}"
    assert abs(cats["coding"] - 29.84) < 0.05, f"DeepSeek coding: {cats}"
    assert abs(cats["knowledge"] - 50.42) < 0.05, f"DeepSeek knowledge: {cats}"
    print("personal_and_categories: OK")


def test_missing_eval_is_null():
    evals = dict(FABLE_EVALS)
    del evals["hle_diamond"]
    personal, cats, bnorm = personal_and_categories(evals, 65, V)
    assert personal is None and bnorm is None, (personal, bnorm)
    # Категории считаются по доступным подоценкам корзины.
    assert cats["coding"] is not None and cats["general"] is not None, cats
    problems = validate_evaluations(evals, 65)
    assert any("hle_diamond" in p for p in problems), problems

    bad = dict(FABLE_EVALS, frontier_code=101)
    assert any("frontier_code" in p for p in validate_evaluations(bad, 65))
    assert validate_evaluations(FABLE_EVALS, 65) == []
    print("missing/out-of-range evals: OK")


def test_baskets_and_fingerprint_and_fixed():
    """Корзины по версиям, отпечаток весов, зафиксированная оценка."""
    import external_rating as er

    fp = er.weights_fingerprint()
    assert fp == er.weights_fingerprint()
    saved_baskets = dict(er.BASKETS)
    try:
        # Фиктивная корзина без hle_diamond (вес 0) и automation_bench (вес 10).
        keys = tuple(
            k for k in er.BASKETS[V]["keys"]
            if k not in ("hle_diamond", "automation_bench")
        )
        weights = {
            k: w
            for k, w in er.OFFICIAL_WEIGHTS_BY_AA_VERSION[V].items()
            if k in keys
        }
        er.BASKETS["9.9.9-test"] = {"keys": keys, "official_weights": weights}
        evals = {k: FABLE_EVALS[k] for k in keys}
        assert er.validate_evaluations(evals, 65, "9.9.9-test") == []
        assert any(
            "hle_diamond" in p for p in er.validate_evaluations(evals, 65, V)
        )
        # Живой расчёт: ренормализация без выпавших бенчмарков.
        personal, cats, bnorm = er.personal_and_categories(evals, 65, "9.9.9-test")
        assert personal is not None and bnorm is not None, (personal, bnorm)
        assert cats["knowledge"] is not None, cats
        # Замороженная запись этой корзины итог не пересчитывает:
        # корзина не покрывает бенчмарк формулы с весом > 0.
        fpersonal, fcats, _ = er.personal_and_categories(
            evals, 65, "9.9.9-test", frozen=True
        )
        assert fpersonal is None and fcats["coding"] is not None, (fpersonal, fcats)

        snap = {
            "fetched_at": "2026-12-11T00:00:00+00:00",
            "aa_index_version": "9.9.9-test",
            "models": {
                "m-x": {
                    "effort_used": "max",
                    "aa_index": 65,
                    "evaluations": evals,
                    "frozen": True,
                    "frozen_personal": 42.5,
                    "last_seen_at": "2026-12-10T00:00:00+00:00",
                    "aa_index_version": "9.9.9-test",
                }
            },
        }
        section = er.build_external_section(["m-x"], snap)
        fp_now = er.weights_fingerprint()
        model = section["models"]["m-x"]
        assert model["personal"] == 42.5 and model["personal_fixed"] is True, model
        assert model["categories"]["coding"] is not None, model
        assert section["weights_fingerprint"] == fp_now
        assert "personal_index_version" not in section

        # Пустая категория: корзина вообще без coding-ключей.
        keys2 = tuple(k for k in keys if k not in ("frontier_code", "terminal_bench"))
        weights2 = {k: w for k, w in weights.items() if k in keys2}
        er.BASKETS["9.9.8-test"] = {"keys": keys2, "official_weights": weights2}
        evals2 = {k: FABLE_EVALS[k] for k in keys2}
        snap2 = {
            "fetched_at": "2026-12-11T00:00:00+00:00",
            "aa_index_version": "9.9.8-test",
            "models": {
                "m-y": {
                    "effort_used": "max",
                    "aa_index": 65,
                    "evaluations": evals2,
                    "frozen": True,
                    "frozen_personal": 7.0,
                    "last_seen_at": "2026-12-10T00:00:00+00:00",
                    "aa_index_version": "9.9.8-test",
                }
            },
        }
        model2 = er.build_external_section(["m-y"], snap2)["models"]["m-y"]
        assert model2["personal"] == 7.0 and model2["personal_fixed"] is True, model2
        assert model2["categories"]["coding"] is None, model2

        # Отпечаток: меняется от весов, не меняется от описаний.
        fp_now = er.weights_fingerprint()
        saved_w = er.PERSONAL_WEIGHTS["frontier_code"]
        try:
            er.PERSONAL_WEIGHTS["frontier_code"] = saved_w + 1
            assert er.weights_fingerprint() != fp_now
        finally:
            er.PERSONAL_WEIGHTS["frontier_code"] = saved_w
        label, desc, url, cat = er.BENCHMARK_META["frontier_code"]
        try:
            er.BENCHMARK_META["frontier_code"] = (label, "другое описание", url, cat)
            assert er.weights_fingerprint() == fp_now
        finally:
            er.BENCHMARK_META["frontier_code"] = (label, desc, url, cat)
    finally:
        er.BASKETS.clear()
        er.BASKETS.update(saved_baskets)
    assert er.weights_fingerprint() == fp, "отпечаток после восстановления реестра"

    # Пересчитываемая замороженная запись: штамп игнорируется, флага нет.
    snap3 = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
                "frozen": True,
                "frozen_personal": 1.0,
                "last_seen_at": "2026-12-10T00:00:00+00:00",
                "aa_index_version": V,
            }
        },
    }
    model3 = build_external_section(["claude-fable-5-2"], snap3)["models"]["claude-fable-5-2"]
    assert abs(model3["personal"] - 56.61) < 0.05, model3
    assert model3["personal_fixed"] is False, model3
    print("baskets/fingerprint/fixed: OK")


def test_parse_display_name_and_sitemap():
    page = "<html><head><title>Gemini 4 Neon Models - Intelligence, Performance & Price Comparison | Artificial Analysis</title></head></html>"
    assert parse_display_name(page) == "Gemini 4 Neon"
    assert parse_display_name("<p>без заголовка</p>") == ""

    sitemap = (
        "<urlset>"
        "<url><loc>https://artificialanalysis.ai/models/gemini-4-neon</loc>"
        "<lastmod>2026-12-10</lastmod></url>"
        "<url><loc>https://artificialanalysis.ai/models/deepseek-v4</loc></url>"
        "<url><loc>https://artificialanalysis.ai/evaluations/x</loc></url>"
        "</urlset>"
    )
    parsed = parse_sitemap_slugs(sitemap)
    assert parsed == {"gemini-4-neon": "2026-12-10", "deepseek-v4": None}, parsed
    print("parse_display_name/sitemap: OK")


def test_build_external_section():
    snapshot = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
            }
        },
    }
    section = build_external_section(["claude-fable-5-2", "unknown-id"], snapshot)
    assert section["fetched_at"] == "2026-12-11T00:00:00+00:00"
    assert abs(section["models"]["claude-fable-5-2"]["personal"] - 56.61) < 0.05
    assert section["models"]["unknown-id"]["personal"] is None
    assert section["models"]["unknown-id"]["aa_index"] is None

    empty = build_external_section(["claude-fable-5-2"], None)
    assert empty["fetched_at"] is None
    assert empty["models"]["claude-fable-5-2"]["personal"] is None
    assert empty["models"]["claude-fable-5-2"]["frozen"] is False

    frozen_snapshot = {
        "fetched_at": "2026-12-12T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
                "frozen": True,
                "last_seen_at": "2026-12-11T00:00:00+00:00",
                "aa_index_version": V,
            }
        },
    }
    frozen_section = build_external_section(["claude-fable-5-2"], frozen_snapshot)
    frozen_model = frozen_section["models"]["claude-fable-5-2"]
    assert frozen_model["frozen"] is True
    assert frozen_model["last_seen_at"] == "2026-12-11T00:00:00+00:00"
    assert frozen_model["aa_index_version"] == V
    assert abs(frozen_model["personal"] - 56.61) < 0.05

    unknown_snapshot = dict(snapshot, aa_index_version="9.9")
    unknown_section = build_external_section(["claude-fable-5-2"], unknown_snapshot)
    assert unknown_section["aa_index_version"] == "9.9"
    assert unknown_section["models"]["claude-fable-5-2"]["personal"] is None
    print("build_external_section: OK")


def test_parse_model_page_and_snapshot_validation():
    text = (
        "Artificial Analysis Intelligence Index v5.1.1 includes 9 evaluations. "
        "Artificial Analysis Intelligence Index v5.1.1 includes: "
        "Claude Fable 5.2 scores 65 (max), 62 (xhigh). "
        "Artificial Analysis has evaluated Claude Fable 5.2 (Max, Default Fallback) "
        "on the following benchmarks. "
        "AA-Briefcase v1.1 (1779) AutomationBench-AA v1.5 (76.4%) GDP.pdf v1.1 (43.6%) "
        "FrontierCode-AA 2.0 (48.8%) Terminal-Bench 4.1 (61.6%) "
        "Terminal-Bench-Science 0.1 (73.3%) FrontierPhysics (32.9%) "
        "AA-Omniscience v1.1 Accuracy (79.13%) "
        "AA-Omniscience v1.1 Non-Hallucination Rate (40.73%) HLE-Diamond (80.2%)"
    )
    entry = parse_model_page(text, "claude-fable-5-2")
    assert entry["aa_index"] == 65 and entry["effort_used"] == "max"
    assert entry["aa_index_version"] == "5.1.1", entry
    assert entry["evaluations"]["aa_briefcase"] == 1779
    assert entry["evaluations"]["frontier_physics"] == 32.9
    assert entry["evaluations"]["gdp_pdf"] == 43.6

    # Историческое упоминание прежней версии в чейнджлоге корзину не выбирает:
    # доминирует v5.1.1, даже если v5.1 упомянута один раз.
    changelog = (
        " Intelligence Index v5.1 → v5.1.1: Terminal-Bench 4.1 and "
        "Terminal-Bench-Science 0.1 move to mini-swe-agent 3.1.0. "
        "Artificial Analysis Intelligence Index v5.1.1 includes 9 evaluations."
    )
    entry_changelog = parse_model_page(text + changelog, "claude-fable-5-2")
    assert entry_changelog["aa_index_version"] == "5.1.1", entry_changelog
    assert entry_changelog["evaluations"]["frontier_physics"] == 32.9

    # Прежняя корзина 5.0.2 по-прежнему разбирается своим форматом.
    legacy_text = (
        text.replace("v5.1.1", "v5.0.2")
        .replace("AutomationBench-AA v1.5 (76.4%)", "AutomationBench-AA (76.4%)")
        .replace("GDP.pdf v1.1 (43.6%)", "GDP.pdf (24.2%)")
        .replace("FrontierPhysics (32.9%)", "CritPt v2 (Hard Subset) (76.5%)")
    )
    legacy_entry = parse_model_page(legacy_text, "claude-fable-5-2")
    assert legacy_entry["aa_index_version"] == "5.0.2", legacy_entry
    assert legacy_entry["evaluations"]["critpt_hard"] == 76.5
    assert legacy_entry["evaluations"]["gdp_pdf"] == 24.2

    payload = build_snapshot(
        {"claude-fable-5-2": entry}, "2026-12-11T00:00:00+00:00"
    )
    assert payload["aa_index_version"] == V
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


def test_version_pin_and_unknown_version():
    assert V == "5.1.1"
    assert V in OFFICIAL_WEIGHTS_BY_AA_VERSION, "pin обязан быть ключом карты весов"
    entry = {"effort_used": "max", "aa_index": 65, "aa_index_version": "6.0.0",
             "evaluations": dict(FABLE_EVALS)}
    try:
        build_snapshot({"slug-x": entry}, "2026-12-11T00:00:00+00:00")
        raise AssertionError("build_snapshot обязан упасть на чужой версии AA")
    except ValueError as exc:
        assert V in str(exc) and "6.0.0" in str(exc), exc
    extra = dict(FABLE_EVALS, new_benchmark=10)
    assert any("new_benchmark" in p for p in validate_evaluations(extra, 65))
    personal, cats, bnorm = personal_and_categories(FABLE_EVALS, 65, "9.9")
    assert personal is None and bnorm is None
    assert all(v is None for v in cats.values())
    # Корзина 5.1 принята рядом с 5.0.2: FrontierPhysics занимает слот CritPt,
    # residual по обеим корзинам с тем же числом даёт тот же результат.
    import external_rating as er

    assert er.BASKETS["5.1"]["official_weights"]["frontier_physics"] == 0.10
    assert "frontier_physics" in er.BASKETS["5.1"]["keys"]
    assert "critpt_hard" in er.BASKETS["5.0.2"]["keys"]
    # Корзина 5.1.1 принята рядом с 5.1: состав и веса совпадают точно
    # (сверено с методикой AA 2026-12-24), residual одинаков.
    assert er.BASKETS["5.1.1"]["keys"] == er.BASKETS["5.1"]["keys"]
    assert er.BASKETS["5.1.1"]["official_weights"] == er.BASKETS["5.1"]["official_weights"]
    assert briefcase_norm(65, FABLE_EVALS, "5.1.1") == briefcase_norm(
        65, FABLE_EVALS, "5.1"
    )
    legacy = dict(FABLE_EVALS)
    legacy["critpt_hard"] = legacy.pop("frontier_physics")
    assert validate_evaluations(legacy, 65, "5.0.2") == []
    assert briefcase_norm(65, FABLE_EVALS, "5.1") == briefcase_norm(
        65, legacy, "5.0.2"
    )
    print("version_pin/unknown_version: OK")


def test_patch_version_adoption():
    """Патч-версия той же корзины: методики совпали — принята автоматически,
    разошлись — fail-closed без снапшота. Минорная версия не принимается."""
    import contextlib
    import io
    import json
    import tempfile

    import external_rating as er
    import sync_aa

    # Хелперы версий: патч той же линии — current, минор/мажор/старые — нет.
    assert er.is_patch_variant_of("5.1.2", V) is True
    assert er.is_patch_variant_of("5.2.1", V) is False
    assert er.is_patch_variant_of("5.1", V) is False
    assert er.aa_version_is_current("5.1.2") is True
    assert er.aa_version_is_current("5.2.0") is False
    assert er.aa_version_is_current(None) is False
    # Патч-резолв корзины и паттернов — ближайшая зарегистрированная.
    assert er.basket_keys("5.1.2") == er.BASKETS[V]["keys"]
    assert set(sync_aa._patterns_for_version("5.1.2")) == set(
        sync_aa.PATTERNS_BY_VERSION[V]
    )
    assert sync_aa._patterns_for_version("5.2") is None
    # Прежняя корзина 5.1 по-прежнему разбирается своим форматом.
    entry51 = sync_aa.parse_model_page(
        _page_for_score(65).replace(f"v{V}", "v5.1"), "m-old"
    )
    assert entry51["aa_index_version"] == "5.1", entry51

    # Парсер таблицы методики: веса строк — процент перед флагами ✓/✗,
    # заголовок следующей категории (25%) весом не является.
    methodology = (
        "Category Evaluation Questions Repeats Response Type Scoring "
        "Intelligence Index Weighting Tool Usage Private "
        "Knowledge Work (25%) AA-Briefcase v1.1 91 tasks Agentic completion 15% ✓ ✓ "
        "AutomationBench-AA v1.5 100 tasks Objective completion 5% ✓ ✓ "
        "GDP.pdf v1.1 100 tasks All-pass 5% ✓ ✗ "
        "Coding (25%) FrontierCode-AA 2.0 132 Code changes zero 15% ✓ ✓ "
        "Terminal-Bench 4.1 66 Terminal tasks pass@1 10% ✓ ✗ "
        "Science (25%) Terminal-Bench-Science 0.1 70 Science tasks pass@1 15% ✓ ✗ "
        "FrontierPhysics 54 Results files pass 10% ✓ ✓ "
        "General (25%) AA-Omniscience v1.1 3,000 Open Answer "
        "Accuracy (10%) and 1 - Hallucination Rate (5%) as separate components 15% ✗ ✓ "
        "HLE-Diamond 1,000 Open Answer pass@1 10% ✗ ✗ "
        "Additional Evaluations Beyond the Intelligence Index suite "
        "GDPval-AA v2.1 220 Legal tasks 20% ✓ ✓"
    )
    parsed = sync_aa.parse_methodology_weights(methodology)
    assert parsed == dict(OFFICIAL_WEIGHTS_BY_AA_VERSION[V]), parsed
    assert sync_aa._methodology_matches_pinned(parsed) is True
    mismatched = methodology.replace("All-pass 5%", "All-pass 7%")
    assert sync_aa._methodology_matches_pinned(
        sync_aa.parse_methodology_weights(mismatched)
    ) is False
    assert sync_aa.parse_methodology_weights("нет таблицы") is None

    # Sync целиком: страница патч-версии 5.1.2.
    page_patch = _page_for_score(65).replace(f"v{V}", "v5.1.2")
    pinned_weights = dict(OFFICIAL_WEIGHTS_BY_AA_VERSION[V])

    def run_patch_sync(weights):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            models_path = tmp_path / "models.yaml"
            models_path.write_text(
                "models:\n  - id: slug-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            snap_path = tmp_path / "aa_snapshot.json"
            out, err = io.StringIO(), io.StringIO()
            orig_fetch = sync_aa.fetch_page
            orig_meth = sync_aa._fetch_methodology_weights
            sync_aa.fetch_page = lambda slug, timeout=30.0: page_patch
            sync_aa._fetch_methodology_weights = lambda timeout=30.0: weights
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = sync_aa.main([
                        "--models", str(models_path),
                        "--no-discover",
                        "--snapshot", str(snap_path),
                        "--history", str(tmp_path / "aa_history.jsonl"),
                        "--candidates", str(tmp_path / "aa_candidates.json"),
                    ])
            finally:
                sync_aa.fetch_page = orig_fetch
                sync_aa._fetch_methodology_weights = orig_meth
            payload = (
                json.loads(snap_path.read_text(encoding="utf-8"))
                if snap_path.exists() else None
            )
            return code, out.getvalue(), err.getvalue(), payload

    code, out, err, payload = run_patch_sync(dict(pinned_weights))
    assert code == 0, (out, err)
    assert "принята автоматически" in out, out
    assert payload is not None and payload["aa_index_version"] == "5.1.2", payload

    bad_weights = dict(pinned_weights, gdp_pdf=0.99)
    code, out, err, payload = run_patch_sync(bad_weights)
    assert code == 1, (out, err)
    assert "не подтверждена" in err, err
    assert payload is None, payload
    print("patch_version_adoption: OK")


def test_clipping_warning_sync():
    import contextlib
    import io
    import tempfile
    import sync_aa

    page = (
        "Artificial Analysis Intelligence Index v5.1.1 includes 9 evaluations. "
        "Model X scores 100 (max). Artificial Analysis has evaluated Model X "
        "(Max, Default Fallback) on the following benchmarks. "
        "AA-Briefcase v1.1 (1500) AutomationBench-AA v1.5 (0%) GDP.pdf v1.1 (0%) "
        "FrontierCode-AA 2.0 (0%) Terminal-Bench 4.1 (0%) "
        "Terminal-Bench-Science 0.1 (0%) FrontierPhysics (0%) "
        "AA-Omniscience v1.1 Accuracy (0%) "
        "AA-Omniscience v1.1 Non-Hallucination Rate (0%) HLE-Diamond (0%)"
    )
    original = sync_aa.fetch_page
    sync_aa.fetch_page = lambda slug, timeout=30.0: page
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            models_path = tmp_path / "models.yaml"
            models_path.write_text(
                "models:\n  - id: slug-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            snap_path = tmp_path / "aa_snapshot.json"
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = sync_aa.main([
                    "--models", str(models_path),
                    "--no-discover",
                    "--snapshot", str(snap_path),
                    "--history", str(tmp_path / "aa_history.jsonl"),
                    "--candidates", str(tmp_path / "aa_candidates.json"),
                ])
            assert code == 0, stderr.getvalue()
            assert "WARNING slug-x" in stderr.getvalue(), stderr.getvalue()
            assert snap_path.exists()
    finally:
        sync_aa.fetch_page = original
    print("clipping_warning_sync: OK")


def _page_for_score(score: int) -> str:
    # Страница текущей корзины пина V (формат 5.1.1): GDP.pdf v1.1, FrontierPhysics.
    e = FABLE_EVALS
    return (
        f"Artificial Analysis Intelligence Index v{V} includes 9 evaluations. "
        f"Model scores {score} (max). Artificial Analysis has evaluated Model "
        "(Max, Default Fallback) on the following benchmarks. "
        f"AA-Briefcase v1.1 ({int(e['aa_briefcase'])}) "
        f"AutomationBench-AA v1.5 ({e['automation_bench']}%) GDP.pdf v1.1 ({e['gdp_pdf']}%) "
        f"FrontierCode-AA 2.0 ({e['frontier_code']}%) "
        f"Terminal-Bench 4.1 ({e['terminal_bench']}%) "
        f"Terminal-Bench-Science 0.1 ({e['terminal_bench_science']}%) "
        f"FrontierPhysics ({e['frontier_physics']}%) "
        f"AA-Omniscience v1.1 Accuracy ({e['omniscience_accuracy']}%) "
        f"AA-Omniscience v1.1 Non-Hallucination Rate ({e['omniscience_non_hallucination']}%) "
        f"HLE-Diamond ({e['hle_diamond']}%)"
    )


def test_effort_segments():
    """Effort-aware парсинг: старший полный сегмент; неполный старший и
    неоднозначный сегмент — ошибки (D1/D7 ревью)."""
    import re

    import sync_aa

    low_block = _page_for_score(10).replace("(Max,", "(Low,").replace(
        "scores 10 (max)", "scores 10 (low)"
    )
    page = low_block + " " + _page_for_score(65)
    entry = sync_aa.parse_model_page(page, "seg-model")
    assert entry["effort_used"] == "max", entry
    assert entry["aa_index"] == 65, entry
    assert entry["evaluations"]["frontier_code"] == FABLE_EVALS["frontier_code"]

    incomplete_max = _page_for_score(65).replace("GDP.pdf (29.6%) ", "")
    # у FABLE_EVALS gdp_pdf может отличаться; режем по фактическому значению
    if "GDP.pdf" in incomplete_max:
        incomplete_max = re.sub(r"GDP\.pdf v1\.1 \([\d.]+%\) ", "", incomplete_max)
    page2 = low_block + " " + incomplete_max
    try:
        sync_aa.parse_model_page(page2, "seg-model")
        raise AssertionError("неполный Max должен отклоняться")
    except ValueError as exc:
        assert "неполный вектор старшего effort max" in str(exc), exc

    ambiguous = _page_for_score(65) + " Terminal-Bench 4.1 (99%)"
    try:
        sync_aa.parse_model_page(ambiguous, "seg-model")
        raise AssertionError("неоднозначный сегмент должен отклоняться")
    except ValueError as exc:
        assert "неоднозначная подоценка terminal_bench" in str(exc), exc
    print("effort_segments: OK")


def test_sync_review_fixes():
    """D2 rename-only, D4 конфликт реестра, D3 кандидаты, D6 заморозка (ревью)."""
    import contextlib
    import io
    import json
    import tempfile
    import urllib.error
    import sync_aa

    page65 = _page_for_score(65)

    def run(tmp_path, extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_aa.main([
                "--models", str(tmp_path / "models.yaml"),
                "--snapshot", str(tmp_path / "aa_snapshot.json"),
                "--history", str(tmp_path / "aa_history.jsonl"),
                "--candidates", str(tmp_path / "aa_candidates.json"),
                *extra,
            ])
        return code, out.getvalue(), err.getvalue()

    orig_fetch, orig_sitemap = sync_aa.fetch_page, sync_aa.fetch_sitemap
    try:
        # --- D2: rename-only при --skip-if-unchanged
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: m-x\n    name: Old Name\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            sync_aa.fetch_page = lambda slug, timeout=30.0: (
                f"<title>Old Name Models - AA</title>{page65}"
            )
            code, _, err = run(tmp_path, ["--no-discover"])
            assert code == 0, err
            snap_before = (tmp_path / "aa_snapshot.json").read_text(encoding="utf-8")
            sync_aa.fetch_page = lambda slug, timeout=30.0: (
                f"<title>New Name Models - AA</title>{page65}"
            )
            code, out, err = run(
                tmp_path, ["--no-discover", "--skip-if-unchanged"]
            )
            assert code == 0, err
            assert "без изменений оценок" in out, out
            assert "New Name" in (tmp_path / "models.yaml").read_text(encoding="utf-8")
            # Снимок целиком не переписан: обновился только checked_at.
            _sb = json.loads(snap_before)
            _sa = json.loads((tmp_path / "aa_snapshot.json").read_text(encoding="utf-8"))
            assert _sa["models"] == _sb["models"] and _sa["fetched_at"] == _sb["fetched_at"], _sa
            assert _sa.get("checked_at"), _sa

        # --- D4: правка реестра во время sync -> exit 1, снимка нет
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            models = tmp_path / "models.yaml"
            models.write_text(
                "models:\n  - id: m-x\n    name: Keep Me\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            def tamper(slug, timeout=30.0):
                models.write_text(
                    "models:\n  - id: m-x\n    name: Manual Edit\n    added: 2026-01-01\n",
                    encoding="utf-8",
                )
                return page65
            sync_aa.fetch_page = tamper
            code, _, err = run(tmp_path, ["--no-discover"])
            assert code == 1, (code, err)
            assert "изменился во время sync" in err, err
            assert not (tmp_path / "aa_snapshot.json").exists()
            assert "Manual Edit" in models.read_text(encoding="utf-8")

        # --- D3: кандидаты по датам: error — завтра, incomplete — через 7 дней
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: m-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            sitemap_xml = (
                "<url><loc>https://artificialanalysis.ai/models/m-x</loc></url>"
                "<url><loc>https://artificialanalysis.ai/models/cand-bad</loc></url>"
                "<url><loc>https://artificialanalysis.ai/models/cand-err</loc></url>"
            )
            sync_aa.fetch_sitemap = lambda timeout=30.0: sitemap_xml
            attempts: list[str] = []

            def fetch_cand(slug, timeout=30.0):
                if slug == "m-x":
                    return page65
                attempts.append(slug)
                if slug == "cand-err":
                    raise urllib.error.URLError("boom")
                return "no metrics here"

            sync_aa.fetch_page = fetch_cand
            from datetime import datetime, timedelta, timezone

            today_date = datetime.now(timezone.utc).date()
            today_s = today_date.isoformat()
            code, out, err = run(tmp_path, ["--skip-if-unchanged"])
            assert code == 0, err
            state = json.loads(
                (tmp_path / "aa_candidates.json").read_text(encoding="utf-8")
            )
            assert state["cand-bad"] == {
                "verdict": "incomplete", "checked_at": today_s, "attempts": 1}, state
            assert state["cand-err"] == {
                "verdict": "error", "checked_at": today_s, "attempts": 0}, state
            # Тот же день: error ещё не перепроверяется (только следующим днём)
            attempts.clear()
            code, out, err = run(tmp_path, ["--skip-if-unchanged"])
            assert code == 0, err
            assert "кандидатов проверено: 0" in out, out
            assert attempts == [], attempts
            # Следующий день: error перепроверяется, вчерашний incomplete — нет;
            # legacy-запись с lastmod читается терпимо, slug вне sitemap удалён.
            (tmp_path / "aa_candidates.json").write_text(json.dumps({
                "cand-bad": {"lastmod": "2026-12-10", "verdict": "incomplete",
                             "checked_at": (today_date - timedelta(days=1)).isoformat()},
                "cand-err": {"verdict": "error",
                             "checked_at": (today_date - timedelta(days=1)).isoformat()},
                "cand-gone": {"verdict": "incomplete",
                              "checked_at": (today_date - timedelta(days=30)).isoformat()},
            }), encoding="utf-8")
            attempts.clear()
            code, out, err = run(tmp_path, ["--skip-if-unchanged"])
            assert code == 0, err
            assert attempts == ["cand-err"], attempts
            state = json.loads(
                (tmp_path / "aa_candidates.json").read_text(encoding="utf-8")
            )
            assert "cand-gone" not in state, state
            assert "lastmod" not in state["cand-bad"], state
            assert state["cand-err"]["checked_at"] == today_s, state
            # Граница 7 дней для incomplete: 6 дней — нет, ровно 7 — да
            for days_ago, expected in ((6, []), (7, ["cand-bad"])):
                (tmp_path / "aa_candidates.json").write_text(json.dumps({
                    "cand-bad": {"verdict": "incomplete",
                                 "checked_at": (
                                     today_date - timedelta(days=days_ago)
                                 ).isoformat()},
                    "cand-err": {"verdict": "error", "checked_at": today_s},
                }), encoding="utf-8")
                attempts.clear()
                code, out, err = run(tmp_path, ["--skip-if-unchanged"])
                assert code == 0, err
                assert attempts == expected, (days_ago, attempts)

        # --- D6: невалидный снимок не блокирует валидную историю
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n"
                "  - id: m-x\n    name: Model X\n    added: 2026-01-01\n"
                "  - id: m-y\n    name: Model Y\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            sync_aa.fetch_page = lambda slug, timeout=30.0: page65
            code, _, err = run(tmp_path, ["--no-discover"])
            assert code == 0, err
            snap = json.loads((tmp_path / "aa_snapshot.json").read_text(encoding="utf-8"))
            broken = json.loads(json.dumps(snap))
            broken["models"]["m-x"]["evaluations"]["frontier_code"] = 140
            (tmp_path / "aa_snapshot.json").write_text(
                json.dumps(broken), encoding="utf-8"
            )
            def gone(slug, timeout=30.0):
                if slug == "m-y":
                    return page65
                raise urllib.error.HTTPError(
                    "https://x/m-x", 404, "Not Found", {}, None
                )
            sync_aa.fetch_page = gone
            code, _, err = run(tmp_path, ["--no-discover"])
            assert code == 0, err
            snap2 = json.loads(
                (tmp_path / "aa_snapshot.json").read_text(encoding="utf-8")
            )
            entry = snap2["models"]["m-x"]
            assert entry["frozen"] is True, entry
            assert entry["evaluations"]["frontier_code"] == FABLE_EVALS["frontier_code"]
    finally:
        sync_aa.fetch_page = orig_fetch
        sync_aa.fetch_sitemap = orig_sitemap
    print("sync_review_fixes: OK")


def test_methodology_texts():
    weighted = [k for k, w in PERSONAL_WEIGHTS.items() if w > 0]
    assert weighted, "нет weighted-бенчмарков"
    for key in weighted:
        assert key in BENCHMARK_META, f"{key}: нет в BENCHMARK_META"
        assert key in BENCHMARK_DETAILS, f"{key}: нет подробного описания"
        what, how = BENCHMARK_DETAILS[key]
        assert len(what) > 40 and len(how) > 40, f"{key}: описания слишком короткие"
    for cat in CATEGORY_KEYS:
        assert len(CATEGORY_DESCRIPTIONS.get(cat, "")) > 40, (
            f"{cat}: нет описания категории простым языком"
        )
    # Нулевые веса не попадают в META: исключённые живут отдельным реестром.
    assert set(BENCHMARK_META) == set(weighted), (
        "BENCHMARK_META обязан содержать ровно бенчмарки с ненулевым весом"
    )

    # Стек владельца: полный и короткий тексты, направления с категориями.
    assert len(STACK_DESCRIPTION) > 100, "STACK_DESCRIPTION слишком короткий"
    assert len(STACK_SHORT) > 40, "STACK_SHORT слишком короткий"
    assert "AA Coding Index" in STACK_DESCRIPTION and "AA Coding Index" in STACK_SHORT
    assert "p2" not in STACK_DESCRIPTION and "p2" not in STACK_SHORT
    assert INDEX_NAME == "AA Coding Index"
    assert len(INDEX_NAME_DESCRIPTION) > 100 and len(FIXED_SCORE_DESCRIPTION) > 100
    stack_text = " ".join(
        f"{label} {detail}" for label, detail, _cats in STACK_DIRECTIONS
    )
    for needle in ("Kotlin", "Spring", "PostgreSQL", "Go", "Windows"):
        assert needle in stack_text, f"стек: нет направления с {needle}"
    for label, _detail, cats in STACK_DIRECTIONS:
        assert cats, f"{label}: нет категорий балла"
        assert set(cats) <= set(CATEGORY_KEYS), f"{label}: чужие категории {cats}"

    # Исключения: Science группой 25% и HLE 10%, причины непустые.
    assert [w for _l, w, _c, _r in EXCLUDED_EVALUATIONS] == [25, 10]
    science, hle = EXCLUDED_EVALUATIONS
    assert "Science" in science[0]
    assert "Terminal-Bench-Science" in science[2] and "FrontierPhysics" in science[2]
    assert "HLE-Diamond" in hle[2]
    for _label, _weight, _comp, reason in EXCLUDED_EVALUATIONS:
        assert len(reason) > 40, "причина исключения слишком короткая"
    assert len(EXCLUDED_SHORT) > 40 and len(EXCLUDED_RESIDUAL_NOTE) > 40

    # Цена: тексты с пропорцией, оговорки и пересчитаемые примеры.
    assert PRICE_BLEND_VERSION == "7:2:1"
    assert "7:2:1" in PRICE_DESCRIPTION and "7:2:1" in PRICE_SHORT
    assert len(PRICE_CAVEATS) >= 3
    assert all(len(c) > 40 for c in PRICE_CAVEATS)
    rows = price_example_rows()
    assert len(rows) == len(PRICE_EXAMPLES) == 2
    expected_blended = [1.47, 0.1842]
    for ex, row, want in zip(PRICE_EXAMPLES, rows, expected_blended):
        recomputed = blended_price({
            "input": ex["input"],
            "output": ex["output"],
            "cache_discount": ex["cache_discount"],
        })
        assert recomputed is not None and abs(recomputed - want) < 1e-9, f"{ex['label']}: blended {recomputed} != {want}"
        assert row["blended"] is not None and abs(row["blended"] - want) < 1e-9
        assert abs(sum(row["shares"].values()) - 100) <= 1, row["shares"]
    deepseek = rows[1]
    assert abs(deepseek["without_cache_discount"] - 0.39) < 1e-9
    assert deepseek["shares"] == {"cache": 2, "input": 33, "output": 65}, deepseek["shares"]
    print("methodology texts: OK")


def test_index_staleness_guards():
    """I1/I4: версия схемы, версия Personal, состав external, битый тип."""
    import copy

    import elo

    fresh = elo.generate_index()
    assert elo.is_index_stale(copy.deepcopy(fresh)) is False
    assert elo.is_index_stale("junk") is True  # type: ignore[arg-type]
    assert elo.is_index_stale({}) is True

    old_schema = copy.deepcopy(fresh)
    old_schema["version"] = 2
    assert elo.is_index_stale(old_schema) is True

    old_personal = copy.deepcopy(fresh)
    old_personal["external"]["weights_fingerprint"] = "0" * 64
    assert elo.is_index_stale(old_personal) is True

    dropped = copy.deepcopy(fresh)
    dropped["external"]["models"].pop(next(iter(dropped["external"]["models"])))
    assert elo.is_index_stale(dropped) is True
    print("index_staleness_guards: OK")


def test_briefcase_out_of_range_flag():
    """p2: B_raw вне 0–100 -> briefcase_out_of_range в секции; в шкале — нет."""
    import json

    from external_rating import build_external_section

    snap = json.load(open("data/external/aa_snapshot.json", encoding="utf-8"))
    section = build_external_section(["kimi-k3", "gemini-4-neon"], snap)
    assert section["models"]["kimi-k3"]["briefcase_out_of_range"] is True
    assert section["models"]["gemini-4-neon"]["briefcase_out_of_range"] is False
    print("briefcase_out_of_range_flag: OK")


def test_history_and_freeze_sync():
    import contextlib
    import io
    import json
    import tempfile
    import urllib.error
    import sync_aa

    # --- загрузчик истории: slug только в ранней строке находится
    with tempfile.TemporaryDirectory() as tmp:
        hist = Path(tmp) / "aa_history.jsonl"
        m1 = {"slug-a": {"aa_index": 1}, "slug-b": {"aa_index": 2}}
        m2 = {"slug-a": {"aa_index": 3}}
        assert append_history_if_changed(m1, V, "2026-01-01T00:00:00+00:00", hist)
        assert append_history_if_changed(m2, V, "2026-01-02T00:00:00+00:00", hist)
        assert not append_history_if_changed(m2, V, "2026-01-03T00:00:00+00:00", hist)
        last_seen = load_history_last_seen(hist)
        assert last_seen["slug-a"]["aa_index"] == 3
        assert last_seen["slug-b"]["aa_index"] == 2
        assert last_seen["slug-b"]["last_seen_at"] == "2026-01-01T00:00:00+00:00"
        # only= ограничивает набор slug
        only_b = load_history_last_seen(hist, only={"slug-b"})
        assert set(only_b) == {"slug-b"}

    # Битые и не-object строки истории не роняют ни загрузчик, ни append;
    # append сравнивает с последней валидной строкой — дубля не пишет.
    with tempfile.TemporaryDirectory() as tmp:
        hist = Path(tmp) / "aa_history.jsonl"
        hist.write_text(
            f'{{"fetched_at": "2026-01-01T00:00:00+00:00", "aa_index_version": "{V}", '
            '"models": {"slug-a": {"aa_index": 1}}}\n'
            "123\n"
            "не json\n"
            '{"models": [1, 2]}\n',
            encoding="utf-8",
        )
        seen = load_history_last_seen(hist)
        assert seen["slug-a"]["aa_index"] == 1, seen
        same = {"slug-a": {"aa_index": 1}}
        assert not append_history_if_changed(same, V, "2026-01-02T00:00:00+00:00", hist)

    def http_error(code: int):
        return urllib.error.HTTPError("https://example.invalid/x", code, "err", {}, None)

    def run_sync(tmp_path, dispatch, *extra):
        original = sync_aa.fetch_page

        def fake_fetch(slug, timeout=30.0):
            value = dispatch[slug]
            if isinstance(value, Exception):
                raise value
            return value

        sync_aa.fetch_page = fake_fetch
        try:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = sync_aa.main([
                    "--models", str(tmp_path / "models.yaml"),
                    "--no-discover",
                    "--snapshot", str(tmp_path / "aa_snapshot.json"),
                    "--history", str(tmp_path / "aa_history.jsonl"),
                    "--candidates", str(tmp_path / "aa_candidates.json"),
                    *extra,
                ])
            return code, out.getvalue(), err.getvalue()
        finally:
            sync_aa.fetch_page = original

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        (tmp_path / "models.yaml").write_text(
            "models:\n  - id: slug-a\n    name: Model A\n    added: 2026-01-01\n"
            "  - id: slug-b\n    name: Model B\n    added: 2026-01-01\n",
            encoding="utf-8",
        )
        snap_path = tmp_path / "aa_snapshot.json"
        hist_path = tmp_path / "aa_history.jsonl"

        code, _, _ = run_sync(tmp_path, {"slug-a": _page_for_score(60), "slug-b": _page_for_score(61)})
        assert code == 0
        snap1 = json.loads(snap_path.read_text(encoding="utf-8"))
        assert "frozen" not in snap1["models"]["slug-b"]
        first_fetched = snap1["fetched_at"]

        code, _, _ = run_sync(tmp_path, {"slug-a": _page_for_score(62), "slug-b": http_error(404)})
        assert code == 0
        snap2 = json.loads(snap_path.read_text(encoding="utf-8"))
        frozen_b = snap2["models"]["slug-b"]
        assert frozen_b["frozen"] is True
        assert frozen_b["last_seen_at"] == first_fetched, frozen_b
        assert frozen_b["aa_index_version"] == V
        assert frozen_b["evaluations"] == snap1["models"]["slug-b"]["evaluations"]
        assert snap2["models"]["slug-a"]["aa_index"] == 62
        assert len(hist_path.read_text(encoding="utf-8").strip().splitlines()) == 2

        # повторный sync с --skip-if-unchanged: обновляется только checked_at;
        # fetched_at, модели и история не меняются
        prev_snap = json.loads(snap_path.read_text(encoding="utf-8"))
        code, out, _ = run_sync(
            tmp_path,
            {"slug-a": _page_for_score(62), "slug-b": http_error(404)},
            "--skip-if-unchanged",
        )
        assert code == 0, out
        now_snap = json.loads(snap_path.read_text(encoding="utf-8"))
        assert now_snap["fetched_at"] == prev_snap["fetched_at"], now_snap
        assert now_snap["models"] == prev_snap["models"], now_snap
        assert now_snap.get("checked_at"), now_snap
        assert "дата проверки обновлена" in out, out
        assert len(hist_path.read_text(encoding="utf-8").strip().splitlines()) == 2

        # модель вернулась в AA — заморозка снята
        code, _, _ = run_sync(tmp_path, {"slug-a": _page_for_score(62), "slug-b": _page_for_score(63)})
        assert code == 0
        snap4 = json.loads(snap_path.read_text(encoding="utf-8"))
        assert "frozen" not in snap4["models"]["slug-b"]
        assert snap4["models"]["slug-b"]["aa_index"] == 63

        # все ушли — sync остановлен, снимок не тронут
        before = snap_path.read_bytes()
        code, _, err = run_sync(tmp_path, {"slug-a": http_error(404), "slug-b": http_error(410)})
        assert code == 1 and snap_path.read_bytes() == before, err

    # 404 без последнего значения и 403 — фатальны, снимка нет
    for dispatch in ({"slug-x": http_error(404)}, {"slug-x": http_error(403)}):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: slug-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            code, _, _ = run_sync(tmp_path, dispatch)
            assert code == 1, dispatch
            assert not (tmp_path / "aa_snapshot.json").exists()
    print("history_and_freeze_sync: OK")


def test_sync_baskets_deprecated_grandfather_stamp():
    """Корзины парсера, deprecated-заморозка, массовый предохранитель,
    grandfather при бампе pin, штамп frozen_personal."""
    import contextlib
    import io
    import json
    import re
    import tempfile

    import external_rating as er
    import sync_aa

    page65 = _page_for_score(65)
    deprecated_page = (
        "This model is deprecated. We still benchmark its performance, but less often. "
        "Artificial Analysis Intelligence Index Unknown out of 4 units for Intelligence. "
        f"Artificial Analysis Intelligence Index v{V} includes 9 evaluations. "
        "Model scores 65 (max). Artificial Analysis has evaluated Model "
        "(Max, Default Fallback) on the following benchmarks. "
        "AA-Briefcase v1.1 (1779)"
    )
    assert sync_aa._page_is_deprecated(deprecated_page)
    assert not sync_aa._page_is_deprecated(page65)

    def page_without_gdp(version):
        return re.sub(
            r"GDP\.pdf v1\.1 \([\d.]+%\) ", "", _page_for_score(65)
        ).replace(f"v{V}", f"v{version}")

    # --- парсер по корзине фактической версии; версии без корзины — ошибка
    saved_baskets = dict(er.BASKETS)
    saved_patterns = dict(sync_aa.PATTERNS_BY_VERSION)
    try:
        er.BASKETS["9.9.9"] = {
            "keys": er.BASKETS[V]["keys"],
            "official_weights": dict(er.OFFICIAL_WEIGHTS_BY_AA_VERSION[V]),
        }
        sync_aa.PATTERNS_BY_VERSION["9.9.9"] = dict(sync_aa.PATTERNS_BY_VERSION[V])
        entry99 = sync_aa.parse_model_page(page65.replace(f"v{V}", "v9.9.9"), "m-x")
        assert entry99["aa_index_version"] == "9.9.9", entry99
        try:
            sync_aa.parse_model_page(page65.replace(f"v{V}", "v8.8.8"), "m-x")
            raise AssertionError("версия без корзины обязана отклоняться")
        except ValueError as exc:
            assert "8.8.8" in str(exc), exc
    finally:
        er.BASKETS.clear()
        er.BASKETS.update(saved_baskets)
        sync_aa.PATTERNS_BY_VERSION.clear()
        sync_aa.PATTERNS_BY_VERSION.update(saved_patterns)

    def make_fixture(tmp):
        tmp_path = Path(tmp)
        models_path = tmp_path / "models.yaml"
        models_path.write_text(
            "models:\n"
            + "".join(
                f"  - id: m-{c}\n    name: M {c}\n    added: 2026-01-01\n"
                for c in "abc"
            ),
            encoding="utf-8",
        )
        snap_path = tmp_path / "aa_snapshot.json"
        snap_path.write_text(
            json.dumps(
                {
                    "fetched_at": "2026-12-10T00:00:00+00:00",
                    "aa_index_version": V,
                    "models": {
                        f"m-{c}": {
                            "effort_used": "max",
                            "aa_index": 65,
                            "evaluations": dict(FABLE_EVALS),
                        }
                        for c in "abc"
                    },
                }
            ),
            encoding="utf-8",
        )
        return tmp_path, models_path, snap_path

    def run_sync(tmp_path, models_path, snap_path, fetch, *extra):
        original = sync_aa.fetch_page
        sync_aa.fetch_page = fetch
        stderr = io.StringIO()
        try:
            with contextlib.redirect_stderr(stderr):
                code = sync_aa.main(
                    [
                        "--models", str(models_path),
                        "--no-discover",
                        "--snapshot", str(snap_path),
                        "--history", str(tmp_path / "aa_history.jsonl"),
                        "--candidates", str(tmp_path / "aa_candidates.json"),
                        *extra,
                    ]
                )
        finally:
            sync_aa.fetch_page = original
        return code, stderr.getvalue()

    # --- deprecated одной модели: заморозка со штампом, sync успешен
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path, models_path, snap_path = make_fixture(tmp)

        def fetch_deprecated(slug, timeout=30.0):
            return deprecated_page if slug == "m-c" else page65

        code, err = run_sync(tmp_path, models_path, snap_path, fetch_deprecated)
        assert code == 0, err
        assert "WARNING m-c" in err, err
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        frozen_c = snap["models"]["m-c"]
        assert frozen_c["frozen"] is True, frozen_c
        assert abs(frozen_c["frozen_personal"] - 56.61) < 0.05, frozen_c
        assert "frozen" not in snap["models"]["m-a"]

        # Штамп не переписывается при смене весов: прежнее значение сохраняется.
        saved_w = er.PERSONAL_WEIGHTS["frontier_code"]
        try:
            er.PERSONAL_WEIGHTS["frontier_code"] = saved_w + 5
            code, err = run_sync(tmp_path, models_path, snap_path, fetch_deprecated)
            assert code == 0, err
        finally:
            er.PERSONAL_WEIGHTS["frontier_code"] = saved_w
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        assert abs(snap["models"]["m-c"]["frozen_personal"] - 56.61) < 0.05, snap["models"]["m-c"]

    # --- неполнота без deprecated: fatal, снапшот не тронут
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path, models_path, snap_path = make_fixture(tmp)
        before = snap_path.read_bytes()

        def fetch_incomplete(slug, timeout=30.0):
            return page_without_gdp(V) if slug == "m-c" else page65

        code, err = run_sync(tmp_path, models_path, snap_path, fetch_incomplete)
        assert code == 1, err
        assert snap_path.read_bytes() == before

    # --- массовый deprecated: предохранитель останавливает sync
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path, models_path, snap_path = make_fixture(tmp)
        before = snap_path.read_bytes()
        code, err = run_sync(
            tmp_path, models_path, snap_path,
            lambda slug, timeout=30.0: deprecated_page,
        )
        assert code == 1, err
        assert "похоже на поломку формата" in err, err
        assert snap_path.read_bytes() == before

    # --- массовая волна принята флагом; повторный запуск без флага успешен:
    # новых заморозок нет (когорта уже заморожена в прошлом снимке)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path, models_path, snap_path = make_fixture(tmp)

        def fetch_mass(slug, timeout=30.0):
            return page65 if slug == "m-a" else deprecated_page

        code, err = run_sync(tmp_path, models_path, snap_path, fetch_mass)
        assert code == 1, err
        assert "похоже на поломку формата" in err, err

        code, err = run_sync(
            tmp_path, models_path, snap_path, fetch_mass, "--accept-mass-freeze"
        )
        assert code == 0, err
        assert "принята флагом --accept-mass-freeze" in err, err
        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        assert snap["models"]["m-b"]["frozen"] is True, snap["models"]["m-b"]
        assert snap["models"]["m-c"]["frozen"] is True, snap["models"]["m-c"]
        assert "frozen" not in snap["models"]["m-a"]

        code, err = run_sync(tmp_path, models_path, snap_path, fetch_mass)
        assert code == 0, err

    # --- grandfather: pin поднят, неполная модель остаётся в старой корзине
    saved_baskets = dict(er.BASKETS)
    saved_patterns = dict(sync_aa.PATTERNS_BY_VERSION)
    saved_expected = sync_aa.EXPECTED_AA_INDEX_VERSION
    try:
        er.BASKETS["9.9.9"] = {
            "keys": er.BASKETS[V]["keys"],
            "official_weights": dict(er.OFFICIAL_WEIGHTS_BY_AA_VERSION[V]),
        }
        sync_aa.PATTERNS_BY_VERSION["9.9.9"] = dict(sync_aa.PATTERNS_BY_VERSION[V])
        sync_aa.EXPECTED_AA_INDEX_VERSION = "9.9.9"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path, models_path, snap_path = make_fixture(tmp)

            def fetch_grandfather(slug, timeout=30.0):
                if slug == "m-c":
                    return page_without_gdp("9.9.9")
                return page65.replace(f"v{V}", "v9.9.9")

            code, err = run_sync(tmp_path, models_path, snap_path, fetch_grandfather)
            assert code == 0, err
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            assert snap["aa_index_version"] == "9.9.9", snap["aa_index_version"]
            frozen_c = snap["models"]["m-c"]
            assert frozen_c["frozen"] is True, frozen_c
            assert frozen_c["aa_index_version"] == V, frozen_c
            assert abs(frozen_c["frozen_personal"] - 56.61) < 0.05, frozen_c
    finally:
        sync_aa.EXPECTED_AA_INDEX_VERSION = saved_expected
        er.BASKETS.clear()
        er.BASKETS.update(saved_baskets)
        sync_aa.PATTERNS_BY_VERSION.clear()
        sync_aa.PATTERNS_BY_VERSION.update(saved_patterns)
    print("sync baskets/deprecated/grandfather/stamp: OK")


def test_sync_discovery_new_model_and_rename():
    """Sync добавляет новую модель AA в реестр и обновляет имя существующей."""
    import contextlib
    import io
    import json
    import tempfile
    import sync_aa

    def page(name: str, score: int) -> str:
        return (
            f"<html><head><title>{name} Models - Intelligence | Artificial Analysis</title></head>"
            "<body>" + _page_for_score(score) + "</body></html>"
        )

    sitemap = (
        "<urlset>"
        "<url><loc>https://artificialanalysis.ai/models/slug-a</loc><lastmod>2026-12-01</lastmod></url>"
        "<url><loc>https://artificialanalysis.ai/models/slug-new</loc><lastmod>2026-12-11</lastmod></url>"
        "<url><loc>https://artificialanalysis.ai/models/slug-broken</loc><lastmod>2026-12-11</lastmod></url>"
        "</urlset>"
    )
    pages = {
        "slug-a": page("Renamed A", 60),
        "slug-new": page("Brand New", 55),
        "slug-broken": "<html><body>нет подоценок</body></html>",
    }
    original_fetch = sync_aa.fetch_page
    original_sitemap = sync_aa.fetch_sitemap
    sync_aa.fetch_page = lambda slug, timeout=30.0: pages[slug]
    sync_aa.fetch_sitemap = lambda timeout=30.0: sitemap
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: slug-a\n    name: Model A\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = sync_aa.main([
                    "--models", str(tmp_path / "models.yaml"),
                    "--snapshot", str(tmp_path / "aa_snapshot.json"),
                    "--history", str(tmp_path / "aa_history.jsonl"),
                    "--candidates", str(tmp_path / "aa_candidates.json"),
                ])
            assert code == 0, err.getvalue()
            snap = json.loads((tmp_path / "aa_snapshot.json").read_text(encoding="utf-8"))
            assert "slug-new" in snap["models"], snap["models"].keys()
            assert "slug-broken" not in snap["models"]
            assert "slug-broken" in err.getvalue(), err.getvalue()
            registry = (tmp_path / "models.yaml").read_text(encoding="utf-8")
            assert "- id: slug-new" in registry, registry
            assert "name: Brand New" in registry, registry
            assert "name: Renamed A" in registry, registry
            assert "new_models: 1: slug-new" in out.getvalue(), out.getvalue()
    finally:
        sync_aa.fetch_page = original_fetch
        sync_aa.fetch_sitemap = original_sitemap
    print("sync discovery/rename: OK")



def test_external_digest_crlf_canonical():
    """Дайджест не зависит от CRLF/LF: Windows working tree vs Linux CI.
    checked_at (дата проверки) в дайджест не входит."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        snap_lf = tmp_path / "snap_lf.json"
        snap_crlf = tmp_path / "snap_crlf.json"
        snap_lf.write_bytes(b'{"models": {}}\n')
        snap_crlf.write_bytes(b'{"models": {}}\r\n')
        assert external_digest(snap_lf) == external_digest(snap_crlf)
        snap_crlf.write_bytes(b'{"models": {"x": {}}}\r\n')
        assert external_digest(snap_lf) != external_digest(snap_crlf)
        # Только checked_at отличается — дайджест тот же (индекс не перестраивается).
        snap_a = tmp_path / "snap_a.json"
        snap_b = tmp_path / "snap_b.json"
        snap_a.write_bytes(b'{"checked_at": "2026-12-24T00:00:00+00:00", "fetched_at": "2026-12-24T00:00:00+00:00", "models": {}}\n')
        snap_b.write_bytes(b'{"checked_at": "2026-12-25T00:00:00+00:00", "fetched_at": "2026-12-24T00:00:00+00:00", "models": {}}\n')
        assert external_digest(snap_a) == external_digest(snap_b), "checked_at попал в дайджест"
        # Реальное изменение данных дайджест меняет.
        snap_b.write_bytes(b'{"checked_at": "2026-12-25T00:00:00+00:00", "fetched_at": "2026-12-25T00:00:00+00:00", "models": {}}\n')
        assert external_digest(snap_a) != external_digest(snap_b)
    print("external_digest CRLF canonical: OK")


def test_blended_price():
    assert EXTERNAL_SORT_KEYS == ("personal", "coding", "knowledge", "general", "price", "taskprice")
    assert PRICE_BLEND_VERSION == "7:2:1"
    # Sonnet-фикстура: вход $2, выход $10, кэш −95% → кэш $0.10, blended 1.47
    sonnet = blended_price({"input": 2.0, "output": 10.0, "cache_discount": 95})
    assert sonnet is not None and abs(sonnet - 1.47) < 1e-9
    # Нет скидки кэша → кэш по цене входа: (7·2 + 2·2 + 10) / 10 = 2.8
    no_cache = blended_price({"input": 2.0, "output": 10.0, "cache_discount": None})
    assert no_cache is not None and abs(no_cache - 2.8) < 1e-9
    assert blended_price(None) is None
    assert blended_price({"input": 2.0}) is None
    assert blended_price({"input": -1.0, "output": 10.0, "cache_discount": 50}) is None
    assert blended_price({"input": 2.0, "output": 10.0, "cache_discount": 101}) is None
    assert blended_price({"input": True, "output": 10.0, "cache_discount": 50}) is None

    snapshot = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
                "pricing": {"input": 2.0, "output": 10.0, "cache_discount": 95},
            }
        },
    }
    section = build_external_section(["claude-fable-5-2", "unknown-id"], snapshot)
    assert section["price_blend_version"] == "7:2:1"
    model = section["models"]["claude-fable-5-2"]
    assert abs(model["price"] - 1.47) < 1e-9
    assert model["pricing"] == {"input": 2.0, "output": 10.0, "cache_discount": 95.0}
    assert section["models"]["unknown-id"]["price"] is None
    assert section["models"]["unknown-id"]["pricing"] is None

    broken = build_external_section(
        ["claude-fable-5-2"],
        {"fetched_at": "2026-12-11T00:00:00+00:00", "aa_index_version": V,
         "models": {"claude-fable-5-2": {
             "effort_used": "max", "aa_index": 65, "evaluations": FABLE_EVALS,
             "pricing": {"input": 2.0, "cache_discount": 95}}}},
    )
    assert broken["models"]["claude-fable-5-2"]["price"] is None
    assert broken["models"]["claude-fable-5-2"]["personal"] is not None

    empty = build_external_section(["claude-fable-5-2"], None)
    assert empty["price_blend_version"] == "7:2:1"
    assert empty["models"]["claude-fable-5-2"]["price"] is None
    print("blended_price: OK")


def test_pricing_parse_canary_freeze():
    pricing_text = (
        "In $2.00 Out $10.00 Cache discount 95% "
        "Claude Sonnet 5.5 costs $2.00 per 1M input tokens and $10.00 per 1M "
        "output tokens (based on Anthropic's API). "
        "For a blended rate (7:2:1 cache hit/input/output ratio), this is "
        "$1.47 per 1M tokens."
    )
    assert parse_pricing(pricing_text) == {
        "input": 2.0, "output": 10.0, "cache_discount": 95.0}
    assert parse_printed_blended(pricing_text) == ("7:2:1", 1.47)

    no_cache = pricing_text.replace("Cache discount 95% ", "")
    parsed = parse_pricing(no_cache)
    assert parsed is not None and parsed["cache_discount"] is None

    cheap_text = (
        "DeepSeek costs $0.30 per 1M input tokens and $1.20 per 1M output tokens "
        "(based on DeepSeek's API). Cache discount 98% "
        "For a blended rate (7:2:1 cache hit/input/output ratio), this is "
        "$0.18 per 1M tokens."
    )
    cheap = parse_pricing(cheap_text)
    assert cheap is not None and cheap["input"] == 0.3 and cheap["output"] == 1.2
    assert parse_printed_blended(cheap_text) == ("7:2:1", 0.18)

    # Перегенерированные страницы AA: effort-аннотация после каждой цены
    # (живой случай DeepSeek V4.1 Flash 1214 от 2026-12-18 — pricing пропал
    # целиком, доска показала «N/A» при живой цене на странице).
    effort_text = (
        "DeepSeek V4.1 Flash 1214 costs $0.30 (max) per 1M input tokens and "
        "$1.20 (max) per 1M output tokens, based on DeepSeek's API. "
        "Cache discount 98% "
        "For a blended rate (7:2:1 cache hit/input/output ratio), this is "
        "$0.18 (max) per 1M tokens."
    )
    effort_parsed = parse_pricing(effort_text)
    assert effort_parsed is not None
    assert effort_parsed["input"] == 0.3 and effort_parsed["output"] == 1.2
    assert effort_parsed["cache_discount"] == 98.0
    assert parse_printed_blended(effort_text) == ("7:2:1", 0.18)
    assert price_canary_warnings("deepseek-v4-1-flash", effort_parsed, effort_text) == []

    assert parse_pricing("страница без цен и blended") is None
    assert parse_printed_blended("страница без цен и blended") is None

    evals_text = (
        f"Artificial Analysis Intelligence Index v{V} includes 9 evaluations. "
        "Claude Fable 5.2 scores 65 (max), 62 (xhigh). "
        "Artificial Analysis has evaluated Claude Fable 5.2 (Max, Default Fallback) "
        "on the following benchmarks. "
        "AA-Briefcase v1.1 (1779) AutomationBench-AA v1.5 (76.4%) GDP.pdf v1.1 (43.6%) "
        "FrontierCode-AA 2.0 (48.8%) Terminal-Bench 4.1 (61.6%) "
        "Terminal-Bench-Science 0.1 (73.3%) FrontierPhysics (32.9%) "
        "AA-Omniscience v1.1 Accuracy (79.13%) "
        "AA-Omniscience v1.1 Non-Hallucination Rate (40.73%) HLE-Diamond (80.2%) "
    )
    entry = parse_model_page(evals_text + pricing_text, "claude-fable-5-2")
    assert entry["pricing"] == {"input": 2.0, "output": 10.0, "cache_discount": 95.0}
    payload = build_snapshot({"claude-fable-5-2": entry}, "2026-12-11T00:00:00+00:00")
    assert payload["models"]["claude-fable-5-2"]["pricing"] == entry["pricing"]

    plain_entry = parse_model_page(evals_text, "claude-fable-5-2")
    assert "pricing" not in plain_entry
    plain_payload = build_snapshot(
        {"claude-fable-5-2": plain_entry}, "2026-12-11T00:00:00+00:00")
    assert "pricing" not in plain_payload["models"]["claude-fable-5-2"]

    # Canary: совпадение в допуске округления — тихо; расхождение/чужая пропорция — WARNING.
    pricing = {"input": 2.0, "output": 10.0, "cache_discount": 95.0}
    assert price_canary_warnings("slug-x", pricing, pricing_text) == []
    off_text = pricing_text.replace("$1.47 per 1M tokens", "$1.60 per 1M tokens")
    warnings = price_canary_warnings("slug-x", pricing, off_text)
    assert len(warnings) == 1 and "slug-x" in warnings[0]
    ratio_text = pricing_text.replace("(7:2:1", "(3:1:1")
    warnings = price_canary_warnings("slug-x", pricing, ratio_text)
    assert len(warnings) == 1 and "3:1:1" in warnings[0]
    assert price_canary_warnings("slug-x", None, pricing_text) == []
    # Живой случай: AA считает из неокруглённых цен — printed на ~0.4% выше
    # вычисленного из округлённых входных; в пределах 2% это не предупреждение.
    fable_pricing = {"input": 10.0, "output": 50.0, "cache_discount": 98}
    fable_text = (
        "Model costs $10.00 per 1M input tokens and $50.00 per 1M output tokens. "
        "For a blended rate (7:2:1 cache hit/input/output ratio), this is "
        "$7.17 per 1M tokens."
    )
    assert price_canary_warnings("claude-fable-5-1", fable_pricing, fable_text) == []

    # Заморозка несёт последнее значение цены; смена только цены меняет снимок.
    prev_snapshot = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": V,
        "models": {"claude-fable-5-2": {
            "effort_used": "max", "aa_index": 65, "evaluations": FABLE_EVALS,
            "pricing": pricing}},
    }
    frozen = _frozen_entry("claude-fable-5-2", prev_snapshot, {})
    assert frozen is not None and frozen["pricing"] == pricing
    assert _candidate_fields(prev_snapshot["models"]["claude-fable-5-2"])["pricing"] == pricing

    other_entry = dict(entry, pricing={"input": 3.0, "output": 10.0, "cache_discount": 95.0})
    other_payload = build_snapshot(
        {"claude-fable-5-2": other_entry}, "2026-12-11T00:00:00+00:00")
    assert payload["models"] != other_payload["models"]
    print("pricing parse/canary/freeze: OK")


def test_task_price_parse_and_projection():
    base = (
        "Claude Sonnet 5.5 costs $2.00 per 1M input tokens and $10.00 per 1M "
        "output tokens (based on Anthropic's API). Cache discount 95% "
    )
    task_text = base + (
        "It costs $12.25 per task to evaluate Claude Sonnet 5.5 "
        "(Max, Default Fallback) on the Intelligence Index. "
        "Input tokens per task 60.9M "
        "347k Output tokens per Intelligence Index task."
    )
    parsed = parse_pricing(task_text)
    assert parsed == {
        "input": 2.0, "output": 10.0, "cache_discount": 95.0,
        "cost_per_task": 12.25,
        "input_tokens_per_task": 60900000,
        "output_tokens_per_task": 347000,
        "task_cost_effort": "max",
    }, parsed

    # Unknown у AA: полей задачи нет, базовые цены не тронуты.
    unknown_text = base + (
        "Cost per Intelligence Index task Unknown out of 4 units for Cost. "
        "Verbosity N/A Output tokens per Intelligence Index task Unknown "
        "out of 4 units for Verbosity."
    )
    parsed_unknown = parse_pricing(unknown_text)
    assert parsed_unknown == {
        "input": 2.0, "output": 10.0, "cache_discount": 95.0}, parsed_unknown

    # Нулевая цена задачи сохраняется; scaled-суффиксы k/M/B.
    zero_text = base + (
        "It costs $0.00 per task to evaluate Some Model (High) on the "
        "Intelligence Index. Input tokens per task 1.2B "
        "900 Output tokens per Intelligence Index task."
    )
    parsed_zero = parse_pricing(zero_text)
    assert parsed_zero is not None and parsed_zero["cost_per_task"] == 0.0
    assert parsed_zero["input_tokens_per_task"] == 1200000000
    assert parsed_zero["output_tokens_per_task"] == 900
    assert parsed_zero["task_cost_effort"] == "high"

    # Fallback-форма выходных токенов («generated … per task»).
    gen_text = base + "it generated 44k output tokens per task in this run."
    parsed_gen = parse_pricing(gen_text)
    assert parsed_gen is not None
    assert parsed_gen["output_tokens_per_task"] == 44000

    # Второй замороженный пример для методики: тот же blended $1.47/1M,
    # но задача стоит $1.14 (3.6M входа / 45.4k выхода, effort max).
    sol_text = base + (
        "It costs $1.14 per task to evaluate GPT-6.2 Sol "
        "(Max, Default Fallback) on the Intelligence Index. "
        "Input tokens per task 3.6M "
        "45.4k Output tokens per Intelligence Index task."
    )
    parsed_sol = parse_pricing(sol_text)
    assert parsed_sol is not None and parsed_sol["cost_per_task"] == 1.14
    assert parsed_sol["input_tokens_per_task"] == 3600000
    assert parsed_sol["output_tokens_per_task"] == 45400
    assert parsed_sol["task_cost_effort"] == "max"

    # Нормализация по полям: битое новое поле опускается одно, блок жив.
    norm = normalized_pricing({
        "input": 2.0, "output": 10.0, "cache_discount": 95,
        "cost_per_task": -1.0,
        "input_tokens_per_task": True,
        "output_tokens_per_task": 347000.0,
        "task_cost_effort": 5,
    })
    assert norm == {
        "input": 2.0, "output": 10.0, "cache_discount": 95.0,
        "output_tokens_per_task": 347000}, norm

    # Проекция в секцию external: task_price без пересчёта, null без данных.
    snapshot = {
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": FABLE_EVALS,
                "pricing": parsed,
            }
        },
    }
    section = build_external_section(["claude-fable-5-2", "unknown-id"], snapshot)
    model = section["models"]["claude-fable-5-2"]
    assert model["task_price"] == 12.25
    assert model["task_input_tokens"] == 60900000
    assert model["task_output_tokens"] == 347000
    assert model["task_cost_effort"] == "max"
    assert abs(model["price"] - 1.47) < 1e-9
    unknown_model = section["models"]["unknown-id"]
    assert unknown_model["task_price"] is None
    assert unknown_model["task_input_tokens"] is None
    assert unknown_model["task_output_tokens"] is None
    assert unknown_model["task_cost_effort"] is None

    # Заморозка и поля кандидата несут блок с ценой задачи целиком.
    frozen = _frozen_entry("claude-fable-5-2", snapshot, {})
    assert frozen is not None and frozen["pricing"] == parsed
    assert _candidate_fields(snapshot["models"]["claude-fable-5-2"])["pricing"] == parsed
    print("task price parse/projection: OK")


def test_sync_discovery_recheck_cap():
    """Суммарный лимит запуска: невиданные slug'и в первую очередь,
    перепроверка неполных добирает остаток капа (50 суммарно)."""
    import contextlib
    import io
    import json
    import tempfile
    from datetime import datetime, timedelta, timezone

    import sync_aa

    page65 = _page_for_score(65)
    today_date = datetime.now(timezone.utc).date()

    def run(tmp_path, extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_aa.main([
                "--models", str(tmp_path / "models.yaml"),
                "--snapshot", str(tmp_path / "aa_snapshot.json"),
                "--history", str(tmp_path / "aa_history.jsonl"),
                "--candidates", str(tmp_path / "aa_candidates.json"),
                *extra,
            ])
        return code, out.getvalue(), err.getvalue()

    orig_fetch, orig_sitemap = sync_aa.fetch_page, sync_aa.fetch_sitemap
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: m-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            cand_ids = [f"cand-{i:02d}" for i in range(60)]
            unseen_ids = ["unseen-a", "unseen-b", "unseen-c"]
            sitemap_xml = "".join(
                f"<url><loc>https://artificialanalysis.ai/models/{s}</loc></url>"
                for s in ["m-x"] + cand_ids + unseen_ids
            )
            # cand-00 — самая давняя проверка, cand-59 — самая свежая (все > 7 дней)
            state0 = {
                s: {"verdict": "incomplete",
                    "checked_at": (today_date - timedelta(days=100 - i)).isoformat()}
                for i, s in enumerate(cand_ids)
            }
            (tmp_path / "aa_candidates.json").write_text(
                json.dumps(state0), encoding="utf-8"
            )
            sync_aa.fetch_sitemap = lambda timeout=30.0: sitemap_xml
            attempts: list[str] = []

            def fetch_cand(slug, timeout=30.0):
                if slug == "m-x":
                    return page65
                attempts.append(slug)
                if slug.startswith("unseen-"):
                    return page65
                return "no metrics here"

            sync_aa.fetch_page = fetch_cand
            code, out, err = run(tmp_path, ["--skip-if-unchanged"])
            assert code == 0, err
            assert attempts[:3] == unseen_ids, attempts[:5]
            assert attempts[3:] == cand_ids[:47], attempts[3:8]
            assert "кандидатов проверено: 50" in out, out
            assert "ожидают: 13" in out, out
            registry = (tmp_path / "models.yaml").read_text(encoding="utf-8")
            for s in unseen_ids:
                assert f"id: {s}" in registry, registry
            state = json.loads(
                (tmp_path / "aa_candidates.json").read_text(encoding="utf-8")
            )
            today_s = today_date.isoformat()
            assert state["cand-00"]["checked_at"] == today_s, state.get("cand-00")
            assert state["cand-46"]["checked_at"] == today_s, state.get("cand-46")
            assert state["cand-47"]["checked_at"] == state0["cand-47"]["checked_at"], (
                state.get("cand-47"))
            assert state["cand-50"]["checked_at"] == state0["cand-50"]["checked_at"], (
                state.get("cand-50"))
            for s in unseen_ids:
                assert s not in state, state
    finally:
        sync_aa.fetch_page = orig_fetch
        sync_aa.fetch_sitemap = orig_sitemap
    print("sync discovery recheck cap: OK")


def test_sync_discovery_lifecycle():
    """Жизненный цикл кандидатов: исключённые slug не проверяются,
    deprecated по чужой версии, backoff по attempts, суммарный кап,
    строка сводки discovery."""
    import contextlib
    import io
    import json
    import re
    import tempfile
    import urllib.error
    from datetime import date, datetime, timedelta, timezone

    import sync_aa

    # --- unit: лестница интервалов _candidate_due ---
    today_d = date(2026, 12, 19)

    def due(verdict, attempts, days_ago, version=None):
        rec = {
            "verdict": verdict, "attempts": attempts,
            "checked_at": (today_d - timedelta(days=days_ago)).isoformat(),
        }
        if version is not None:
            rec["aa_index_version"] = version
        return sync_aa._candidate_due(rec, today_d)

    assert due("incomplete", 1, 7) is True
    assert due("incomplete", 1, 6) is False
    assert due("incomplete", 2, 10) is False
    assert due("incomplete", 2, 30) is True
    assert due("incomplete", 5, 89) is False
    assert due("incomplete", 5, 90) is True
    cur_v = sync_aa.EXPECTED_AA_INDEX_VERSION
    assert due("deprecated", 1, 29, version=cur_v) is False
    assert due("deprecated", 1, 30, version=cur_v) is True
    assert due("deprecated", 2, 30, version=cur_v) is False
    assert due("deprecated", 1, 1) is True  # нет версии в записи — считаем устаревшей
    assert due("deprecated", 1, 1, version="0.0-test-old") is True  # версия не пина — сразу
    assert due("deprecated", 1, 1, version=sync_aa.EXPECTED_AA_INDEX_VERSION) is False
    assert due("error", 3, 0) is False
    assert due("error", 3, 1) is True
    legacy_rec = {
        "verdict": "incomplete",
        "checked_at": (today_d - timedelta(days=8)).isoformat(),
    }
    assert sync_aa._candidate_due(legacy_rec, today_d) is True  # attempts=0 → 7 дней
    assert sync_aa._attempts_of({"attempts": "bad"}) == 0
    assert sync_aa._attempts_of({"attempts": -2}) == 0

    # --- unit: _load_ignored ---
    with tempfile.TemporaryDirectory() as tmp:
        tp = Path(tmp)
        assert sync_aa._load_ignored(tp / "missing.json") == set()
        (tp / "broken.json").write_text("{oops", encoding="utf-8")
        assert sync_aa._load_ignored(tp / "broken.json") == set()
        (tp / "notalist.json").write_text(json.dumps({"a": 1}), encoding="utf-8")
        assert sync_aa._load_ignored(tp / "notalist.json") == set()
        (tp / "ok.json").write_text(json.dumps(["a-x", 5, "", "b-y"]), encoding="utf-8")
        assert sync_aa._load_ignored(tp / "ok.json") == {"a-x", "b-y"}

    page65 = _page_for_score(65)
    legacy_page = (
        page65.replace(f"v{V}", "v5.0.2")
        .replace("AutomationBench-AA v1.5", "AutomationBench-AA")
        .replace("GDP.pdf v1.1", "GDP.pdf")
        .replace("FrontierPhysics (", "CritPt v2 (Hard Subset) (")
    )
    assert sync_aa.parse_model_page(
        sync_aa.strip_text(legacy_page), "legacy-one")["aa_index_version"] == "5.0.2"
    today_date = datetime.now(timezone.utc).date()
    days_ago = lambda n: (today_date - timedelta(days=n)).isoformat()  # noqa: E731

    def run_scenario(candidates0, ignored, sitemap_slugs, fetch):
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp)
            (tp / "models.yaml").write_text(
                "models:\n  - id: m-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            (tp / "aa_candidates.json").write_text(json.dumps(candidates0), encoding="utf-8")
            (tp / "aa_ignored.json").write_text(json.dumps(ignored), encoding="utf-8")
            sitemap_xml = "".join(
                f"<url><loc>https://artificialanalysis.ai/models/{s}</loc></url>"
                for s in sitemap_slugs
            )
            orig_fetch, orig_sitemap = sync_aa.fetch_page, sync_aa.fetch_sitemap
            sync_aa.fetch_sitemap = lambda timeout=30.0: sitemap_xml
            sync_aa.fetch_page = fetch
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = sync_aa.main([
                        "--models", str(tp / "models.yaml"),
                        "--snapshot", str(tp / "aa_snapshot.json"),
                        "--history", str(tp / "aa_history.jsonl"),
                        "--candidates", str(tp / "aa_candidates.json"),
                        "--ignored", str(tp / "aa_ignored.json"),
                        "--skip-if-unchanged",
                    ])
            finally:
                sync_aa.fetch_page = orig_fetch
                sync_aa.fetch_sitemap = orig_sitemap
            state = json.loads((tp / "aa_candidates.json").read_text(encoding="utf-8"))
            registry = (tp / "models.yaml").read_text(encoding="utf-8")
            return code, out.getvalue(), err.getvalue(), state, registry

    # --- scenario 1: ignored + deprecated + legacy attempts + сводка ---
    attempts1: list[str] = []

    def fetch1(slug, timeout=30.0):
        if slug == "m-x":
            return page65
        attempts1.append(slug)
        if slug == "legacy-one":
            return legacy_page
        return "no metrics here"

    code, out, err, state, registry = run_scenario(
        {
            "ignored-one": {"verdict": "incomplete", "checked_at": days_ago(30), "attempts": 2},
            "bad-one": {"verdict": "incomplete", "checked_at": days_ago(8)},  # legacy без attempts
        },
        ["ignored-one"],
        ["m-x", "ignored-one", "legacy-one", "bad-one", "caching"],
        fetch1,
    )
    assert code == 0, err
    assert "ignored-one" not in attempts1, attempts1
    assert "caching" not in attempts1, attempts1
    assert "ignored-one" not in state, state
    assert state["legacy-one"]["verdict"] == "deprecated", state
    assert state["legacy-one"]["attempts"] == 1, state
    assert state["legacy-one"]["aa_index_version"] == "5.0.2", state
    assert "id: legacy-one" not in registry, registry
    assert state["bad-one"]["verdict"] == "incomplete", state
    assert state["bad-one"]["attempts"] == 1, state  # legacy 0 + 1, round-trip в файл
    assert state["bad-one"]["checked_at"] == today_date.isoformat(), state
    assert (
        "discovery: checked=2 waiting=0 incomplete=1 deprecated=1 error=0 parse_failures=1"
        in out
    ), out

    # --- scenario 2: сетевая ошибка не двигает attempts ---
    def fetch2(slug, timeout=30.0):
        if slug == "m-x":
            return page65
        raise urllib.error.URLError("down")

    code, out, err, state, registry = run_scenario(
        {"err-one": {"verdict": "incomplete", "checked_at": days_ago(8), "attempts": 1}},
        [],
        ["m-x", "err-one"],
        fetch2,
    )
    assert code == 0, err
    assert state["err-one"]["verdict"] == "error", state
    assert state["err-one"]["attempts"] == 1, state
    assert "error=1" in out and "parse_failures=0" in out, out

    # --- scenario 3: суммарный кап на 60 невиданных ---
    attempts3: list[str] = []

    def fetch3(slug, timeout=30.0):
        if slug == "m-x":
            return page65
        attempts3.append(slug)
        return "no metrics here"

    unseen60 = [f"unseen-{i:02d}" for i in range(60)]
    code, out, err, state, registry = run_scenario({}, [], ["m-x"] + unseen60, fetch3)
    assert code == 0, err
    assert attempts3 == unseen60[:50], attempts3[:5]
    assert "checked=50 waiting=10" in out, out
    assert len(state) == 50, len(state)
    assert all(rec["attempts"] == 1 for rec in state.values()), state
    print("sync discovery lifecycle: OK")


def test_progress_index_sync():
    """Progress Index v1: manifest/расшифровка fail-soft, карта сильнейшего
    варианта, Progress-only запись известной модели, denylist slug."""
    import contextlib
    import gzip
    import hashlib
    import io
    import json
    import tempfile

    import sync_aa
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    def encrypt(obj, key: bytes) -> bytes:
        iv = hashlib.sha256(key).digest()[:12]
        return AESGCM(key).encrypt(iv, gzip.compress(json.dumps(obj).encode()), None)

    key = hashlib.sha256(b"progress-test-key").digest()
    key_hex = key.hex()
    dataset = {
        "models": [
            {"release": {"slug": "m-x"}, "name": "M (Low)", "progressIndex": 280.0},
            {
                "release": {"slug": "m-x"}, "name": "M (Max)", "progressIndex": 300.25,
                "price1mInputTokens": 2, "price1mOutputTokens": 10,
                "cacheHitDiscountPercent": 0.95,
            },
            {
                "release": {"slug": "m-old"}, "name": "Old", "progressIndex": 286.5,
                "price1mInputTokens": 0.95, "price1mOutputTokens": 4,
                "cacheHitDiscountPercent": 0.8,
            },
            {"release": {"slug": "m-none"}, "name": "None", "progressIndex": None},
        ]
    }
    blob = encrypt(dataset, key)
    providers_blob = encrypt([{"slug": "prov", "price1mInputTokens": 1}], key)

    manifest_html = (
        f'{{\\"manifest\\":{{\\"path\\":\\"/data/aaaaaaaaaaaaaaaa.txt\\",'
        f'\\"key\\":\\"{key_hex}\\"}}}}'
        f'{{"manifest":{{"path":"/data/bbbbbbbbbbbbbbbb.txt","key":"{key_hex}"}}}}'
    )
    manifests = sync_aa._extract_manifests(manifest_html)
    assert manifests == [
        ("/data/aaaaaaaaaaaaaaaa.txt", key_hex),
        ("/data/bbbbbbbbbbbbbbbb.txt", key_hex),
    ], manifests

    # Providers-образный JSON (список) отклоняется по форме.
    assert sync_aa._progress_map_from_dataset([{"progressIndex": 1}]) is None
    assert sync_aa._progress_map_from_dataset({"models": [{"x": 1}]}) is None

    pmap = sync_aa._progress_map_from_dataset(dataset)
    assert pmap["m-x"]["progress_index"] == 300.25, pmap
    assert pmap["m-x"]["pricing"] == {
        "input": 2.0, "output": 10.0, "cache_discount": 95.0}, pmap
    assert "m-none" not in pmap, pmap

    orig_fetch, orig_sitemap = sync_aa.fetch_page, sync_aa.fetch_sitemap
    orig_bytes = sync_aa._fetch_bytes
    try:
        # Fail-soft: битый ключ/сеть в _fetch_bytes — пустая карта, без исключений.
        def boom(url, timeout=30.0):
            raise OSError("network down")

        sync_aa._fetch_bytes = boom
        assert sync_aa._load_progress_map(manifest_html, 5.0) == {}
        # Успех со второго manifest: первый отдаёт providers-формат.
        def fake_bytes(url, timeout=30.0):
            if url.endswith("aaaaaaaaaaaaaaaa.txt"):
                return providers_blob
            return blob

        sync_aa._fetch_bytes = fake_bytes
        loaded = sync_aa._load_progress_map(manifest_html, 5.0)
        assert loaded["m-old"]["progress_index"] == 286.5, loaded

        # Denylist: служебные slug не попадают в sitemap-карту.
        sitemap_xml = (
            "<url><loc>https://artificialanalysis.ai/models/caching</loc></url>"
            "<url><loc>https://artificialanalysis.ai/models/open-source</loc></url>"
            "<url><loc>https://artificialanalysis.ai/models/m-x</loc></url>"
        )
        slugs = parse_sitemap_slugs(sitemap_xml)
        assert set(slugs) == {"m-x"}, slugs

        # Интеграция main(): live + Progress-only + кандидат без добавления.
        page65 = _page_for_score(65)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n"
                "  - id: m-x\n    name: Model X\n    added: 2026-01-01\n"
                "  - id: m-old\n    name: Old Model\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            sync_aa.fetch_page = lambda slug, timeout=30.0: (
                f"<title>Model X Models - AA</title>{page65}{manifest_html}"
                if slug == "m-x" else "no metrics here"
            )
            sync_aa.fetch_sitemap = lambda timeout=30.0: (
                "<url><loc>https://artificialanalysis.ai/models/m-x</loc></url>"
                "<url><loc>https://artificialanalysis.ai/models/m-old</loc></url>"
                "<url><loc>https://artificialanalysis.ai/models/caching</loc></url>"
                "<url><loc>https://artificialanalysis.ai/models/cand-new</loc></url>"
            )
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = sync_aa.main([
                    "--models", str(tmp_path / "models.yaml"),
                    "--snapshot", str(tmp_path / "aa_snapshot.json"),
                    "--history", str(tmp_path / "aa_history.jsonl"),
                    "--candidates", str(tmp_path / "aa_candidates.json"),
                ])
            assert code == 0, err.getvalue()
            snap = json.loads((tmp_path / "aa_snapshot.json").read_text(encoding="utf-8"))
            assert snap["models"]["m-x"]["progress_index"] == 300.25, snap["models"]
            assert snap["models"]["m-x"]["progress_index_version"] == "1"
            old = snap["models"]["m-old"]
            assert old["evaluations"] == {} and old["aa_index"] is None, old
            assert old["progress_index"] == 286.5, old
            assert old["pricing"]["cache_discount"] == 80.0, old
            assert "cand-new" not in snap["models"], snap["models"].keys()
            registry = (tmp_path / "models.yaml").read_text(encoding="utf-8")
            assert "cand-new" not in registry, registry
            state = json.loads(
                (tmp_path / "aa_candidates.json").read_text(encoding="utf-8"))
            assert "caching" not in state, state
            assert state["cand-new"]["verdict"] == "incomplete", state

        # Заморозка переносит Progress из прошлого снапшота (candidate fields).
        prev = {"models": {"m-x": {
            "effort_used": "max", "aa_index": 65, "evaluations": FABLE_EVALS,
            "progress_index": 250.5, "progress_index_version": "1",
        }}}
        frozen = sync_aa._frozen_entry("m-x", prev, {})
        assert frozen is not None and frozen["progress_index"] == 250.5, frozen
    finally:
        sync_aa.fetch_page = orig_fetch
        sync_aa.fetch_sitemap = orig_sitemap
        sync_aa._fetch_bytes = orig_bytes
    print("progress index sync: OK")


def test_progress_section_and_history():
    """Секция: проброс Progress, display_fixed по эре, Progress-only;
    история: изменение только Progress дописывает строку."""
    import tempfile

    import external_rating as er

    er.BASKETS["9.9.9-test"] = {
        "keys": er.BASKETS[V]["keys"],
        "official_weights": er.OFFICIAL_WEIGHTS_BY_AA_VERSION[V],
    }
    try:
        snap = {
            "fetched_at": "2026-12-18T00:00:00+00:00",
            "aa_index_version": V,
            "models": {
                "live": {
                    "effort_used": "max", "aa_index": 65,
                    "evaluations": FABLE_EVALS,
                    "progress_index": 300.25, "progress_index_version": "1",
                },
                "progonly": {
                    "effort_used": None, "aa_index": None, "evaluations": {},
                    "progress_index": 286.5, "progress_index_version": "1",
                },
                "frozen-old": {
                    "effort_used": "max", "aa_index": 65,
                    "evaluations": FABLE_EVALS, "frozen": True,
                    "aa_index_version": "9.9.9-test",
                    "last_seen_at": "2026-12-01T00:00:00+00:00",
                },
                "frozen-same": {
                    "effort_used": "max", "aa_index": 65,
                    "evaluations": FABLE_EVALS, "frozen": True,
                    "aa_index_version": V,
                    "last_seen_at": "2026-12-01T00:00:00+00:00",
                },
            },
        }
        section = build_external_section(list(snap["models"]), snap)
        models = section["models"]
        assert models["live"]["progress_index"] == 300.25, models["live"]
        assert models["live"]["progress_index_version"] == "1"
        assert models["live"]["display_fixed"] is False
        assert models["progonly"]["personal"] is None, models["progonly"]
        assert models["progonly"]["progress_index"] == 286.5
        assert models["progonly"]["display_fixed"] is False
        assert models["frozen-old"]["personal"] is not None, models["frozen-old"]
        assert models["frozen-old"]["personal_fixed"] is False
        assert models["frozen-old"]["display_fixed"] is True, models["frozen-old"]
        assert models["frozen-same"]["display_fixed"] is False, models["frozen-same"]

        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / "aa_history.jsonl"
            m1 = {"live": {"aa_index": 65, "progress_index": 300.25}}
            assert append_history_if_changed(m1, V, "2026-12-18T00:00:00+00:00", hist) is True
            assert append_history_if_changed(m1, V, "2026-12-19T00:00:00+00:00", hist) is False
            m2 = {"live": {"aa_index": 65, "progress_index": 301.0}}
            assert append_history_if_changed(m2, V, "2026-12-20T00:00:00+00:00", hist) is True
    finally:
        er.BASKETS.pop("9.9.9-test", None)
    print("progress section/history: OK")



def test_arena_component_and_section():
    """Компонента Arena: конверсия, порог, ренормализация, поля секции."""
    import external_rating as er

    # Пин-примеры конверсии (замороженные константы регрессии 21.12.2026).
    assert round(er.arena_component(1939, 2222), 1) == 66.0
    assert round(er.arena_component(1776, 1323), 1) == 46.9
    assert round(er.arena_component(1652, 3320), 1) == 32.3
    assert er.arena_component(1776, 499) is None
    assert er.arena_component(1776, 500) is not None
    assert er.arena_component(None, 5000) is None
    assert er.arena_component(5000, 5000) == 100.0

    # С компонентой: итог и Coding пересчитаны с весом 5.
    p_with, cats_with, _ = er.personal_and_categories(
        FABLE_EVALS, 65, V, arena_comp=er.arena_component(1776, 1323)
    )
    assert abs(p_with - 56.12) < 0.05, p_with
    assert abs(cats_with["coding"] - 53.38) < 0.05, cats_with
    # Без компоненты: ренормализация по AA, балл не null.
    p_without, cats_without, _ = er.personal_and_categories(FABLE_EVALS, 65, V)
    assert abs(p_without - 56.61) < 0.05, p_without
    assert abs(cats_without["coding"] - 53.92) < 0.05, cats_without

    snap = {
        "fetched_at": "2026-12-21T00:00:00+00:00",
        "aa_index_version": V,
        "models": {
            "claude-fable-5-2": {
                "effort_used": "max",
                "aa_index": 65,
                "evaluations": dict(FABLE_EVALS),
            }
        },
    }
    arena_snap = {
        "fetched_at": "2026-12-21T12:00:00+00:00",
        "models": {
            "claude-fable-5-2": {
                "score": 1776.0,
                "ci_95": 19.0,
                "votes": 1323,
                "rank": 5,
                "effort": "max",
                "frozen": False,
            }
        },
    }
    section = er.build_external_section(["claude-fable-5-2"], snap, arena_snap)
    model = section["models"]["claude-fable-5-2"]
    assert section["arena_fetched_at"] == "2026-12-21T12:00:00+00:00", section
    assert model["arena_rating"] == 1776.0 and model["arena_votes"] == 1323, model
    assert model["arena_rank"] == 5 and model["arena_effort"] == "max", model
    assert abs(model["arena_comp"] - 46.87) < 0.05, model
    assert abs(model["personal"] - 56.12) < 0.05, model
    meta = er.section_meta(section)
    assert meta["arena_fetched_at"] == "2026-12-21T12:00:00+00:00", meta

    # Нет снапшота Arena: поля null, балл по AA с ренормализацией.
    plain = er.build_external_section(["claude-fable-5-2"], snap)
    plain_model = plain["models"]["claude-fable-5-2"]
    assert plain["arena_fetched_at"] is None, plain
    assert plain_model["arena_rating"] is None and plain_model["arena_comp"] is None, plain_model
    assert plain_model["arena_frozen"] is False, plain_model
    assert abs(plain_model["personal"] - 56.61) < 0.05, plain_model
    print("arena component/section: OK")



def test_arena_sync():
    """Sync Arena: резолв/история/skip/freeze/fail-closed на tmp-фикстурах."""
    import json
    import tempfile

    import sync_arena as sa

    def row(name, rating, votes, rank, category="overall", date="2026-12-21"):
        return {
            "model_name": name,
            "organization": "x",
            "license": "Proprietary",
            "rating": float(rating),
            "rating_lower": float(rating) - 10.0,
            "rating_upper": float(rating) + 10.0,
            "variance": 100.0,
            "vote_count": int(votes),
            "rank": int(rank),
            "category": category,
            "leaderboard_publish_date": date,
        }

    def board(drop=(), date="2026-12-21"):
        rows = [
            row("Alpha Model (Max)", 1900, 3000, 1, date=date),
            row("Alpha Model (High)", 1800, 9000, 9, date=date),
            row("Beta Model (xHigh)", 1700, 2000, 2, date=date),
            row("Gamma Model", 1600, 1500, 3, date=date),
            row("Delta Model (High)", 1550, 800, 4, date=date),
            row("Epsilon Model (Medium)", 1500, 700, 5, date=date),
            row("Alpha Model (Max)", 1950, 9999, 1, category="webdev-html", date=date),
        ]
        rows = [r for r in rows if r["model_name"] not in drop]
        for i in range(120):
            rows.append(row(f"Filler Model {i} (Max)", 1400 - i, 1000, 50 + i, date=date))
        return rows

    orig_fetch = sa.fetch_board_rows
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            snap_p, hist_p, map_p = tmp / "snap.json", tmp / "hist.jsonl", tmp / "map.yaml"
            map_p.write_text(
                "model-a: Alpha Model\nmodel-b: Beta Model\nmodel-c: Gamma Model\n"
                "model-d: Delta Model\nmodel-e: Epsilon Model\nmodel-f: Zeta Model\n",
                encoding="utf-8",
            )
            sa.fetch_board_rows = lambda: board()
            rc = sa.main(["--snapshot", str(snap_p), "--history", str(hist_p), "--map", str(map_p)])
            assert rc == 0, rc
            snap = json.loads(snap_p.read_text(encoding="utf-8"))
            assert snap["leaderboard_date"] == "2026-12-21" and snap["total_models"] == 126, snap.keys()
            assert snap["models"]["model-a"]["arena_model"] == "Alpha Model (Max)", snap["models"]["model-a"]
            assert snap["models"]["model-a"]["effort"] == "max"
            assert snap["models"]["model-c"]["arena_model"] == "Gamma Model"
            assert "model-f" not in snap["models"]
            hist_lines = hist_p.read_text(encoding="utf-8").strip().splitlines()
            assert len(hist_lines) == 1 and "model-a" in json.loads(hist_lines[0])["models"]

            # Неизменённый sync с --skip-if-unchanged: история не растёт.
            rc = sa.main(["--snapshot", str(snap_p), "--history", str(hist_p), "--map", str(map_p), "--skip-if-unchanged"])
            assert rc == 0, rc
            assert len(hist_p.read_text(encoding="utf-8").strip().splitlines()) == 1

            # Исчезновение одной из пяти: заморозка последним значением.
            sa.fetch_board_rows = lambda: board(drop=("Epsilon Model (Medium)",), date="2026-12-22")
            rc = sa.main(["--snapshot", str(snap_p), "--history", str(hist_p), "--map", str(map_p)])
            assert rc == 0, rc
            snap2 = json.loads(snap_p.read_text(encoding="utf-8"))
            assert snap2["models"]["model-e"]["frozen"] is True, snap2["models"]["model-e"]
            assert snap2["models"]["model-e"]["score"] == 1500.0

            # Битый источник: код != 0, снапшот и история не тронуты.
            before_snap = snap_p.read_bytes()
            before_hist = hist_p.read_bytes()
            sa.fetch_board_rows = lambda: []
            rc = sa.main(["--snapshot", str(snap_p), "--history", str(hist_p), "--map", str(map_p)])
            assert rc == 1, rc
            assert snap_p.read_bytes() == before_snap and hist_p.read_bytes() == before_hist

            # Регресс даты доски: код != 0.
            sa.fetch_board_rows = lambda: board(date="2026-12-20")
            rc = sa.main(["--snapshot", str(snap_p), "--history", str(hist_p), "--map", str(map_p)])
            assert rc == 1, rc
            assert snap_p.read_bytes() == before_snap
    finally:
        sa.fetch_board_rows = orig_fetch
    print("arena sync: OK")


def test_sync_freshness_gate():
    """Гейт свежести плановой попытки (--min-check-interval-hours):
    свежая проверка — пропуск до сети без записей файлов; старая или
    битая метка — настоящий sync (fail-open)."""
    import contextlib
    import io
    import json
    import tempfile
    from datetime import datetime, timedelta, timezone

    import sync_aa

    page65 = _page_for_score(65)

    def run(tmp_path, extra=()):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sync_aa.main([
                "--models", str(tmp_path / "models.yaml"),
                "--snapshot", str(tmp_path / "aa_snapshot.json"),
                "--history", str(tmp_path / "aa_history.jsonl"),
                "--candidates", str(tmp_path / "aa_candidates.json"),
                *extra,
            ])
        return code, out.getvalue(), err.getvalue()

    orig_fetch = sync_aa.fetch_page
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "models.yaml").write_text(
                "models:\n  - id: m-x\n    name: Model X\n    added: 2026-01-01\n",
                encoding="utf-8",
            )
            sync_aa.fetch_page = lambda slug, timeout=30.0: (
                f"<title>Model X Models - AA</title>{page65}"
            )
            code, _, err = run(tmp_path, ["--no-discover"])
            assert code == 0, err
            snap_path = tmp_path / "aa_snapshot.json"
            hist_path = tmp_path / "aa_history.jsonl"
            snap_before = snap_path.read_bytes()
            hist_before = hist_path.read_bytes() if hist_path.exists() else None

            def boom(slug, timeout=30.0):
                raise AssertionError(f"сеть не должна запрашиваться: {slug}")

            gated = ["--no-discover", "--skip-if-unchanged",
                     "--min-check-interval-hours", "5"]
            sync_aa.fetch_page = boom
            code, out, err = run(tmp_path, gated)
            assert code == 0, err
            assert "пропуск по свежести" in out, out
            assert "new_models:" not in out, out
            assert snap_path.read_bytes() == snap_before
            assert (hist_path.read_bytes() if hist_path.exists() else None) == hist_before

            # Fallback на fetched_at: checked_at убран, fetched_at свежий —
            # пропуск тот же.
            snap = json.loads(snap_before)
            snap.pop("checked_at", None)
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            code, out, err = run(tmp_path, gated)
            assert code == 0, err
            assert "пропуск по свежести" in out, out

            # Старая проверка (6 ч назад): гейт пропускает в настоящий sync.
            fetched: list[str] = []

            def fetch_track(slug, timeout=30.0):
                fetched.append(slug)
                return f"<title>Model X Models - AA</title>{page65}"

            sync_aa.fetch_page = fetch_track
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            old = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
            snap["checked_at"] = old
            snap["fetched_at"] = old
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            code, out, err = run(tmp_path, gated)
            assert code == 0, err
            assert fetched == ["m-x"], fetched
            assert "пропуск по свежести" not in out
            assert "new_models: 0:" in out, out
            new_snap = json.loads(snap_path.read_text(encoding="utf-8"))
            assert datetime.fromisoformat(new_snap["checked_at"]) > datetime.fromisoformat(old)

            # Битые метки: fail-open, sync идёт в сеть.
            fetched.clear()
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            snap["checked_at"] = "не дата"
            snap["fetched_at"] = "тоже не дата"
            snap_path.write_text(json.dumps(snap), encoding="utf-8")
            code, out, err = run(tmp_path, gated)
            assert code == 0, err
            assert fetched == ["m-x"], fetched
    finally:
        sync_aa.fetch_page = orig_fetch
    print("sync freshness gate: OK")


if __name__ == "__main__":
    test_briefcase_norm()
    test_personal_and_categories()
    test_missing_eval_is_null()
    test_parse_display_name_and_sitemap()
    test_build_external_section()
    test_parse_model_page_and_snapshot_validation()
    test_version_pin_and_unknown_version()
    test_patch_version_adoption()
    test_clipping_warning_sync()
    test_effort_segments()
    test_sync_review_fixes()
    test_sync_freshness_gate()
    test_index_staleness_guards()
    test_methodology_texts()
    test_briefcase_out_of_range_flag()
    test_history_and_freeze_sync()
    test_sync_discovery_new_model_and_rename()
    test_sync_discovery_recheck_cap()
    test_sync_discovery_lifecycle()
    test_external_digest_crlf_canonical()
    test_blended_price()
    test_pricing_parse_canary_freeze()
    test_task_price_parse_and_projection()
    test_baskets_and_fingerprint_and_fixed()
    test_arena_component_and_section()
    test_arena_sync()
    test_sync_baskets_deprecated_grandfather_stamp()
    test_progress_index_sync()
    test_progress_section_and_history()
    print("test_external: ALL OK")