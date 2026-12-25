#!/usr/bin/env python3
"""Unit tests для provider_offers.py и sync_offers.py (capability provider-offers).

Фикстуры — обрезанные живые payloads пяти шлюзов (декабрь 2026): проверяются
единицы ($/токен vs $/1M), отсечение тиров и не-текстовых моделей, blended,
группировка, детектор на границах 10%, устойчивость синка, фильтр подписок.
Рабочие data/external/offers_* не изменяются (только tmp).
"""
import json
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import provider_offers as po  # noqa: E402
import sync_offers  # noqa: E402

VERCEL = [
    {"id": "anthropic/claude-fable-5.2", "name": "Claude Fable 5.2",
     "type": "language",
     "pricing": {"input": "0.000008", "output": "0.00004",
                 "input_cache_read": "0.0000002", "input_cache_write": "0.00001",
                 "fast": {"input": "0.000016", "output": "0.00008"},
                 "regional": {"us": {"input": "0.0000088", "output": "0.000044"}}}},
    {"id": "anthropic/claude-fable-5.2-batch", "name": "Claude Fable 5.2 (batch)",
     "type": "language",
     "pricing": {"input": "0.000004", "output": "0.00002"}},
    {"id": "anthropic/claude-fable-5.2-fast", "name": "Claude Fable 5.2 (fast)",
     "type": "language",
     "pricing": {"input": "0.000016", "output": "0.00008"}},
    {"id": "meta/muse-ember-1.1", "name": "Muse Ember 1.1", "type": "language",
     "pricing": {"input": "0", "output": "0"}},
    {"id": "openai/gpt-image-2", "name": "GPT Image 2", "type": "image",
     "pricing": {"input": "0.000005", "output": "0.00003"}},
]

OPENROUTER = [
    {"id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000002", "completion": "0.00001",
                 "input_cache_read": "0.0000001",
                 "overrides": [{"prompt": "0.000004", "completion": "0.00002"}]}},
    {"id": "meta/muse-ember-1.1:free", "name": "Muse Ember 1.1 (free)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "some/image-model", "name": "Image Model",
     "architecture": {"output_modalities": ["image"]},
     "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
    {"id": "anthropic/claude-sonnet-5.5:batch", "name": "Claude Sonnet 5.5 (batch)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000001", "completion": "0.000005"}},
    {"id": "anthropic/claude-sonnet-5.5-fast", "name": "Claude Sonnet 5.5 (fast)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000004", "completion": "0.00002"}},
    {"id": "morph/morph-v3-fast", "name": "Morph V3 Fast",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.0000005", "completion": "0.0000015"}},
]

KILO = [
    {"id": "kilo-auto/efficient", "name": "Auto Efficient",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "-1", "completion": "-1"}},
    {"id": "anthropic/claude-sonnet-5.5", "name": "Claude Sonnet 5.5",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.0000022", "completion": "0.000011"}},
    {"id": "upstage/solar-mini-4-5-free", "name": "Solar Mini 4.5 (free)",
     "architecture": {"output_modalities": ["text"]}, "isFree": True,
     "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "openai/gpt-6.3-astra", "name": "GPT-6.3 Astra",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000008", "completion": "0.00004"}},
    {"id": "openai/gpt-6.3-astra-fast", "name": "GPT-6.3 Astra (fast)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000016", "completion": "0.00008"}},
]

OPENCODE = [
    {"id": "claude-fable-5-1", "name": "Claude Fable 5.1", "type": "chat",
     "modalities": {"input": ["text", "image/png"], "output": ["text"]},
     "cost": {"text": {"input": {"price": 10, "cache": {"read": 0.25, "write": 12.5}},
                       "output": {"price": 50}}}},
    {"id": "jev-1.13", "name": "Jev 1.13", "type": "decision",
     "modalities": {"input": ["text"], "output": ["decision"]},
     "cost": {"text": {"input": {"price": 0.042}, "output": {"price": 0}}}},
    {"id": "big-pickle", "name": "Big Pickle", "type": "chat",
     "modalities": {"input": ["text"], "output": ["text"]},
     "cost": {"text": {"input": {"price": 0, "cache": {"read": 0}},
                       "output": {"price": 0}}}},
]

