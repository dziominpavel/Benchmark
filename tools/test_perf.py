#!/usr/bin/env python3
"""
test_perf.py — бюджетные замеры консоли на целевом масштабе.

Синтетическое хранилище: 1000 активных моделей (без журнала
вердиктов — генератор индекса V2 его не читает). Проверяет:

  * главная и переключение фильтров — ≤0.5 с;
  * повторные запросы без изменения данных — в тех же бюджетах;
  * страница модели — ≤1 с;
  * предложения (режим «Мои модели» поверх доски на 1000 моделей) и
    страница шлюзов — в бюджетах страницы/типичном;
  * пересчёт `data/index.json` — ≤1 с;
  * `elo.run_check()` (актуальность индекса) — ≤0.5 с.

Замеры — Flask test client в этом же процессе + прямые вызовы
генератора; холодный путь — после явного сброса мемо-слоя
(`data_cache.clear()`), в каждом окне замера собирается мусор
тест-харнесса (`gc.collect()`).

Запуск: python tools/test_perf.py
Множитель бюджета — BENCH_PERF_FACTOR. По умолчанию 1.5: на Windows
холодный старт стабильно выше номинала из-за файлового кэша и антивируса.
Строгий замер на тихой машине: BENCH_PERF_FACTOR=1 python tools/test_perf.py.
"""

from __future__ import annotations

import gc
import json
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_cache
import external_rating
import elo
import provider_offers
import server

N_MODELS = 1000
SEED = 42

BUDGET_TYPICAL = 0.5      # главная/фильтры
BUDGET_PEAK_MAIN = 1.0    # главная, холодный путь
BUDGET_PAGE = 1.0         # страница модели, пересчёт индекса
BUDGET_CHECK = 0.5        # elo.run_check()


DEFAULT_PERF_FACTOR = 1.5


def _perf_factor() -> float:
    """Множитель бюджета из BENCH_PERF_FACTOR для загруженных машин и CI."""
    raw = os.environ.get("BENCH_PERF_FACTOR", "").strip()
    if not raw:
        return DEFAULT_PERF_FACTOR
    try:
        value = float(raw)
    except ValueError:
        raise SystemExit(f"BENCH_PERF_FACTOR: не число: {raw!r}") from None
    if value <= 0:
        raise SystemExit(f"BENCH_PERF_FACTOR: должно быть > 0, получено {value!r}")
    return value


PERF_FACTOR = _perf_factor()

FAILURES: list[str] = []


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _model_ids() -> list[str]:
    return [f"perf-{i:04d}" for i in range(N_MODELS)]


def _models_yaml(ids: list[str]) -> str:
    lines = ["models:"]
    for i, mid in enumerate(ids):
        lines += [
            f"  - id: {mid}",
            f"    name: Perf Model {i:04d}",
            "    added: 2026-01-01",
            "    status: active",
        ]
    return "\n".join(lines) + "\n"


def _snapshot_text(ids: list[str]) -> str:
    """Снапшот фикстуры: все синтетические модели оценены."""
    evals = {
        "aa_briefcase": 1600, "automation_bench": 70.0, "gdp_pdf": 20.0,
        "frontier_code": 45.0, "terminal_bench": 55.0,
        "terminal_bench_science": 60.0, "critpt_hard": 65.0,
        "omniscience_accuracy": 70.0, "omniscience_non_hallucination": 45.0,
        "hle_diamond": 70.0,
    }
    entry = {"effort_used": "max", "aa_index": 55, "evaluations": evals}
    return json.dumps({
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": "5.0.2",
        "models": {mid: entry for mid in ids},
    }, ensure_ascii=False)


def _arena_snapshot_text(ids):
    """Arena-снапшот целевого масштаба: запись у каждой модели реестра."""
    return json.dumps({
        "fetched_at": "2026-12-21T12:00:00+00:00",
        "leaderboard_date": "2026-12-21",
        "total_models": len(ids),
        "total_votes": len(ids) * 2000,
        "models": {
            mid: {
                "arena_model": f"Model {i} (Max)", "effort": "max",
                "rank": i + 1, "score": 1900.0 - i, "ci_95": 15.0,
                "votes": 2000, "frozen": False,
            }
            for i, mid in enumerate(ids)
        },
    }, ensure_ascii=False)


def _offers_snapshot_text() -> str:
    """Снапшот предложений поверх синтетической доски (perf-0000/0001)."""
    def rec(mid, price):
        return {"id": mid, "name": mid, "input": price, "output": price,
                "cache_read": price, "list_input": None, "list_output": None,
                "list_cache_read": None, "url": None}
    stamp = "2026-12-11T00:00:00+00:00"
    return json.dumps({
        "fetched_at": stamp,
        "providers": {
            "openrouter": {"fetched_at": stamp, "models": [
                rec("lab/perf-0000", 1.0), rec("lab/perf-0001", 2.0),
                rec("lab/freebie", 0.0)]},
            "vercel": {"fetched_at": stamp, "models": [
                rec("lab/perf-0000", 1.04)]},
        },
    }, ensure_ascii=False)


