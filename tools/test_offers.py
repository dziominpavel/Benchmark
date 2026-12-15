#!/usr/bin/env python3
"""Unit tests для provider_offers.py и sync_offers.py (capability provider-offers).

Фикстуры — обрезанные живые payloads пяти шлюзов (декабрь 2026): проверяются
единицы ($/токен vs $/1M), отсечение тиров и не-текстовых моделей, blended,
группировка, детектор на границах 10%, устойчивость синка, фильтр подписок.
Рабочие data/external/offers_* не изменяются (только tmp).
"""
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


if __name__ == "__main__":
    test_adapters_units_and_tiers()
    test_blended_no_cache()
    test_grouping()
    test_detector_boundaries()
    test_sync_resilience()
    test_subscription_active_filter()
    print("test_offers: ALL OK")