NOUS = [
    {"id": "deepseek/deepseek-v4.1-flash-1017",
     "name": "DeepSeek: DeepSeek V4.1 Flash 1017",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.000000135", "completion": "0.00000054",
                 "input_cache_read": "0.0000000027",
                 "original": {"prompt": "0.00000015", "completion": "0.0000006",
                              "input_cache_read": "0.000000003"}}},
    {"id": "upstage/solar-mini-4-5:free", "name": "Solar Mini 4.5 (free)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0", "completion": "0"}},
    {"id": "deepseek/deepseek-v4.1-flash-1017:batch",
     "name": "DeepSeek V4.1 Flash 1017 (batch)",
     "architecture": {"output_modalities": ["text"]},
     "pricing": {"prompt": "0.00000007", "completion": "0.00000027"}},
]

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)

# Обрезанные живые записи каталогов фазы 2 (пробы 2026-12-25): Requesty —
# дубли одной модели у апстримов и региональный вариант, тиры pricing,
# настоящая grok-4-fast и не-текстовая запись; DeepInfra — $/1M в
# metadata.pricing, эмбеддинг и модель без pricing.
REQUESTY = [
    {"id": "parasail/deepseek-v4.1-flash-1214", "api": "chat",
     "supports_output_text": True, "model_canonical_name": "deepseek-v4.1-flash-1214",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 1.5e-07,
                  "caching_price": 1.5e-07, "cached_price": 3e-09,
                  "output_price": 6e-07}]},
    {"id": "deepinfra/deepseek-v4.1-flash-1214", "api": "chat",
     "supports_output_text": True, "model_canonical_name": "deepseek-v4.1-flash-1214",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 9.8e-08,
                  "cached_price": 2.94e-09, "output_price": 2.94e-07}]},
    {"id": "bedrock/gpt-6.3-astra@us-east-1", "api": "chat",
     "supports_output_text": True, "model_canonical_name": "gpt-6.3-astra",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 8.8e-06,
                  "caching_price": 1.1e-05, "cached_price": 4.4e-07,
                  "output_price": 4.4e-05},
                 {"prompt_tokens_threshold": 272000, "input_price": 1.76e-05,
                  "caching_price": 2.2e-05, "cached_price": 8.8e-07,
                  "output_price": 6.6e-05}]},
    {"id": "azure/gpt-6.3-astra", "api": "chat",
     "supports_output_text": True, "model_canonical_name": "gpt-6.3-astra",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 8.8e-06,
                  "caching_price": 1.1e-05, "cached_price": 4.4e-07,
                  "output_price": 4.4e-05}]},
    {"id": "xai/grok-4-fast", "api": "chat",
     "supports_output_text": True, "model_canonical_name": "grok-4-fast",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 2e-07,
                  "output_price": 5e-07}]},
    {"id": "google/nano-banana-2", "api": "chat",
     "supports_output_text": False, "model_canonical_name": "nano-banana-2",
     "pricing": [{"prompt_tokens_threshold": 0, "input_price": 1e-06,
                  "output_price": 2e-06}]},
]

DEEPINFRA = [
    {"id": "deepseek-ai/DeepSeek-R1-0528",
     "metadata": {"tags": ["chat", "prompt_cache", "reasoning"],
                  "pricing": {"input_tokens": 0.5, "output_tokens": 2.15,
                              "cache_read_tokens": 0.35}}},
    {"id": "deepseek-ai/DeepSeek-V4.1-Flash-1214",
     "metadata": {"tags": ["chat", "vlm", "vision", "prompt_cache", "reasoning"],
                  "pricing": {"input_tokens": 0.098, "output_tokens": 0.294,
                              "cache_read_tokens": 0.00294}}},
    {"id": "Qwen/Qwen3-Embedding-8B",
     "metadata": {"tags": ["embed"],
                  "pricing": {"input_tokens": 0.01, "output_tokens": 0}}},
    {"id": "google/nano-banana-2", "metadata": {"tags": ["image-gen"]}},
]