def _gateway_registry_text() -> str:
    return json.dumps([
        {"key": "openrouter", "label": "OpenRouter",
         "url": "https://openrouter.ai", "class": "synced", "fee_pct": 5.5,
         "fee_note": "5.5%", "fee_source": "fixture", "free_note": None,
         "note": "fixture"},
    ], ensure_ascii=False)


@contextmanager
def _perf_storage():
    """tmp-хранилище на целевом масштабе с подменой путей elo/server/lookups."""
    ids = _model_ids()
    with tempfile.TemporaryDirectory(prefix="bench_perf_") as tmp_str:
        tmp = Path(tmp_str)
        paths = {
            "tmp": tmp,
            "models": tmp / "models.yaml",
            "snapshot": tmp / "aa_snapshot.json",
            "arena_snapshot": tmp / "arena_snapshot.json",
            "index": tmp / "index.json",
            "offers_snapshot": tmp / "offers_snapshot.json",
            "offers_history": tmp / "offers_history.jsonl",
            "gateway_registry": tmp / "gateway_registry.json",
            "subscriptions": tmp / "subscription_offers.json",
        }
        _write(paths["models"], _models_yaml(ids))
        _write(paths["snapshot"], _snapshot_text(ids))
        _write(paths["arena_snapshot"], _arena_snapshot_text(ids))
        _write(paths["offers_snapshot"], _offers_snapshot_text())
        _write(paths["offers_history"], "")
        _write(paths["gateway_registry"], _gateway_registry_text())
        _write(paths["subscriptions"], "[]\n")

        saved = {
            "elo.MODELS_PATH": elo.MODELS_PATH,
            "elo.INDEX_PATH": elo.INDEX_PATH,
            "external_rating.SNAPSHOT_PATH": external_rating.SNAPSHOT_PATH,
            "external_rating.ARENA_SNAPSHOT_PATH": external_rating.ARENA_SNAPSHOT_PATH,
            "server.INDEX_PATH": server.INDEX_PATH,
            "provider_offers.SNAPSHOT_PATH": provider_offers.SNAPSHOT_PATH,
            "provider_offers.HISTORY_PATH": provider_offers.HISTORY_PATH,
            "provider_offers.GATEWAY_REGISTRY_PATH": provider_offers.GATEWAY_REGISTRY_PATH,
            "provider_offers.SUBSCRIPTIONS_PATH": provider_offers.SUBSCRIPTIONS_PATH,
        }
        elo.MODELS_PATH = paths["models"]
        elo.INDEX_PATH = paths["index"]
        external_rating.SNAPSHOT_PATH = paths["snapshot"]
        external_rating.ARENA_SNAPSHOT_PATH = paths["arena_snapshot"]
        server.INDEX_PATH = paths["index"]
        provider_offers.SNAPSHOT_PATH = paths["offers_snapshot"]
        provider_offers.HISTORY_PATH = paths["offers_history"]
        provider_offers.GATEWAY_REGISTRY_PATH = paths["gateway_registry"]
        provider_offers.SUBSCRIPTIONS_PATH = paths["subscriptions"]
        data_cache.clear()
        try:
            yield paths
        finally:
            data_cache.clear()
            elo.MODELS_PATH = saved["elo.MODELS_PATH"]
            elo.INDEX_PATH = saved["elo.INDEX_PATH"]
            external_rating.SNAPSHOT_PATH = saved["external_rating.SNAPSHOT_PATH"]
            external_rating.ARENA_SNAPSHOT_PATH = saved["external_rating.ARENA_SNAPSHOT_PATH"]
            server.INDEX_PATH = saved["server.INDEX_PATH"]
            provider_offers.SNAPSHOT_PATH = saved["provider_offers.SNAPSHOT_PATH"]
            provider_offers.HISTORY_PATH = saved["provider_offers.HISTORY_PATH"]
            provider_offers.GATEWAY_REGISTRY_PATH = saved["provider_offers.GATEWAY_REGISTRY_PATH"]
            provider_offers.SUBSCRIPTIONS_PATH = saved["provider_offers.SUBSCRIPTIONS_PATH"]


def _timed(fn, *args, **kwargs):
    """Замер с гигиеной: перед окном собирается мусор тест-харнесса."""
    gc.collect()
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, time.perf_counter() - t0


def _check(label: str, seconds: float, budget: float) -> None:
    effective = budget * PERF_FACTOR
    status = "OK" if seconds <= effective else "FAIL"
    print(f"  {label:<52} {seconds:6.3f} с  (бюджет {effective:.2f} с)  {status}")
    if seconds > effective:
        FAILURES.append(f"{label}: {seconds:.3f} с > {effective:.2f} с")