NOVITA = [
    {"id": "deepseek/deepseek-v4.1-flash-1214", "display_name": "DeepSeek V4.1 Flash 1214",
     "output_modalities": ["text"],
     "pricing": {"prompt": {"origin_price_per_m_decimal": "0.3",
                           "price_per_m_decimal": "0.3"},
                 "completion": {"origin_price_per_m_decimal": "1.2",
                                "price_per_m_decimal": "1.2"},
                 "input_cache_read": {"origin_price_per_m_decimal": "0.006",
                                      "price_per_m_decimal": "0.006"}}},
    {"id": "tencent/hy4", "display_name": "Hy4", "output_modalities": ["text"],
     "pricing": {"prompt": {"origin_price_per_m_decimal": "0.834",
                            "price_per_m_decimal": "0.417"},
                 "completion": {"origin_price_per_m_decimal": "2.501",
                                "price_per_m_decimal": "1.2505"},
                 "input_cache_read": {"origin_price_per_m_decimal": "0.042",
                                      "price_per_m_decimal": "0.021"}}},
    {"id": "ming-image-0.1-design", "display_name": "Ming Image",
     "output_modalities": ["text", "image", "video", "audio"],
     "pricing": {"completion": {"price_per_m_decimal": "0.1"}}},
]


def _rec(model_id, price, list_price=None):
    return {"id": model_id, "name": model_id, "input": price, "output": price,
            "cache_read": price,
            "list_input": list_price, "list_output": list_price,
            "list_cache_read": list_price, "url": None}


def test_adapters_units_and_tiers():
    vercel = po.parse_vercel(VERCEL)
    assert [r["id"] for r in vercel] == [
        "anthropic/claude-fable-5.2", "meta/muse-ember-1.1"], vercel
    fable = vercel[0]
    assert fable["input"] == 8.0 and fable["output"] == 40.0, fable
    assert abs(fable["cache_read"] - 0.2) < 1e-9, fable
    assert vercel[1]["input"] == 0.0  # бесплатная языковая модель сохранена

    openrouter = po.parse_openrouter(OPENROUTER)
    assert [r["id"] for r in openrouter] == [
        "anthropic/claude-sonnet-5.5", "meta/muse-ember-1.1:free",
        "morph/morph-v3-fast"], openrouter
    assert openrouter[0]["input"] == 2.0  # override на $4 проигнорирован

    kilo = po.parse_kilo(KILO)
    assert [r["id"] for r in kilo] == [
        "anthropic/claude-sonnet-5.5", "upstage/solar-mini-4-5-free",
        "openai/gpt-6.3-astra"], kilo

    opencode = po.parse_opencode(OPENCODE)
    assert [r["id"] for r in opencode] == ["claude-fable-5-1", "big-pickle"], opencode
    assert opencode[0]["input"] == 10.0 and opencode[0]["cache_read"] == 0.25, opencode[0]

    nous = po.parse_nous(NOUS)
    assert len(nous) == 2, nous
    discounted = nous[0]
    assert abs(discounted["input"] - 0.135) < 1e-12, discounted
    assert abs(discounted["list_input"] - 0.15) < 1e-12, discounted
    assert abs(po.record_blended(discounted) - 0.08289) < 1e-9
    assert abs(po.record_list_blended(discounted) - 0.0921) < 1e-9
    print("adapters units and tiers: OK")


def test_blended_no_cache():
    assert po.blended_from_prices(2.0, 10.0, None) == 2.8
    assert abs(po.blended_from_prices(2.0, 10.0, 0.1) - 1.47) < 1e-12
    print("blended no cache: OK")