def test_perf_budgets() -> None:
    ids = _model_ids()
    with _perf_storage() as paths:
        # 0. Индекс собирается по схеме v3 и актуален.
        idx = elo.generate_index()
        elo.save_index(idx)
        assert idx["version"] == 3, idx.get("version")
        assert len(idx["models"]) == N_MODELS
        assert "elo_history" not in idx and "matchups_digest" not in idx
        assert not elo.is_index_stale(idx), "свежий индекс помечен устаревшим"

        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # A. Главная и фильтры на полном реестре.
        data_cache.clear()
        resp, dt = _timed(lambda: client.get("/"))
        assert resp.status_code == 200, f"GET / → {resp.status_code}"
        _check("главная, холодная (1000 моделей)", dt, BUDGET_TYPICAL)

        _, dt = _timed(lambda: client.get("/"))
        _check("главная, повторный запрос", dt, BUDGET_TYPICAL)

        filters = [
            ("/?filter=all", "фильтр «Все»"),
            ("/?filter=archived", "фильтр «Архивные»"),
            ("/?sort=name&dir=asc", "сортировка по имени"),
            ("/?sort=coding&dir=desc", " сортировка по категории"),
        ]
        for url, label in filters:
            resp, dt = _timed(lambda u=url: client.get(u))
            assert resp.status_code == 200, f"GET {url} → {resp.status_code}"
            _check(label, dt, BUDGET_TYPICAL)
        _, dt = _timed(lambda: client.get("/?filter=all"))
        _check("фильтр «Все», повторный клик", dt, BUDGET_TYPICAL)

        # Живой поиск главной: сервер отдаёт полный пул строк (1000).
        resp, dt = _timed(lambda: client.get("/?q=perf-0001"))
        assert resp.status_code == 200, f"GET /?q=... → {resp.status_code}"
        html = resp.get_data(as_text=True)
        assert html.count("data-search=") == N_MODELS, (
            f"в разметке {html.count('data-search=')} строк пула вместо {N_MODELS}"
        )
        _check("главная, живой поиск (?q=...) — полный пул", dt, BUDGET_TYPICAL)

        _, dt = _timed(lambda: client.get("/?q=perf-0001"))
        _check("главная, живой поиск (?q=...), повторный", dt, BUDGET_TYPICAL)

        # B. Холодные главная и страница модели после сброса мемо.
        data_cache.clear()
        resp, dt = _timed(lambda: client.get("/"))
        assert resp.status_code == 200
        _check("главная, холодная (предел: 1000 моделей)", dt, BUDGET_PEAK_MAIN)

        _, dt = _timed(lambda: client.get("/"))
        _check("главная, повторный запрос (предел)", dt, BUDGET_TYPICAL)

        data_cache.clear()
        resp, dt = _timed(lambda: client.get("/model/perf-0000"))
        html = resp.get_data(as_text=True)
        assert resp.status_code == 200, f"GET /model/perf-0000 → {resp.status_code}"
        assert "Итоговый балл" in html
        _check("страница модели, холодная", dt, BUDGET_PAGE)

        # B2. Предложения поверх доски на 1000 моделей + страница шлюзов:
        # join с доской идёт по мемо-индексу, снапшот предложений читается
        # с диска на каждый запрос (как в проде).
        resp, dt = _timed(lambda: client.get("/offers"))
        html = resp.get_data(as_text=True)
        assert resp.status_code == 200, f"GET /offers → {resp.status_code}"
        assert 'data-group-key="perf-0000"' in html, "perf-0000 не попал в «Мои модели»"
        _check("предложения «Мои модели» (доска 1000)", dt, BUDGET_PAGE)

        _, dt = _timed(lambda: client.get("/offers"))
        _check("предложения «Мои модели», повторный запрос", dt, BUDGET_TYPICAL)

        # Мультивыбор шлюзов и счётчики всех пулов не выводят /offers из бюджета.
        resp, dt = _timed(
            lambda: client.get("/offers?mode=all&provider=openrouter&provider=vercel"))
        assert resp.status_code == 200, f"GET /offers (2 provider) → {resp.status_code}"
        _check("предложения с двумя шлюзами", dt, BUDGET_PAGE)

        resp, dt = _timed(lambda: client.get("/routers"))
        assert resp.status_code == 200, f"GET /routers → {resp.status_code}"
        _check("страница шлюзов", dt, BUDGET_TYPICAL)

        # C. Пересчёт индекса напрямую (генератор V2 без журнала).
        _, dt = _timed(lambda: elo.generate_index())
        _check("elo.generate_index (пересчёт index.json)", dt, BUDGET_PAGE)

        # D. Удалённые страницы V1: быстрые 404.
        assert client.get("/history").status_code == 404
        assert client.get("/stats").status_code == 404
        assert client.get("/task/T-001").status_code == 404
        assert client.get("/add_task").status_code == 404

        # E. Проверка актуальности индекса (--check).
        t0 = time.perf_counter()
        rc = elo.run_check()
        dt = time.perf_counter() - t0
        assert rc == 0, "run_check() нашёл проблемы в синтетическом индексе"
        _check("elo.run_check() (индекс)", dt, BUDGET_CHECK)

    if FAILURES:
        print("\nПревышенные бюджеты:")
        for f in FAILURES:
            print(f"  ✗ {f}")
        raise AssertionError(f"превышено бюджетов: {len(FAILURES)}")
    print("PERF BUDGETS: OK")


if __name__ == "__main__":
    if PERF_FACTOR != 1.0:
        print(f"BENCH_PERF_FACTOR={PERF_FACTOR:g}: бюджеты умножены")
    test_perf_budgets()
    print("\nALL PERF TESTS PASSED")