def test_grouping():
    snapshot = {"providers": {
        "vercel": {"models": po.parse_vercel(VERCEL)},
        "openrouter": {"models": po.parse_openrouter(OPENROUTER)},
        "kilo": {"models": po.parse_kilo(KILO)},
    }}
    rows = {r["key"]: r for r in po.build_groups(snapshot, now=NOW)}

    sonnet = rows["claude-sonnet-5-5"]
    assert set(sonnet["providers"]) == {"openrouter", "kilo"}, sonnet
    assert sonnet["best_provider"] == "openrouter", sonnet
    assert abs(sonnet["best_blended"] - 1.47) < 1e-12, sonnet
    assert not sonnet["is_offer"] and not sonnet["is_new"], sonnet

    ember = rows["muse-ember-1-1"]
    assert set(ember["providers"]) == {"vercel", "openrouter"}, ember
    assert ember["is_free"] and ember["is_offer"] and ember["best_blended"] == 0, ember
    print("grouping: OK")


def test_canonical_name():
    """Подпись группы по приоритету источников, не по лучшей цене:
    цена и ссылка остаются от лучшего, «Qwen: Qwen…» без повтора бренда."""
    assert po.clean_model_name("Qwen: Qwen4 35B A3B") == "Qwen4 35B A3B"
    assert po.clean_model_name("Google: Gemma 4 31B") == "Google: Gemma 4 31B"
    by_provider = {
        "deepinfra": {"name": "Qwen4-Max", "blended": 0.75},
        "openrouter": {"name": "Qwen: Qwen4 Max", "blended": 0.76},
        "vercel": {"name": "Qwen 4 Max", "blended": 1.175},
    }
    assert po.canonical_name(by_provider) == "Qwen 4 Max"
    assert po.canonical_name({
        "requesty": {"name": "qwen3.8-flash-next", "blended": 0.125}
    }) == "qwen3.8-flash-next"

    deep = _rec("Qwen/Qwen4-Max", 0.75)
    deep["name"] = "Qwen4-Max"
    or_rec = _rec("qwen/qwen4-max", 0.76)
    or_rec["name"] = "Qwen: Qwen4 Max"
    or_rec["url"] = "https://openrouter.ai/qwen/qwen4-max"
    vercel = po.parse_vercel([{
        "id": "alibaba/qwen4-max", "name": "Qwen 4 Max", "type": "language",
        "pricing": {"input": "0.000001175", "output": "0.000001175"},
    }])[0]
    rows = po.build_groups({"providers": {
        "deepinfra": {"models": [deep]},
        "openrouter": {"models": [or_rec]},
        "vercel": {"models": [vercel]},
    }})
    row = rows[0]
    assert row["name"] == "Qwen 4 Max", row
    assert row["best_provider"] == "deepinfra", row
    assert row["url"] is None, "ссылка остаётся от лучшего (DeepInfra), не подтягивается"
    print("canonical name: OK")


def test_detector_boundaries():
    snapshot = {"providers": {"nous": {"models": [
        _rec("lab/model-9pct", 91.0, list_price=100.0),
        _rec("lab/model-10pct", 90.0, list_price=100.0),
        _rec("lab/model-drop", 85.0),
        _rec("lab/model-flat", 95.0),
        _rec("lab/model-new", 5.0),
    ]}}}
    history = [{
        "fetched_at": "2026-12-06T00:00:00+00:00",
        "providers": {"nous": {"models": [
            _rec("lab/model-drop", 100.0),
            _rec("lab/model-flat", 100.0),
        ]}},
    }]
    rows = {r["key"]: r for r in po.build_groups(snapshot, history, now=NOW)}
    assert not rows["model-9pct"]["is_offer"], rows["model-9pct"]
    assert rows["model-10pct"]["is_offer"], rows["model-10pct"]
    assert abs(rows["model-10pct"]["discount_pct"] - 10.0) < 1e-9
    assert rows["model-drop"]["is_offer"], rows["model-drop"]
    assert abs(rows["model-drop"]["drop_pct"] - 15.0) < 1e-9
    assert not rows["model-flat"]["is_offer"], rows["model-flat"]
    assert rows["model-new"]["is_new"] and not rows["model-flat"]["is_new"]

    # История младше 7 дней недельным снимком не считается.
    fresh = [{"fetched_at": "2026-12-13T00:00:00+00:00",
              "providers": {"nous": {"models": [_rec("lab/model-drop", 100.0)]}}}]
    rows = {r["key"]: r for r in po.build_groups(snapshot, fresh, now=NOW)}
    assert rows["model-drop"]["drop_pct"] is None, rows["model-drop"]
    assert not rows["model-new"]["is_new"], rows["model-new"]
    print("detector boundaries: OK")


def test_sync_resilience():
    payloads = {
        "vercel": {"data": [VERCEL[0]]},
        "nous": {"data": [NOUS[0]]},
    }
    failing = set()

    def fake_fetch(provider_key, url):
        if provider_key in failing:
            raise RuntimeError("boom")
        return payloads[provider_key]

    later = datetime(2026, 12, 15, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory(prefix="bench_offers_") as tmp:
        snap = Path(tmp) / "offers_snapshot.json"
        hist = Path(tmp) / "offers_history.jsonl"
        kw = dict(fetch_fn=fake_fetch, providers=["vercel", "nous"],
                  snapshot_path=snap, history_path=hist)

        assert sync_offers.sync(now=NOW, skip_if_unchanged=True, **kw) == 0
        first_text = snap.read_text(encoding="utf-8")
        assert len(hist.read_text(encoding="utf-8").strip().splitlines()) == 1

        # Неизменённый синк: снапшот не переписан, история не дополнена.
        assert sync_offers.sync(now=later, skip_if_unchanged=True, **kw) == 0
        assert snap.read_text(encoding="utf-8") == first_text
        assert len(hist.read_text(encoding="utf-8").strip().splitlines()) == 1

        # Один шлюз упал: его прошлый блок сохранён, остальные обновились.
        changed_nous = {"data": [dict(NOUS[0], pricing={
            **NOUS[0]["pricing"], "prompt": "0.0000001"})]}
        payloads["nous"] = changed_nous
        failing.add("vercel")
        assert sync_offers.sync(now=later, skip_if_unchanged=True, **kw) == 0
        snapshot = po.load_snapshot(snap)
        assert snapshot["providers"]["vercel"]["models"][0]["input"] == 8.0
        assert abs(snapshot["providers"]["nous"]["models"][0]["input"] - 0.1) < 1e-12
        assert len(hist.read_text(encoding="utf-8").strip().splitlines()) == 2

        # Упали все: код 1, снапшот не тронут.
        before = snap.read_text(encoding="utf-8")
        failing.add("nous")
        assert sync_offers.sync(now=later, **kw) == 1
        assert snap.read_text(encoding="utf-8") == before
    print("sync resilience: OK")


def test_subscription_active_filter():
    entries = [
        {"provider": "X", "valid_until": "2020-01-01"},
        {"provider": "Y", "valid_until": "2999-01-01"},
        {"provider": "Z", "valid_until": None},
        {"provider": "W", "valid_until": "bogus"},
        {"provider": "Devin"},
    ]
    active = po.active_subscription_offers(entries, today=date(2026, 12, 14))
    assert [e["provider"] for e in active] == ["Y", "Z", "Devin"], active
    print("subscription active filter: OK")


def test_board_aliases_and_annotate():
    slugs = {"claude-4-5-haiku", "kimi-k3-2-flash", "plain-model"}
    assert po.board_slug_for_key("plain-model", slugs) == "plain-model"
    assert po.board_slug_for_key("claude-haiku-4-5", slugs) == "claude-4-5-haiku"
    # Похожее имя без алиаса не связывается.
    assert po.board_slug_for_key("kimi-k3", slugs) is None
    assert po.board_slug_for_key("unknown-model", slugs) is None

    rows = [{"key": "claude-haiku-4-5"}, {"key": "plain-model"}, {"key": "other"}]
    board = {
        "claude-4-5-haiku": {"personal": 5.6, "rank": 69, "price": 1.0},
        "plain-model": {"personal": 40.0, "rank": 3, "price": 2.0},
    }
    po.annotate_board(rows, board)
    assert rows[0]["board_slug"] == "claude-4-5-haiku"
    assert rows[0]["board_personal"] == 5.6 and rows[0]["board_rank"] == 69
    assert rows[1]["board_slug"] == "plain-model"
    assert rows[2]["board_slug"] is None and rows[2]["board_personal"] is None

    # Словарь инъективен, а все цели алиасов существуют в живом реестре.
    assert len(set(po.BOARD_ALIASES.values())) == len(po.BOARD_ALIASES)
    import re
    registry = Path(po.BASE_DIR / "data" / "models.yaml").read_text(encoding="utf-8")
    live_ids = set(re.findall(r"^\s*-\s*id:\s*(\S+)", registry, re.M))
    assert set(po.BOARD_ALIASES.values()) <= live_ids, (
        set(po.BOARD_ALIASES.values()) - live_ids)
    print("board aliases and annotate: OK")


def test_pseudo_router_excluded():
    snapshot = {"providers": {
        "openrouter": {"models": [
            _rec("openrouter/free", 0.0),
            _rec("lab/real-free", 0.0),
        ]},
        "kilo": {"models": [
            _rec("kilo-auto/free", 0.0),
            _rec("openrouter/free", 0.0),
        ]},
    }}
    rows = {r["key"]: r for r in po.build_groups(snapshot, now=NOW)}
    assert "free" not in rows, rows
    assert rows["real"]["is_free"], rows["real"]
    print("pseudo router excluded: OK")


def test_paid_and_effective_best():
    snapshot = {"providers": {
        "openrouter": {"models": [_rec("lab/model-x", 1.0), _rec("lab/model-y", 0.0)]},
        "vercel": {"models": [_rec("lab/model-x", 1.04), _rec("lab/model-y", 2.0)]},
    }}
    rows = {r["key"]: r for r in po.build_groups(snapshot, now=NOW)}
    assert rows["model-x"]["paid_blended"] == 1.0
    assert rows["model-y"]["paid_blended"] == 2.0  # платный аналог бесплатной

    # Комиссия 5.5% у openrouter переворачивает лучшего: 1.0*1.055 > 1.04.
    best, eff = po.effective_best(rows["model-x"], {"openrouter": 5.5, "vercel": 0.0})
    assert best["provider"] == "vercel" and abs(eff - 1.04) < 1e-12, (best, eff)
    # Без комиссии в словаре провайдер считается без наценки.
    best, eff = po.effective_best(rows["model-x"], {})
    assert best["provider"] == "openrouter" and eff == 1.0
    print("paid analogue and effective best: OK")


def test_gateway_registry_loader_and_fees():
    import json as _json
    with tempfile.TemporaryDirectory(prefix="bench_offers_") as tmp:
        bad = Path(tmp) / "broken.json"
        bad.write_text("{nope", encoding="utf-8")
        assert po.load_gateway_registry(bad) == []
        assert po.load_gateway_registry(Path(tmp) / "missing.json") == []
        good = Path(tmp) / "registry.json"
        good.write_text(_json.dumps([
            {"key": "openrouter", "fee_pct": 5.5},
            {"key": "vercel", "fee_pct": 0},
            {"key": "nous", "fee_pct": None},
            "junk",
        ]), encoding="utf-8")
        entries = po.load_gateway_registry(good)
        assert [e["key"] for e in entries] == ["openrouter", "vercel", "nous"], entries
        fees = po.gateway_fees(entries + [{"key": "bad", "fee_pct": "x"},
                                          {"key": "bool", "fee_pct": True}])
        assert fees == {"openrouter": 5.5, "vercel": 0.0}, fees
    print("gateway registry loader and fees: OK")


def test_new_gateway_adapters():
    requesty = po.parse_requesty(REQUESTY)
    by_group = {po.group_key(r["id"]): r for r in requesty}
    # Дубли апстримов схлопнуты: остался самый дешёвый deepinfra-вариант,
    # региональный bedrock и azure свелись к одному gpt-6.3-astra.
    assert set(by_group) == {"deepseek-v4-1-flash-1214", "gpt-6-3-astra",
                             "grok-4-fast"}, by_group
    flash = by_group["deepseek-v4-1-flash-1214"]
    assert flash["id"] == "deepinfra/deepseek-v4.1-flash-1214", flash
    assert abs(flash["input"] - 0.098) < 1e-9, flash  # за токен × 1e6
    assert abs(flash["output"] - 0.294) < 1e-9, flash
    assert abs(flash["cache_read"] - 0.00294) < 1e-12, flash
    astra = by_group["gpt-6-3-astra"]
    assert "@" not in astra["id"], astra  # регион срезан с базового id
    assert abs(astra["input"] - 8.8) < 1e-9, astra  # тир с порогом 0, не 272K

    deepinfra = po.parse_deepinfra(DEEPINFRA)
    by_id = {r["id"]: r for r in deepinfra}
    assert set(by_id) == {"deepseek-ai/DeepSeek-R1-0528",
                          "deepseek-ai/DeepSeek-V4.1-Flash-1214"}, by_id
    r1 = by_id["deepseek-ai/DeepSeek-R1-0528"]
    assert r1["input"] == 0.5 and r1["output"] == 2.15, r1  # $/1M уже, без ×1e6
    assert r1["cache_read"] == 0.35, r1
    # Кросс-проверка единиц: прямой DeepInfra и его же маршрут в Requesty
    # дают ту же цену за 1M.
    assert abs(by_id["deepseek-ai/DeepSeek-V4.1-Flash-1214"]["input"]
               - flash["input"]) < 1e-12

    novita = po.parse_novita(NOVITA)
    nov_by_id = {r["id"]: r for r in novita}
    assert set(nov_by_id) == {"deepseek/deepseek-v4.1-flash-1214",
                              "tencent/hy4"}, nov_by_id
    hy4 = nov_by_id["tencent/hy4"]
    assert hy4["input"] == 0.417 and hy4["list_input"] == 0.834, hy4
    assert hy4["output"] == 1.2505 and hy4["cache_read"] == 0.021, hy4
    # Скидка 50% к origin попадает в детектор групп.
    snap = {"providers": {"novita": {"models": novita}}}
    rows = {r["key"]: r for r in po.build_groups(snap, now=NOW)}
    assert rows["hy4"]["is_offer"] and abs(rows["hy4"]["discount_pct"] - 50.0) < 1e-9
    print("new gateway adapters: OK")


def test_sync_zero_records_keeps_previous():
    """Пустой каталог после парсинга — сбой шлюза: прежний блок сохраняется,
    снапшот не переписывается (правило «ноль = поломка», не пустой список)."""
    with tempfile.TemporaryDirectory(prefix="bench_offers_") as tmp:
        snap = Path(tmp) / "offers_snapshot.json"
        hist = Path(tmp) / "offers_history.jsonl"
        snap.write_text(json.dumps({"fetched_at": "2026-12-11T00:00:00+00:00",
            "providers": {"requesty": {"fetched_at": "2026-12-11T00:00:00+00:00",
                                       "models": [_rec("lab/old", 1.0)]}}}),
            encoding="utf-8")
        before = snap.read_text(encoding="utf-8")

        def fake_fetch(provider_key, url):
            return {"data": [{"id": "lab/image", "api": "chat",
                              "supports_output_text": False,
                              "pricing": [{"prompt_tokens_threshold": 0,
                                           "input_price": 1e-06,
                                           "output_price": 2e-06}]}]}

        code = sync_offers.sync(fetch_fn=fake_fetch, providers=["requesty"],
                                snapshot_path=snap, history_path=hist, now=NOW)
        assert code == 1, code
        assert snap.read_text(encoding="utf-8") == before
    print("sync zero-records guard: OK")


if __name__ == "__main__":
    test_adapters_units_and_tiers()
    test_blended_no_cache()
    test_grouping()
    test_canonical_name()
    test_detector_boundaries()
    test_sync_resilience()
    test_subscription_active_filter()
    test_board_aliases_and_annotate()
    test_pseudo_router_excluded()
    test_paid_and_effective_best()
    test_gateway_registry_loader_and_fees()
    test_new_gateway_adapters()
    test_sync_zero_records_keeps_previous()
    print("test_offers: ALL OK")
