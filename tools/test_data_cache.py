#!/usr/bin/env python3
"""
test_data_cache.py — memo-слой консоли и роуты на tmp-фикстурах.

Проверяет:
  * 2.1 — DataKey реагирует на правку журнала и каждого управляющего
    файла (перезапись того же размера ловится по mtime); builder не
    перезапускается при неизменном ключе; clear() сбрасывает мемо;
    параллельные вызовы собирают значение один раз.
  * 2.2 — повторный запрос производных не перечитывает журнал
    (счётчики разбора и хэширования); ensure_index отдаёт тот же
    объект без перечитывания index.json.
  * 2.4 — все GET-роуты отдают 200 на фикстурах; POST /verdict пишет
    событие в журнал, после чего главная снова рендерится.
  * 2.6 — очередь `/settings` постранична (100 строк): сквозная
    нумерация, счётчик = все открытые ячейки, номер вне диапазона
    приводится к граничной странице, первая строка = топ-1.
  * 2.7 — виджет пагинации `/history` и очереди: окно ±2 вокруг
    текущей страницы, троеточия в разрывах (разрыв в одну страницу
    склеивается номером), неактивные стрелки на краях; алгоритм
    pagination_items (страниц <= 10 — все номера подряд).
  * Волна 1 (UI): контраст токенов подписей (AA ≥ 4.5:1), роли
    сообщений, scope="col" у заголовков таблиц, варианты карточки
    рекомендации («Другая пара»), счётчик рематчей, единая сводка,
    компактная плашка прогресса при 100%, favicon и подтверждения.
  * Волна 2 (UI): лента истории с аннулированными (include_voided,
    merge_history_feed, счётчик, перечёркнутая строка с причиной),
    форма «Аннулировать» в строке и в success-строке (POST /verdict/void,
    защита next, отказ без причины), контекст формы после записи
    (победитель в A, таск/дата, matchup_id), дата вердикта, подсказка
    личных встреч (JSON-остров) и обмен A ↔ B.
  * Волна 3 (данные и масштаб): поисковые фильтры истории (task/from/to/
    outcome/pair/only_voided, счётчик «найдено», пустое состояние),
    самодостаточная строка (ссылки моделей, бейдж таска, метка исхода,
    чип matchup_id, якорь id="v-<seq>") и редиректы `?v=`, поле «страница
    №» и «в конец» с сохранением фильтров, поиск и сортировка рейтинга
    (aria-sort, стабильные места), экспорт выборки CSV/JSON, деградация
    слепка (нет поиска, сортировки, комбобокса и экспорта).
  * Волна 4 (глубина): страница задачи /task/<id> (шапка, прогресс,
    список вердиктов 20/стр с пагинацией, 404, task.md) и переходы на
    неё из настроек, истории, очереди и карточки рекомендации; аналитика
    /stats A1–A8 (интервалы, динамика, активность, матрица, группы, ΔELO,
    оппозиция, исходы) и профиль модели (место/тренд, последний матч,
    покрытие по таскам, метаданные, поиск и сортировка «Личных встреч»).
  * Версия и сборка консоли: подвал всех страниц показывает тег последнего
    релиза (vX.Y.Z) и время коммита по Минску с меткой МСК; на странице
    настроек секции «О консоли» нет — метаданные не дублируются; резолверы
    нормализуют источники и откатываются на файл версии.
  * Настройки фильтра: кнопка-раскрывашка в шапке блока «Фильтр»,
    подписи «Режим отображения»/«Сортировка чипов», бейдж не-дефолтных
    настроек.

Запуск: python tools/test_data_cache.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_cache
import elo
import provider_offers
import render_helpers
import server

MODELS_YAML = """\
models:
  - id: alpha
    name: Alpha
    developer: Dev
    provider: Prov
    harness: Harness
    added: 2026-01-01
    status: active
  - id: beta
    name: Beta
    developer: Dev
    provider: Prov
    harness: Harness
    added: 2026-01-01
    status: active
  - id: gamma
    name: Gamma
    developer: Dev
    provider: Prov
    harness: Harness
    added: 2026-01-01
    status: archived
"""

FACET_MODELS_YAML = """\
models:
  - id: alpha
    name: Alpha
    developer: Dev
    provider: Prov
    harness: Codex
    added: 2026-01-01
    status: active
  - id: beta
    name: Beta
    developer: Dev
    provider: Prov
    harness: Codex
    added: 2026-01-01
    status: active
  - id: gamma
    name: Gamma
    developer: Dev
    provider: Prov
    harness: Devin
    added: 2026-01-01
    status: archived
  - id: delta
    name: Delta
    developer: Old
    provider: Cursor
    harness: Cursor
    added: 2026-01-01
    status: archived
"""








def _snapshot_fixture() -> str:
    """Снапшот фикстуры: alpha и beta оценены, gamma в AA отсутствует."""
    def entry(aa_index, scale):
        evals = {
            "aa_briefcase": 1600,
            "automation_bench": 70.0 * scale,
            "gdp_pdf": 20.0 * scale,
            "frontier_code": 45.0 * scale,
            "terminal_bench": 55.0 * scale,
            "terminal_bench_science": 60.0 * scale,
            "critpt_hard": 65.0 * scale,
            "omniscience_accuracy": 70.0 * scale,
            "omniscience_non_hallucination": 45.0 * scale,
            "hle_diamond": 70.0 * scale,
        }
        return {"effort_used": "max", "aa_index": aa_index, "evaluations": evals}

    return json.dumps({
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": "5.0.2",
        "models": {
            "alpha": entry(60, 1.0),
            "beta": entry(50, 0.8),
        },
    }, ensure_ascii=False)


def _many_models_fixture(count: int = 120):
    """Реестр и снимок на count моделей m-000…: для пагинации (>50)."""
    def entry(aa_index, scale):
        evals = {
            "aa_briefcase": 1600,
            "automation_bench": 70.0 * scale,
            "gdp_pdf": 20.0 * scale,
            "frontier_code": 45.0 * scale,
            "terminal_bench": 55.0 * scale,
            "terminal_bench_science": 60.0 * scale,
            "critpt_hard": 65.0 * scale,
            "omniscience_accuracy": 70.0 * scale,
            "omniscience_non_hallucination": 45.0 * scale,
            "hle_diamond": 70.0 * scale,
        }
        return {"effort_used": "max", "aa_index": aa_index, "evaluations": evals}

    models_yaml = "models:\n" + "\n".join(
        f"  - id: m-{i:03d}\n    name: Model {i:03d}\n"
        f"    developer: Dev\n    provider: Prov\n    harness: Harness\n"
        f"    added: 2026-12-01\n    status: active"
        for i in range(count)
    ) + "\n"
    snapshot_text = json.dumps({
        "fetched_at": "2026-12-11T00:00:00+00:00",
        "aa_index_version": "5.0.2",
        "models": {
            f"m-{i:03d}": entry(60, 1.0 - i * 0.001) for i in range(count)
        },
    }, ensure_ascii=False)
    return models_yaml, snapshot_text


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    """Команда git в тестовом репозитории (тихий вывод, ошибка — исключение)."""
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True,
    )


def _offer_rec(model_id, name, price):
    return {"id": model_id, "name": name, "input": price, "output": price,
            "cache_read": price, "list_input": None, "list_output": None,
            "list_cache_read": None, "url": None}


def _offers_snapshot_fixture() -> str:
    """Снапшот предложений: alpha/beta доски, freebie бесплатна вне доски,
    cheap дешёвая вне доски, openrouter/free — псевдо-роутер (change
    offers-board-modes-gateways)."""
    stamp = "2026-12-11T00:00:00+00:00"
    return json.dumps({
        "fetched_at": stamp,
        "providers": {
            "openrouter": {"fetched_at": stamp, "models": [
                _offer_rec("lab/alpha", "Alpha", 1.0),
                _offer_rec("lab/beta", "Beta", 3.0),
                _offer_rec("lab/freebie", "Freebie", 0.0),
                _offer_rec("lab/cheap", "Cheap", 0.01),
                _offer_rec("openrouter/free", "Free Models Router", 0.0),
            ]},
            "vercel": {"fetched_at": stamp, "models": [
                _offer_rec("lab/alpha", "Alpha", 1.04),
            ]},
        },
    }, ensure_ascii=False)


def _gateway_registry_fixture() -> str:
    return json.dumps([
        {"key": "openrouter", "label": "OpenRouter", "url": "https://openrouter.ai",
         "class": "synced", "fee_pct": 5.5, "fee_note": "5.5%",
         "fee_source": "fixture", "free_note": None, "note": "fixture"},
        {"key": "vercel", "label": "Vercel AI Gateway",
         "url": "https://vercel.com/ai-gateway",
         "class": "synced", "fee_pct": 0, "fee_note": "0%",
         "fee_source": "fixture", "free_note": None, "note": "fixture"},
        {"key": "litellm", "label": "LiteLLM", "url": "https://www.litellm.ai",
         "class": "self_hosted", "fee_pct": None, "fee_note": None,
         "fee_source": None, "free_note": None, "note": "fixture"},
    ], ensure_ascii=False)


@contextmanager
def _temp_storage():
    """tmp-хранилище с подменой путей elo/server/lookups на время теста."""
    with tempfile.TemporaryDirectory(prefix="bench_cache_") as tmp_str:
        tmp = Path(tmp_str)
        paths = {
            "tmp": tmp,
            "models": tmp / "models.yaml",
            "index": tmp / "index.json",
            "snapshot": tmp / "aa_snapshot.json",
            "arena_snapshot": tmp / "arena_snapshot.json",
            "offers_snapshot": tmp / "offers_snapshot.json",
            "offers_history": tmp / "offers_history.jsonl",
            "gateway_registry": tmp / "gateway_registry.json",
            "subscriptions": tmp / "subscription_offers.json",
        }
        _write(paths["models"], MODELS_YAML)
        _write(paths["snapshot"], _snapshot_fixture())
        _write(paths["offers_snapshot"], _offers_snapshot_fixture())
        _write(paths["offers_history"], "")
        _write(paths["gateway_registry"], _gateway_registry_fixture())
        _write(paths["subscriptions"], "[]\n")

        import external_rating as _er
        saved = {
            "external_rating.SNAPSHOT_PATH": _er.SNAPSHOT_PATH,
            "external_rating.ARENA_SNAPSHOT_PATH": _er.ARENA_SNAPSHOT_PATH,
            "elo.MODELS_PATH": elo.MODELS_PATH,
            "elo.INDEX_PATH": elo.INDEX_PATH,
            "server.INDEX_PATH": server.INDEX_PATH,
            "provider_offers.SNAPSHOT_PATH": provider_offers.SNAPSHOT_PATH,
            "provider_offers.HISTORY_PATH": provider_offers.HISTORY_PATH,
            "provider_offers.GATEWAY_REGISTRY_PATH": provider_offers.GATEWAY_REGISTRY_PATH,
            "provider_offers.SUBSCRIPTIONS_PATH": provider_offers.SUBSCRIPTIONS_PATH,
        }
        _er.SNAPSHOT_PATH = paths["snapshot"]
        _er.ARENA_SNAPSHOT_PATH = paths["arena_snapshot"]
        elo.MODELS_PATH = paths["models"]
        elo.INDEX_PATH = paths["index"]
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
            _er.SNAPSHOT_PATH = saved["external_rating.SNAPSHOT_PATH"]
            _er.ARENA_SNAPSHOT_PATH = saved["external_rating.ARENA_SNAPSHOT_PATH"]
            elo.MODELS_PATH = saved["elo.MODELS_PATH"]
            elo.INDEX_PATH = saved["elo.INDEX_PATH"]
            server.INDEX_PATH = saved["server.INDEX_PATH"]
            provider_offers.SNAPSHOT_PATH = saved["provider_offers.SNAPSHOT_PATH"]
            provider_offers.HISTORY_PATH = saved["provider_offers.HISTORY_PATH"]
            provider_offers.GATEWAY_REGISTRY_PATH = saved["provider_offers.GATEWAY_REGISTRY_PATH"]
            provider_offers.SUBSCRIPTIONS_PATH = saved["provider_offers.SUBSCRIPTIONS_PATH"]


def test_key_changes_per_file():
    with _temp_storage() as paths:
        key = data_cache.data_key()
        assert data_cache.data_key() == key, "ключ должен быть стабилен без правок"

        # Любой управляющий файл меняет ключ (дописывание меняет размер)
        for name in ("models",):
            path = paths[name]
            path.write_text(
                path.read_text(encoding="utf-8") + "\n", encoding="utf-8",
            )
            new_key = data_cache.data_key()
            assert new_key != key, f"правка {name} не изменила ключ"
            key = new_key
    print("2.1 key changes per file: OK")

def test_data_key_external_digest():
    """Внешний дайджест — последний элемент ключа (models, external)."""
    import external_rating

    with _temp_storage():
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "aa_snapshot.json"
            snap.write_text('{"models": {}}', encoding="utf-8")
            old_snap = external_rating.SNAPSHOT_PATH
            try:
                external_rating.SNAPSHOT_PATH = snap
                data_cache.clear()
                key1 = data_cache.data_key()
                assert len(key1) == 2, "ключ: models, external"
                assert key1[-1] == external_rating.external_digest()
                snap.write_text('{"models": {"x": {}}}', encoding="utf-8")
                key2 = data_cache.data_key()
                assert key2 != key1, "правка снапшота не изменила ключ"
                assert key2[:-1] == key1[:-1], "файловые элементы не должны прыгать"
                assert key2[-1] != key1[-1]
            finally:
                external_rating.SNAPSHOT_PATH = old_snap
                data_cache.clear()
    print("data_key external digest: OK")


def test_builder_runs_once():
    with _temp_storage() as paths:
        calls: list[str] = []

        def builder(name: str):
            calls.append(name)
            return {"name": name, "n": len(calls)}

        v1 = data_cache.cached("x", lambda: builder("x"))
        v2 = data_cache.cached("x", lambda: builder("x"))
        assert v1 is v2, "повторный вызов должен вернуть тот же объект"
        assert calls == ["x"], f"builder перезапущен: {calls}"

        v3 = data_cache.cached("y", lambda: builder("y"))
        assert v3 is not v1 and calls == ["x", "y"]

        # Смена ключа сбрасывает всё: пересобираются оба имени
        paths["models"].write_text(MODELS_YAML + "\n", encoding="utf-8")
        v4 = data_cache.cached("x", lambda: builder("x"))
        assert v4 is not v1, "после смены ключа builder не перезапустился"
        v5 = data_cache.cached("y", lambda: builder("y"))
        assert v5 is not v3, "после смены ключа значение 'y' осталось старым"
        assert calls == ["x", "y", "x", "y"]
    print("2.1 builder runs once: OK")


def test_clear_resets():
    with _temp_storage() as _paths:
        calls: list[int] = []

        def builder():
            calls.append(1)
            return object()

        first = data_cache.cached("z", builder)
        data_cache.clear()
        second = data_cache.cached("z", builder)
        assert second is not first
        assert len(calls) == 2
    print("2.1 clear resets: OK")


def test_parallel_cached_single_build():
    with _temp_storage() as _paths:
        calls: list[int] = []
        results: list[int] = []
        errors: list[BaseException] = []

        def builder():
            time.sleep(0.1)
            calls.append(1)
            return 123

        def worker():
            try:
                results.append(data_cache.cached("slow", builder))
            except BaseException as e:  # noqa: BLE001 — тест печатает ошибку
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors, f"ошибки потоков: {errors}"
        assert results == [123] * 4
        assert len(calls) == 1, f"builder выполнен {len(calls)} раз"
    print("2.1 parallel cached single build: OK")


def test_requests_do_not_reread_journal():
    """ensure_index: повторные запросы не пересобирают индекс (memo по ключу)."""
    with _temp_storage() as paths:
        builds: list[int] = []
        real_generate = elo.generate_index

        def counting_generate():
            builds.append(1)
            return real_generate()

        saved_gen = server.generate_index
        server.generate_index = counting_generate
        try:
            idx1 = server.ensure_index()
            idx2 = server.ensure_index()
            assert idx1 is idx2, "ensure_index пересобрал index без смены ключа"
            assert len(builds) == 1, f"генератор вызван {len(builds)} раз"
            assert paths["index"].exists(), "index.json не сохранён"

            # Правка models.yaml меняет ключ — индекс пересобирается
            paths["models"].write_text(
                MODELS_YAML.replace("name: Alpha", "name: Alpha Two"),
                encoding="utf-8")
            idx3 = server.ensure_index()
            assert idx3 is not idx1, "после смены ключа индекс не пересобран"
            assert len(builds) == 2, f"генератор вызван {len(builds)} раз"
        finally:
            server.generate_index = saved_gen
    print("2.2 requests do not reread journal: OK")

def test_snapshot_staleness():
    now = server.datetime(2026, 12, 20, tzinfo=server.timezone.utc)
    # Протухание — от даты ПРОВЕРКИ (checked_at): старая проверка = мёртвый sync.
    assert not server._check_is_stale("2026-12-19T00:00:00+00:00", now=now)
    assert server._check_is_stale("2026-12-11T00:00:00+00:00", now=now)
    assert server._check_is_stale(None, now=now)
    assert server._check_is_stale("junk", now=now)
    assert server._snapshot_is_stale is server._check_is_stale  # алиас старого имени
    # Янтарная приписка — возраст ДАННЫХ (fetched_at): пусто до 4 дней, далее «N дн.» без верхней границы.
    fetched = "2026-12-16T00:00:00+00:00"
    utc = server.timezone.utc
    assert server._snapshot_aging_label(
        fetched, now=server.datetime(2026, 12, 19, 12, tzinfo=utc)) == ""
    assert server._snapshot_aging_label(
        fetched, now=server.datetime(2026, 12, 20, tzinfo=utc)) == "4 дн. без обновления"
    assert server._snapshot_aging_label(
        fetched, now=server.datetime(2026, 12, 24, tzinfo=utc)) == "8 дн. без обновления"
    assert server._snapshot_aging_label(
        fetched, now=server.datetime(2026, 12, 25, tzinfo=utc)) == "9 дн. без обновления"
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        saved = server._check_is_stale
        try:
            server._check_is_stale = lambda checked_at, now=None: True
            server._snapshot_is_stale = server._check_is_stale
            home = client.get("/").get_data(as_text=True)
            assert "Требуется ручное вмешательство" in home, (
                "нет баннера устаревшего снимка при остановленной синхронизации"
            )
        finally:
            server._check_is_stale = saved
            server._snapshot_is_stale = saved
        saved_aging = server._snapshot_aging_label
        try:
            server._snapshot_aging_label = lambda fetched_at, now=None: "4 дн. без обновления"
            home = client.get("/").get_data(as_text=True)
            assert "4 дн. без обновления" in home, "нет янтарной приписки возраста снимка"
            assert "snapshot-aging" in home
        finally:
            server._snapshot_aging_label = saved_aging
        # Зафиксированная оценка: ≈ и подпись на доске, пояснение в профиле.
        saved_section = server._external_section
        try:
            def _fixed_section(index_data, ids, snapshot=None):
                section = dict(saved_section(index_data, ids, snapshot=snapshot))
                models = dict(section["models"])
                entry = dict(models["alpha"])
                entry["personal_fixed"] = True
                entry["display_fixed"] = True
                entry["frozen"] = True
                models["alpha"] = entry
                section["models"] = models
                return section

            server._external_section = _fixed_section
            home = client.get("/").get_data(as_text=True)
            assert "≈" in home, "нет ≈ у зафиксированной оценки на доске"
            assert "Больше не оценивается · версия " in home, "нет подписи зафиксированной оценки"
            profile = client.get("/model/alpha").get_data(as_text=True)
            assert "Балл измерен по версии" in profile, "нет пояснения в профиле"
            assert "приблизительное" in profile
        finally:
            server._external_section = saved_section
    print("snapshot staleness: OK")


def test_routes_smoke():
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        get_routes = [
            "/",
            "/model/alpha",
            "/model/gamma",
        ]
        for url in get_routes:
            resp = client.get(url)
            assert resp.status_code == 200, (
                f"GET {url} → {resp.status_code}\n{resp.get_data(as_text=True)[:500]}"
            )

        resp = client.get("/model/nope")
        assert resp.status_code == 404, f"GET /model/nope → {resp.status_code}"

        # Волна 1: favicon живой консоли и компактная плашка при 100%
        home_html = client.get("/").get_data(as_text=True)
        assert '<link rel="icon" href="/static/icon.png">' in home_html, (
            "нет favicon живой консоли"
        )
        assert "progress-card" not in home_html, "плашки прогресса на главной быть не должно"
        # portal-logo-back-nav: пилюля «назад» — на вложенных страницах,
        # на главной её нет; портал в живой консоли не появляется
        assert "data-brand-back" not in home_html, "пилюля «назад» на главной лишняя"
        assert "/static/js/brand-back.js" in home_html, "нет скрипта возврата на главной"
        assert "brand-portal" not in home_html, "мини-бренд портала в живой консоли лишний"
        for url in ("/model/alpha", "/offers", "/methodology", "/changelog"):
            page_resp = client.get(url)
            assert page_resp.status_code == 200, f"GET {url} → {page_resp.status_code}"
            page = page_resp.get_data(as_text=True)
            assert "data-brand-back" in page, f"нет пилюли «назад» на {url}"
            assert 'class="brand" href="/"' in page, f"бренд не ведёт на главную на {url}"
            assert "brand-portal" not in page, f"мини-бренд портала в живой консоли на {url}"
        assert "Записать результат" not in home_html, "форма вердикта убрана с главной"
        assert "Рекомендуемые модели к прогону" not in home_html, "sidebar рекомендаций убран"
        assert "Итоговый балл" in home_html, "нет колонки «Итоговый балл»"
        assert 'href="/methodology"' in home_html, "нет ссылки на страницу методики с доски"
        method_resp = client.get("/methodology")
        assert method_resp.status_code == 200, (
            f"GET /methodology → {method_resp.status_code}"
        )
        method_html = method_resp.get_data(as_text=True)
        for label in (
            "FrontierCode-AA 2.0",
            "AA-Briefcase v1.1",
            "Деловые задачи",
            "Знания и точность",
        ):
            assert label in method_html, f"нет «{label}» на странице методики"
        assert "AA Coding Index v" in method_html, "нет имени AA Coding Index с версией AA"
        assert "p2" not in method_html, "токен p2 остался на странице методики"
        assert "знаком «≈»" in method_html, "нет пояснения про зафиксированные оценки"
        # Таблица формул ведёт на якоря подробных разделов той же страницы;
        # внешний URL бенчмарка на AA встречается один раз на раздел —
        # внутри подробной секции, без дубля таблицей формул.
        bench_urls = [meta[2] for meta in server.BENCHMARK_META.values()]
        for key, (_label, _desc, url, _cat) in server.BENCHMARK_META.items():
            assert f'href="#bench-{key}"' in method_html, (
                f"нет якорной ссылки таблицы формул на #{key}"
            )
            assert method_html.count(f'href="{url}"') == bench_urls.count(url), (
                f"URL бенчмарка {key} дублируется на странице методики"
            )
        assert method_html.count("Оригинал на AA ↗") == len(server.BENCHMARK_META) - 1, (
            "внешняя ссылка «Оригинал на AA» должна быть по одной на AA-бенчмарк"
        )
        assert method_html.count("Оригинал на Arena ↗") == 1, (
            "внешняя ссылка «Оригинал на Arena» должна быть одна"
        )
        # Разделы стека, исключений и цены (methodology-stack-price-notes)
        for anchor in ("method-stack", "method-excluded", "method-price"):
            assert f'id="{anchor}"' in method_html, f"нет якоря #{anchor} на странице методики"
        for phrase in (
            "Почему AA Coding Index, а не официальный AA Index",
            "профиль разработчика: программирование получает 65 из 100",
            "Мобильная разработка",
            "Android, Kotlin, Java",
            "Java, Spring, PostgreSQL, веб-приложения",
            "Desktop-приложения под Windows",
            "Science — целиком",
            "Terminal-Bench-Science 15% и FrontierPhysics 10%",
            "HLE-Diamond внутри General",
            "Вес 0 — не значит «не влияет совсем»",
            "Цена: blended за 1M токенов",
            "Цена за задачу AA",
            "не цена вашей конкретной задачи",
            "доля кэш-хитов входного контекста около",
            "DeepSeek V4.1 Flash 1017",
            "blended $0.1842 за 1M",
            "blended $1.4700 за 1M",
            "70% токенов — кэш-хиты",
            "не равна стоимости решённой задачи",
        ):
            assert phrase in method_html, f"нет фразы «{phrase}» на странице методики"
        assert client.get("/stats").status_code == 404, "страница аналитики удалена"
        assert client.get("/history").status_code == 404, "страница истории удалена"
        assert client.get("/history/results").status_code == 404
        assert client.get("/task/T-001").status_code == 404
        assert client.get("/add_task").status_code == 404
        assert client.get("/edit_task/T-001").status_code == 404
        assert client.get("/stats/models/resolve").status_code == 404
        assert 'href="/stats"' not in home_html, "ссылки на аналитику в шапке нет"

        # Настроек, добавления и редактирования моделей больше нет (V2)
        assert client.get("/settings").status_code == 404
        assert client.get("/add").status_code == 404
        assert client.get("/edit/alpha").status_code == 404
        assert 'href="/settings"' not in home_html
        assert "data-settings-toggle" not in home_html, \
            "кнопки настроек слепка в живой консоли нет (change settings-toggle-in-header)"

        # Запись вердиктов удалена (V2 фаза 2, шаг 4): роутов нет
        assert client.post("/verdict", data={}).status_code == 404
        assert client.post("/verdict/void", data={}).status_code == 404

    print("2.4 routes smoke: OK")


def test_changelog_page():
    """Страница /changelog: пользовательский блок CHANGELOG.md без инженерных деталей под ###."""
    # Парсер: перенос строки пункта склеивается, текст под ### не читается,
    # пустая секция [Unreleased] и секция без скобок версии не попадают.
    parsed = server.parse_changelog(
        "## [Unreleased]\n\n"
        "## [9.9.9] — 2026-01-02 (PATCH)\n\n"
        "**Добавлено**\n\n"
        "- Первая строка\n  продолжение пункта.\n"
        "- Второй пункт.\n\n"
        "### Добавлено\n\n"
        "- инженерная деталь, не пункт для пользователя\n\n"
        "## История до введения changelog\n\n"
        "- старая запись\n"
    )
    assert [r["version"] for r in parsed] == ["9.9.9"], parsed
    assert parsed[0]["date"] == "2026-01-02", parsed[0]
    assert parsed[0]["blocks"] == [{
        "label": "Добавлено",
        "entries": ["Первая строка продолжение пункта.", "Второй пункт."],
    }], parsed[0]["blocks"]

    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        resp = client.get("/changelog")
        assert resp.status_code == 200, resp.status_code
        html = resp.get_data(as_text=True)
        version = server.app_version()
        assert f'id="{version}"' in html, "нет секции текущей версии"
        assert "(текущая версия)" in html, "текущая версия не помечена"
        assert "бейджем «новое» в течение недели" in html, (
            "нет пользовательского пункта v1.0.8"
        )
        assert "NEW_MODEL_DAYS" not in html, (
            "инженерная деталь под ### попала на страницу"
        )
        assert f'href="/changelog#{version}"' in html, (
            "подвал без ссылки на список изменений"
        )
        assert 'href="https://github.com/dziominpavel/Benchmark/releases"' in html, (
            "страница изменений без ссылки на релизы GitHub"
        )


def test_version_badge():
    """Версия и сборка: подвал и отсутствие дубля в настройках; фолбэки."""
    version = server.app_version()
    assert re.fullmatch(r"v\d+\.\d+\.\d+", version), (
        f"версия консоли не в формате релизного тега: {version!r}"
    )
    build = server.app_build_time()
    assert re.fullmatch(r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2} МСК", build), (
        f"сборка консоли не в формате даты-времени: {build!r}"
    )
    # Фиксированные моменты: результат не зависит от зоны тестовой машины
    assert server._format_build_time(
        datetime.fromisoformat("2026-10-19T18:23:54+00:00")
    ) == "19.10.2026 21:23 МСК", "UTC-момент не приведён к минскому времени"
    assert server._format_build_time(
        datetime.fromisoformat("2026-10-19T21:23:54+03:00")
    ) == "19.10.2026 21:23 МСК", "момент +03 не совпал с минским временем"
    version_mark = f'<a class="footer-version" href="/changelog#{version}" title="Версия консоли: список изменений">{version}</a>'
    build_mark = f'<span class="footer-build" title="Дата и время сборки">сборка {build}</span>'
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        for url in ("/", "/model/alpha"):
            html = client.get(url).get_data(as_text=True)
            assert version_mark in html, f"{url}: в подвале нет версии {version}"
            assert build_mark in html, f"{url}: в подвале нет сборки {build}"
            assert 'class="brand-version"' not in html, (
                f"{url}: бейдж версии остался в шапке"
            )

        # Слепок витрины (read-only) показывает те же метаданные
        saved = bool(server.app.config.get("READ_ONLY"))
        server.app.config["READ_ONLY"] = True
        try:
            html = client.get("/").get_data(as_text=True)
            assert version_mark in html, "read-only слепок без версии в подвале"
            assert build_mark in html, "read-only слепок без сборки в подвале"
        finally:
            server.app.config["READ_ONLY"] = saved

    # Резолверы: без источников — пусто (блоки скрыты); фолбэки нормализуются
    with tempfile.TemporaryDirectory(prefix="bench_version_") as tmp_str:
        root = Path(tmp_str)
        assert server.resolve_app_version(root) == "", (
            "каталог без версии не должен давать строку"
        )
        assert server.resolve_build_time(root) == "", (
            "каталог без git и файла версии не должен давать строку"
        )
        version_file = root / "pyproject.toml"
        _write(version_file, '[project]\nversion = "1.2.3"\n')
        assert server.resolve_app_version(root) == "v1.2.3", (
            "файл версии не нормализован к vX.Y.Z"
        )
        # Фиксированный epoch: по Минску 06.05.2024 07:08 — тест не зависит
        # от часового пояса машины.
        moment = datetime(2024, 5, 6, 7, 8, tzinfo=server.MINSK_TZ)
        os.utime(version_file, (moment.timestamp(), moment.timestamp()))
        assert server.resolve_build_time(root) == "06.05.2024 07:08 МСК", (
            "фолбэк без git не взял время файла версии"
        )

        # Git-источники приоритетнее: версия — тег, сборка — время коммита
        if shutil.which("git") is None:
            print("    (git недоступен — проверки git-фолбэков пропущены)")
        else:
            _write(root / "readme.txt", "x\n")
            _git(root, "init", "-q")
            _git(root, "add", ".")
            _git(root, "-c", "user.name=Test", "-c", "user.email=test@example.com",
                 "commit", "-q", "-m", "init")
            assert server.resolve_app_version(root) == "v1.2.3", (
                "без тегов версия должна браться из файла"
            )
            commit_iso = subprocess.run(
                ["git", "show", "-s", "--format=%cI", "HEAD"],
                cwd=root, check=True, capture_output=True, text=True,
            ).stdout.strip()
            expected = datetime.fromisoformat(commit_iso).astimezone(
                server.MINSK_TZ
            ).strftime("%d.%m.%Y %H:%M МСК")
            assert server.resolve_build_time(root) == expected, (
                "сборка из git-репозитория не совпала со временем HEAD"
            )
            _git(root, "tag", "v9.9.9")
            assert server.resolve_app_version(root) == "v9.9.9", (
                "тег релиза должен побеждать файл версии"
            )
    print("версия и сборка консоли: OK")


def test_pair_hints_island():
    """Подсказка личных встреч: JSON-остров, обмен сторон, именованные кнопки."""
    with _temp_storage() as _paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert 'id="pair-hints"' not in html, "остров подсказки удалён вместе с sidebar"
        assert "Поменять A ↔ B" not in html
        assert "function swapModels" not in html
        assert "function updatePairHint" not in html
        assert 'id="pairHint"' not in html

        # Параметры формы вердикта в URL игнорируются: формы на главной нет
        html2 = client.get(
            "/?model_a=nope&model_b=beta&task=nope&date=2026-99-99"
        ).get_data(as_text=True)
        assert 'id="verdictForm"' not in html2
        assert '<option value="nope" selected' not in html2
        assert 'value="beta" data-harness' not in html2
    print("wave2 pair hints island: OK")


def _wcag_contrast(fg: tuple[float, float, float], bg: tuple[float, float, float]) -> float:
    """Контраст WCAG 2.x между двумя RGB-цветами (компоненты 0..255)."""
    def _lum(rgb: tuple[float, float, float]) -> float:
        def chan(c: float) -> float:
            c = c / 255.0
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        r, g, b = (chan(x) for x in rgb)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    l1, l2 = _lum(fg), _lum(bg)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def test_tables_scope_col():
    """Все заголовки таблиц консоли имеют scope="col"."""
    with _temp_storage() as _paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        for url in ("/",):
            html = client.get(url).get_data(as_text=True)
            ths = re.findall(r"<th\b[^>]*>", html)
            assert ths, f"{url}: таблиц с th не найдено"
            bad = [t for t in ths if 'scope="col"' not in t]
            assert not bad, f"{url}: th без scope=\"col\": {bad[:3]}"
    print("1.3 tables scope col: OK")


def test_summary_line():
    """Единая сводка: только число оценённых моделей (даты AA — в шапке доски)."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def segment(html: str) -> str:
            marker = '<div class="stats stats-summary"'
            assert marker in html, "нет блока сводки"
            return html.split(marker, 1)[1].split(">", 1)[1].split("</div>")[0]

        html = client.get("/").get_data(as_text=True)
        seg = segment(html)
        assert 'Моделей: <span data-live-count-value>2</span>' in seg, seg
        assert "Обновлено:" not in seg, "дата сборки индекса не показывается в сводке"
        assert "Вердиктов" not in seg, seg
        assert "рематчей" not in seg, "рематчи в сводке не показываются"
        assert "Пары:" not in seg, seg
        assert "Таски:" not in seg, seg
        assert "Прогресс" not in seg, "слово «Прогресс» в сводке запрещено"
        assert "/settings" not in seg, "ссылок на настройки в сводке нет"
    print("3.2 summary line: OK")

def test_progress_card_states():
    """Плашки прогресса на главной больше нет (change v2-personal-main)."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html, "плашка прогресса удалена с главной"
        assert "Прогресс прогона" not in html

        html2 = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html2
        assert "progress-track" not in html2
    print("3.3 progress card states: OK")


def test_progress_card_counts_unanswered_models():
    """Плашка считает все активные пары, даже если у модели нет флага ответа."""
    with _temp_storage() as paths:
        # gamma активна, но флага ответа у неё нет: пара не должна исчезать
        # из знаменателя прогресса (в очереди рекомендаций она ещё BLOCKED).
        _write(
            paths["models"],
            MODELS_YAML.replace(
                "    status: archived", "    status: active", 1,
            ),
        )
        data_cache.clear()
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html, "плашки покрытия на главной нет"
        assert "Прогресс прогона" not in html
        assert "Пары:" not in html

        html2 = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html2
        assert "готовы к прогону" not in html2
    print("3.4 progress card counts unanswered models: OK")


def _history_rows(html: str) -> list[str]:
    """Строки ленты истории (контракт зеркального постпроцессора)."""
    return re.findall(
        r'<div class="history-item[^"]*"[^>]*>.*?</div>', html, re.S,
    )


def _all_rating_rows(html: str) -> list[str]:
    """Все строки таблицы рейтинга, включая скрытые live-поиском."""
    return re.findall(
        r'<tr\b[^>]*>\s*<td class="rank">.*?</tr>', html, re.S,
    )


def _rating_rows(html: str) -> list[str]:
    """Видимые строки таблицы рейтинга (без hidden-атрибута)."""
    rows = _all_rating_rows(html)
    return [
        row for row in rows
        if not re.search(r'\bhidden\b', row.split(">", 1)[0])
    ]


def _row_of(html: str, model_id: str) -> str:
    """Строка таблицы рейтинга конкретной модели (или пустая строка)."""
    for row in _all_rating_rows(html):
        if f'href="/model/{model_id}"' in row:
            return row
    return ""


def _trend_of(html: str, model_id: str) -> str:
    """Ячейка «Тренд» строки модели (или пустая строка)."""
    row = _row_of(html, model_id)
    if 'class="trend-cell">' not in row:
        return ""
    return row.split('class="trend-cell">', 1)[1].split("</td>", 1)[0]


def _h2h_visible(h2h_html: str) -> str:
    """Текст видимых строк «Личных встреч» (без скрытых live-поиском)."""
    rows = re.findall(r'<tr\b[^>]*>.*?</tr>', h2h_html, re.S)
    return "".join(
        row for row in rows
        if not re.search(r'\bhidden\b', row.split(">", 1)[0])
    )


def _chip_label(html: str, param: str, value: str) -> str:
    """Метка чипа с атрибутом hidden (если значение недоступно)."""
    match = re.search(
        r'<label class="chip"[^>]*>\s*<input[^>]*name="' + re.escape(param)
        + r'" value="' + re.escape(value) + r'"', html,
    )
    assert match, f"чип {param}={value} не выведен"
    return match.group(0)


def _segment_label(html: str, name: str, value: str) -> str:
    """Метка сегмента «Показывать» с признаками пустого состояния."""
    match = re.search(
        r'<label[^>]*>\s*<input[^>]*name="' + re.escape(name)
        + r'" value="' + re.escape(value) + r'"', html,
    )
    assert match, f"сегмент {name}={value} не выведен"
    return match.group(0)


def test_wave3_rating_search_sort():
    """Волна 3: поиск `q` и сортировка таблицы рейтинга (только оценённые)."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # Поиск: подстрока имени/id, значение остаётся в поле
        html = client.get("/?q=alph").get_data(as_text=True)
        rows = _rating_rows(html)
        assert len(rows) == 1 and "model/alpha" in rows[0]
        assert 'name="q" value="alph"' in html
        assert 'data-live-search="local"' in html
        assert 'data-live-param="q"' in html
        assert "data-live-input" in html
        assert 'data-live-count-value>1</span>' in html

        # Полный оценённый пул: несовпавшие строки остаются в DOM с hidden;
        # gamma не оценена и на доске отсутствует совсем.
        assert len(_all_rating_rows(html)) == 2
        assert "model/gamma" not in html.split("data-live-table")[1] if "data-live-table" in html else "model/gamma" not in html

        # Пустой результат: таблица скрыта, пустое состояние видно.
        html = client.get("/?q=zzz").get_data(as_text=True)
        assert _rating_rows(html) == []
        assert 'data-live-table hidden' in html
        assert 'data-live-empty="search"' in html
        assert 'data-live-empty="search" hidden' not in html

        # Невалидный sort игнорируется -> дефолт Personal desc (U9 ревью)
        html = client.get("/?sort=hack").get_data(as_text=True)
        assert html.count('aria-sort="descending"') == 1
        assert len(_rating_rows(html)) == 2

        # Сортировка по ELO больше не поддерживается: дефолт Personal
        html = client.get("/?sort=elo&dir=asc").get_data(as_text=True)
        rows = _rating_rows(html)
        assert "model/alpha" in rows[0], "sort=elo деградирует в порядок по умолчанию"
        assert 'href="/?sort=elo' not in html, "колонки ELO больше нет"
        assert 'href="/?sort=trend' not in html, "колонки «Тренд» больше нет"
        # Сортировка по «Итоговый балл»: aria-sort только у активной колонки
        html = client.get("/?sort=personal&dir=desc").get_data(as_text=True)
        assert html.count('aria-sort="descending"') == 1
        assert 'href="/?sort=personal&amp;dir=asc"' in html
        # Ссылки сортировки сохраняют поиск
        html = client.get("/?q=alpha&sort=name&dir=asc").get_data(as_text=True)
        assert 'href="/?q=alpha&amp;sort=name&amp;dir=desc"' in html
        assert 'href="/?q=alpha&amp;sort=personal&amp;dir=desc"' in html

        # По умолчанию — Personal по убыванию, помечен aria-sort (U9 ревью)
        html = client.get("/").get_data(as_text=True)
        assert html.count('aria-sort="descending"') == 1
        assert "sort-arrow" in html
        assert 'id="verdictForm"' not in html, "формы вердикта на главной нет"
        assert "Как считается итоговый балл" in html, "нет блока про итоговый балл"
        assert "AA Coding Index" in html, "нет имени AA Coding Index на доске"
        assert "AA Coding Index v" in html, "нет имени с версией AA в подписи снимка"
        assert "p2" not in html, "старый токен p2 остался на доске"
        # Краткие абзацы стека, исключений и цены без хвостовых ссылок:
        # переход в методику даёт финальная ссылка блока, бенчмарки ведут
        # на свои разделы /methodology по якорям.
        for frag in ("method-stack", "method-excluded", "method-price"):
            assert f'href="/methodology#{frag}"' not in html, (
                f"хвостовая ссылка на #{frag} осталась в блоке"
            )
        for key in server.BENCHMARK_META:
            assert f'href="/methodology#bench-{key}"' in html, (
                f"нет ссылки на раздел бенчмарка {key} в блоке"
            )
        about_html = html.split('<details class="about-block">', 1)[1].split(
            "</details>", 1
        )[0]
        assert about_html.count('href="https://artificialanalysis.ai') == 1, (
            "в блоке должна остаться одна внешняя ссылка — методология AA"
        )
        assert 'href="https://artificialanalysis.ai/methodology/' in about_html
        for phrase in (
            "профиль разработчика",
            "Science целиком",
            "HLE-Diamond внутри General",
            "условная list price",
            "не самая объективная оценка реальных трат",
            "не измеренная стоимость задачи",
        ):
            assert phrase in html, f"нет фразы «{phrase}» в блоке «Как считается»"
    print("wave3 rating search and sort: OK")


def test_rating_momentum_indicator():
    """Тренда на главной больше нет; sort=trend деградирует в порядок по умолчанию."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert "trend-arrow" not in html
        assert "trend-cell" not in html
        assert 'data-sort-col="trend"' not in html
        assert "тренд ↑/↓ за 10 игр" not in html

        def positions(page_html: str) -> dict[str, int]:
            rows = _rating_rows(page_html)
            return {
                mid: next(
                    (idx for idx, row in enumerate(rows) if f'/model/{mid}"' in row),
                    -1,
                )
                for mid in ("alpha", "beta", "gamma")
            }

        default_pos = positions(html)
        desc_pos = positions(client.get("/?sort=trend&dir=desc").get_data(as_text=True))
        asc_pos = positions(client.get("/?sort=trend&dir=asc").get_data(as_text=True))
        assert desc_pos == default_pos, "sort=trend деградирует в порядок по умолчанию"
        assert asc_pos == default_pos
    print("rating momentum indicator: OK")


def test_live_search_main_contract():
    """Живой поиск главной: контракт разметки, счётчики, ссылки, no-JS."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        # Контракт разметки live-поиска
        assert 'data-live-search="local"' in html
        assert 'data-live-param="q"' in html
        assert "data-live-input" in html
        assert "data-live-count" in html
        assert "data-live-empty" in html
        assert "data-live-link" in html
        assert 'data-live-status' in html and 'aria-live="polite"' in html
        # Ссылка сортировки и экспорта помечены для синхронизации
        assert 'class="sort-link" data-live-link' in html
        assert 'href="/export/rating.csv' in html
        assert 'name="q" value=""' in html
        # Фикстура — одна страница: виджет пагинации доски не рендерится
        assert "data-board-pagination" not in html

        # Пустой результат: пустое состояние без таблицы
        html = client.get("/?q=zzz").get_data(as_text=True)
        assert "data-live-empty" in html
        assert "Ничего не найдено по запросу «zzz»." in html

        # Ссылки сортировки сохраняют запрос
        html = client.get("/?q=alpha&sort=personal&dir=asc").get_data(as_text=True)
        assert 'href="/?q=alpha&amp;sort=personal&amp;dir=desc"' in html

        # Экспорт ссылки сохраняют запрос
        html = client.get("/?q=alpha").get_data(as_text=True)
        assert "/export/rating.csv?q=alpha" in html

        # Read-only: поиск — read-only фильтр, он остаётся; live-разметки нет
        saved = bool(server.app.config.get("READ_ONLY"))
        server.app.config["READ_ONLY"] = True
        try:
            html = client.get("/").get_data(as_text=True)
            assert 'name="q"' in html and "filter-search" in html
            assert "data-search=" in html
            assert "data-live-input" not in html
            assert "data-live-search" not in html
            assert "live-search.js" not in html
        finally:
            server.app.config["READ_ONLY"] = saved
    print("live-search main contract: OK")


def test_wave3_export_routes():
    """Волна 3: экспорт выборки рейтинга и истории (CSV/JSON)."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        client.get("/")  # индекс генерируется при первом запросе главной
        idx = json.loads(paths["index"].read_text(encoding="utf-8"))
        assert idx["models"], "фикстура без моделей"
        today = date.today().isoformat()

        # Ссылки экспорта на странице — с текущими параметрами
        html = client.get("/?q=alpha&sort=name&dir=asc").get_data(as_text=True)
        assert 'href="/export/rating.csv?q=alpha&amp;sort=name&amp;dir=asc"' in html
        assert 'href="/export/rating.json?q=alpha&amp;sort=name&amp;dir=asc"' in html

        resp = client.get("/export/rating.csv?sort=personal&dir=asc")
        assert resp.status_code == 200
        assert resp.headers["Content-Disposition"] == (
            f'attachment; filename="rating-{today}.csv"'
        )
        text = resp.get_data(as_text=True)
        assert text.startswith("\ufeff"), "CSV без BOM"
        lines = text.lstrip("\ufeff").rstrip("\r\n").split("\r\n")
        assert lines[0].startswith(
            "Место;id;Имя;Итоговый балл;"
            "Программирование;Деловые задачи;Знания и точность;Заморожена;Briefcase вне шкалы"
        )
        assert "ELO" not in lines[0] and "Винрейт" not in lines[0]
        for line in lines[1:]:
            assert line.count(";") == 8, line
        assert any(";beta;Beta;" in line for line in lines[1:])

        resp = client.get("/export/rating.json?sort=personal&dir=asc&q=beta")
        payload = resp.get_json()
        assert payload["count"] == 1 and payload["rows"][0]["id"] == "beta"
        assert payload["sort"] == "personal" and payload["dir"] == "asc"
        assert payload["filters"]["q"] == "beta"
        assert payload["generated_at"]
        assert payload["external"]["aa_index_version"]
        assert "personal_index_version" not in payload["external"]
        assert "weights_fingerprint" not in payload["external"]
        assert set(payload["rows"][0]) == {
            "place", "id", "name",
            "personal", "coding", "knowledge", "general", "frozen",
            "briefcase_out_of_range",
        }

        # Экспорт истории удалён (V2 фаза 2, шаг 4)
        assert client.get("/export/history.csv").status_code == 404
        assert client.get("/export/history.json").status_code == 404

        # Экспорт — только чтение: реестр не меняется
        models_before = paths["models"].read_bytes()
        client.get("/export/rating.csv")
        assert paths["models"].read_bytes() == models_before
    print("wave3 export routes: OK")


def test_wave3_read_only_degrade():
    """Волна 3: в слепке нет комбобокса; фильтры, сортировка, экспорт и поиск остаются."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        saved = bool(server.app.config.get("READ_ONLY"))
        server.app.config["READ_ONLY"] = True
        try:
            html = client.get("/").get_data(as_text=True)
            assert 'name="q"' in html and "data-search=" in html
            assert "data-live-input" not in html
            assert "export-links" in html and 'data-export="rating"' in html
            assert "/export/rating" not in html
            assert "sort-link" in html
            assert "data-combobox" not in html
            assert "combobox.js" not in html
            # portal-logo-back-nav: портал только в зеркале, пилюля — как в живой консоли
            assert "brand-portal" in html, "нет мини-бренда портала в слепке"
            assert "__catalog__static/img/logo.png" in html, "логотип портала не по маркеру каталога"
            assert "data-brand-back" not in html, "пилюля «назад» на главной слепка лишняя"
            ro_model = client.get("/model/alpha").get_data(as_text=True)
            assert "brand-portal" in ro_model, "нет мини-бренда портала на странице модели слепка"
            assert "data-brand-back" in ro_model, "нет пилюли «назад» на странице модели слепка"

        finally:
            server.app.config["READ_ONLY"] = saved
    print("wave3 read-only degrade: OK")


def test_wave4_profile():
    """Профиль V2: только внешний рейтинг и метаданные; ELO-разделов нет."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/model/alpha").get_data(as_text=True)
        assert "detail-elo" not in html
        assert "Динамика ELO" not in html
        assert "Личные встречи" not in html
        assert "Последний матч" not in html
        assert "Покрытие задач" not in html
        assert "trend-arrow" not in html
        assert "prev-tick" not in html and "prev-legend" not in html
        assert "Без изменений с" not in html, "текстовых дельт в профиле нет"

        # Подоценки ведут на разделы методики по якорям, прямые ссылки
        # на страницы бенчмарков AA со страницы модели убраны; внешняя
        # ссылка в блоке внешнего рейтинга одна — методология AA.
        for key in server.BENCHMARK_META:
            assert f'href="/methodology#bench-{key}"' in html, (
                f"нет ссылки на раздел бенчмарка {key} на странице модели"
            )
        for _label, _desc, url, _cat in server.BENCHMARK_META.values():
            assert f'href="{url}"' not in html, (
                f"прямая ссылка на бенчмарк AA осталась на странице модели: {url}"
            )
        assert html.count(
            'href="https://artificialanalysis.ai/methodology/intelligence-benchmarking"'
        ) == 1, "на странице модели должна быть одна ссылка на методологию AA"
        assert html.count(">методология AA<") == 1, (
            "текст ссылки на методологию AA на странице модели — «методология AA»"
        )

        # Метаданные профиля — только дата добавления
        assert 'id="model-meta"' in html
        assert "<dt>Добавлена</dt><dd>2026-01-01</dd>" in html
        assert "<dt>Статус</dt>" not in html
        assert "<dt>Версия</dt>" not in html and "<dt>Релиз</dt>" not in html
        assert 'href="/edit/' not in html, "кнопки «Изменить» в профиле нет"

        # Модель без external-записи рендерится без ELO-места
        gamma = client.get("/model/gamma").get_data(as_text=True)
        assert "detail-elo" not in gamma

        # Лишние поля записи (version/released/notes/status) в профиле не показываются
        _write(paths["models"], (
            "models:\n"
            "  - id: alpha\n"
            "    name: Alpha\n"
            "    version: \"1.2\"\n"
            "    released: 2025-12-01\n"
            "    added: 2026-01-01\n"
            "    status: active\n"
            "    notes: \"Тестовая заметка\"\n"
        ))
        data_cache.clear()
        full = client.get("/model/alpha").get_data(as_text=True)
        assert "<dt>Добавлена</dt><dd>2026-01-01</dd>" in full
        assert "<dt>Версия</dt>" not in full
        assert "<dt>Релиз</dt>" not in full
        assert "<dt>Статус</dt>" not in full
        assert "<dt>Заметки</dt>" not in full

        # 5.2: пустые метаданные — блока нет, страница рендерится
        _write(paths["models"], (
            "models:\n"
            "  - id: alpha\n"
            "    name: Alpha\n"
            "    version: \n"
            "    released: \n"
            "    added: \n"
            "    status: \n"
            "    notes: \n"
        ))
        data_cache.clear()
        bare = client.get("/model/alpha").get_data(as_text=True)
        assert 'id="model-meta"' not in bare
        assert "Alpha" in bare, "страница рендерится"
    print("wave4 profile: OK")


def test_wave5_chart_links():
    """Волна 5: графики кликабельны — «Рейтинг»/A2 и точки профиля."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        model = client.get("/model/alpha").get_data(as_text=True)
        assert 'class="chart-dot-link"' not in model, "графика ELO на профиле больше нет"

        saved = bool(server.app.config.get("READ_ONLY"))
        server.app.config["READ_ONLY"] = True
        try:
            ro_model = client.get("/model/alpha").get_data(as_text=True)
            assert 'class="chart-dot-link"' not in ro_model, "точек графика на профиле нет"
        finally:
            server.app.config["READ_ONLY"] = saved
    print("wave5 chart links: OK")


def test_compare_icon_button():
    """Контрол эталона — призрачная иконка весов в колонке действий после
    «Цены» (change quiet-row-actions): без текста «Сравнить» на десктопе,
    без `title`, подсказка — `data-tip`; перед названием кнопок нет,
    подписи «Эталон» под именем нет."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        html = client.get("/").get_data(as_text=True)

        buttons = re.findall(
            r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*>', html
        )
        assert buttons, "кнопок сравнения в строках рейтинга нет"

        assert re.search(r'class="model-head">\s*<button', html) is None, (
            "кнопка осталась внутри model-head перед названием"
        )
        for m_btn in re.finditer(
            r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*data-compare=',
            html,
        ):
            window = html[max(0, m_btn.start() - 900):m_btn.start()]
            actions_pos = window.rfind('class="row-actions"')
            assert actions_pos != -1, "кнопка сравнения не в ячейке действий"
            assert "</td>" not in window[actions_pos:], (
                "кнопка сравнения не внутри ячейки действий"
            )
            price_pos = window.rfind(">$" + "/task</span>")
            assert price_pos != -1 and price_pos < actions_pos, (
                "ячейка действий не идёт после ячейки цены"
            )

        for btn in buttons:
            m_label = re.search(r'aria-label="([^"]*)"', btn)
            m_tip = re.search(r'data-tip="([^"]*)"', btn)
            assert m_label and m_tip, f"нет aria-label/data-tip: {btn[:200]}"
            assert "title=" not in btn, "на кнопке остался нативный title"
            assert m_tip.group(1) == m_label.group(1), "data-tip не равен aria-label"
            assert m_label.group(1).startswith("Сравнивать остальные модели с "), m_label.group(1)

        icons = re.findall(
            r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*>\s*<svg[^>]*aria-hidden="true"',
            html,
        )
        assert len(icons) == len(buttons), "в каждой кнопке сравнения нет svg-иконки"

        assert ">Сравнить</button>" not in html, "текст «Сравнить» на кнопке остался"
        assert "compare-hint" not in html, "подсказка над таблицей осталась"
        assert "compare-ref-label" not in html, "подпись «Эталон» под именем осталась"
        assert "compare-check" not in html, "галочка compare-check осталась"
    print("compare icon button: OK")


def test_compare_page_and_island():
    """Страница сравнения (change add-model-compare-page): маршрут отдаёт
    оболочку с JSON-островом всех оценённых моделей (8 подоценок,
    AA-Briefcase — нормировка 0–100, не сырой Elo), без активной навигации
    и с noscript-подсказкой; вход со страницы модели — GET-форма на
    /compare без самой модели в соперниках; мобильная подпись кнопки
    эталона — «Эталон», в плашке есть выбор второй модели."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        resp = client.get("/compare")
        assert resp.status_code == 200
        html = resp.get_data(as_text=True)
        assert "data-compare-page" in html, "нет маркера страницы сравнения"
        assert 'aria-current="page"' not in html, "навигация активна на /compare"
        assert "<noscript>" in html, "нет noscript-подсказки"

        m_island = re.search(
            r'id="compare-models">(.*?)</script>', html, re.S
        )
        assert m_island, "нет JSON-острова страницы сравнения"
        island = json.loads(m_island.group(1))
        assert len(island["bench"]) == 8, "остров: не 8 бенчмарков"
        assert sum(b["w"] for b in island["bench"]) == 100
        assert [c["w"] for c in island["cats"]] == [65, 25, 10]
        assert island["models"], "остров пуст на фикстурах"
        assert island["order"] == list(island["models"].keys()), (
            "порядок острова не совпадает с местами"
        )
        for mid, model in island["models"].items():
            assert model["p"] is not None, f"{mid}: модель без балла в острове"
            assert len(model["e"]) == 8, f"{mid}: не 8 подоценок"
            assert len(model["cats"]) == 3, f"{mid}: не 3 категории"
            for value in model["e"]:
                assert value is None or value <= 100, (
                    f"{mid}: подоценка вне шкалы 0–100 (сырой Elo?): {value}"
                )
        compare_js = client.get("/static/js/compare.js").get_data(as_text=True)
        assert "colspan" not in compare_js, (
            "colspan в compare.js сдвигает категории и итог на столбец вправо"
        )
        first_id = island["order"][0]

        model_html = client.get(f"/model/{first_id}").get_data(as_text=True)
        assert 'action="/compare"' in model_html, "нет входа со страницы модели"
        assert 'name="b"' in model_html, "нет выбора соперника на странице модели"
        sel = re.search(r'id="compare-with".*?</select>', model_html, re.S)
        assert sel, "нет списка соперников"
        assert f'value="{first_id}"' not in sel.group(0), (
            "текущая модель предлагается соперником самой себе"
        )

        board_html = client.get("/").get_data(as_text=True)
        assert "data-compare-second" in board_html, "нет выбора второй модели"
        assert "data-compare-open" in board_html, "нет ссылки подробного сравнения"
        assert 'row-action-label">Эталон</span>' in board_html, (
            "мобильная подпись кнопки эталона не переименована"
        )
    print("compare page and island: OK")


def test_rating_price_column_and_sort():
    """Blended-цена: колонка «Цена», дефолт asc, null последней, места целы."""
    assert render_helpers.format_price(0.1842) == "$0.18", "цена < $1 — два знака"
    assert render_helpers.format_price(0.004) == "$0.004", "субцентовую цену не округляем вверх до цента"
    assert render_helpers.format_price(0) == "$0.00", "бесплатная модель — честный ноль"
    assert render_helpers.format_price(0.01) == "$0.01"
    assert render_helpers.format_price(None) == "N/A"
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def set_pricing(alpha_pricing, beta_pricing):
            snap = json.loads(_snapshot_fixture())
            if alpha_pricing is not None:
                snap["models"]["alpha"]["pricing"] = alpha_pricing
            if beta_pricing is not None:
                snap["models"]["beta"]["pricing"] = beta_pricing
            _write(paths["snapshot"], json.dumps(snap, ensure_ascii=False))
            data_cache.clear()

        # Alpha с ценой $1.47, beta без цены: формат, легенда, null в конце
        set_pricing({"input": 2.0, "output": 10.0, "cache_discount": 95}, None)
        html = client.get("/").get_data(as_text=True)
        assert 'data-sort-col="price"' in html
        assert 'value="price:asc"' in html, "compact select без опции цены"
        assert "$1.47" in html
        assert "blended-цена за 1M токенов" in html
        assert "не измеренная стоимость задачи" in html
        rows = _rating_rows(html)
        assert "model/alpha" in rows[0] and "$1.47" in rows[0]
        assert ">N/A<" in rows[1] or "N/A" in rows[1], "beta без цены — «N/A»"

        for direction, aria in (("asc", "ascending"), ("desc", "descending")):
            html = client.get(f"/?sort=price&dir={direction}").get_data(as_text=True)
            rows = _rating_rows(html)
            assert "model/alpha" in rows[0], f"sort=price&dir={direction}: alpha первой"
            assert "model/beta" in rows[-1], f"sort=price&dir={direction}: null-цена последней"
            assert f'data-sort-col="price" aria-sort="{aria}"' in html

        # Первый клик по «Цена» (без dir) — по возрастанию, ссылка ведёт в desc
        html = client.get("/?sort=price").get_data(as_text=True)
        assert 'data-sort-col="price" aria-sort="ascending"' in html
        assert 'href="/?sort=price&amp;dir=desc"' in html

        # Дешёвый beta обгоняет дорогого alpha по цене, но места (#) — личные
        set_pricing({"input": 10.0, "output": 50.0, "cache_discount": 90},
                    {"input": 0.3, "output": 1.2, "cache_discount": 98})
        html = client.get("/?sort=price").get_data(as_text=True)
        rows = _rating_rows(html)
        assert "model/beta" in rows[0] and "$0.18" in rows[0] and "$0.184" not in rows[0]
        assert 'data-rank="2"' in rows[0], "место beta не пересчитывается от цены"
        assert "model/alpha" in rows[1] and 'data-rank="1"' in rows[1]
        assert "$7.70" in rows[1]
        # Дефолт доски без параметров — по-прежнему итоговый балл: alpha первой
        html = client.get("/").get_data(as_text=True)
        assert "model/alpha" in _rating_rows(html)[0]

        # Цена за задачу AA: колонка, дефолт asc, null последней в desc тоже
        set_pricing(
            {"input": 2.0, "output": 10.0, "cache_discount": 95,
             "cost_per_task": 12.25, "input_tokens_per_task": 60900000,
             "output_tokens_per_task": 347000, "task_cost_effort": "max"},
            {"input": 0.3, "output": 1.2, "cache_discount": 98,
             "cost_per_task": 0.41},
        )
        html = client.get("/?sort=taskprice").get_data(as_text=True)
        assert 'data-sort-col="taskprice" aria-sort="ascending"' in html
        assert 'value="taskprice:asc"' in html, "compact select без опции цены за задачу"
        rows = _rating_rows(html)
        assert "model/beta" in rows[0] and "$0.41" in rows[0], "taskprice без dir — возрастание"
        assert "model/alpha" in rows[1] and "$12.25" in rows[1]
        assert 'href="/?sort=taskprice&amp;dir=desc"' in html

        set_pricing(
            {"input": 2.0, "output": 10.0, "cache_discount": 95,
             "cost_per_task": 12.25},
            {"input": 0.3, "output": 1.2, "cache_discount": 98},
        )
        html = client.get("/?sort=taskprice&dir=desc").get_data(as_text=True)
        rows = _rating_rows(html)
        assert "model/alpha" in rows[0], "desc по цене за задачу: alpha первой"
        assert "model/beta" in rows[-1], "desc: null цены за задачу последней"

        # Короткие подписи цены за задачу — без «AA» (заголовок колонки,
        # мобильная метка, compact-опция, тултип графика, строка сравнения);
        # полная атрибуция источнику остаётся в методике. Заголовки числовых
        # колонок выровнены по правому краю — под значения и правый край шкал.
        html = client.get("/").get_data(as_text=True)
        assert ("$/task" + " AA") not in html, "на доске остался «$/task AA»"
        assert ("Цена за задачу" + " AA") not in html, "на доске осталась подпись AA"
        assert html.count("num-col") == 6, "num-col должен быть у шести заголовков"
        css = client.get("/static/css/console.css").get_data(as_text=True)
        assert ".num-cell, .personal-cell, .num-col { text-align: right; }" in css, (
            "заголовки числовых колонок не выровнены вправо под значения"
        )
        assert ("Цена за задачу" + " AA") not in client.get(
            "/static/js/finish.js"
        ).get_data(as_text=True), "в тултипе графика осталась подпись AA"
        assert ("Цена задачи" + " AA") not in client.get(
            "/static/js/compare.js"
        ).get_data(as_text=True), "на странице сравнения осталась подпись AA"
    print("rating price column and sort: OK")



def test_rating_arena_component_visibility():
    """Arena без отдельной колонки доски: видна в профиле/сравнении/методике."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        arena_snap = {
            "fetched_at": "2026-12-21T12:00:00+00:00",
            "leaderboard_date": "2026-12-21",
            "models": {
                "alpha": {
                    "arena_model": "Alpha Model (Max)", "effort": "max",
                    "rank": 1, "score": 1900.0, "ci_95": 10.0, "votes": 3000,
                    "frozen": False,
                }
            },
        }
        _write(paths["arena_snapshot"], json.dumps(arena_snap, ensure_ascii=False))
        data_cache.clear()

        html = client.get("/").get_data(as_text=True)
        assert 'data-sort-col="arena"' not in html, "отдельной колонки Arena на доске быть не должно"
        assert 'value="arena:desc"' not in html, "опции сортировки Arena быть не должно"
        assert 'data-col="arena"' not in html, "ячейки Arena на доске быть не должно"

        # Прежний ключ сортировки деградирует в порядок по умолчанию.
        html = client.get("/?sort=arena").get_data(as_text=True)
        assert "model/alpha" in _rating_rows(html)[0], "sort=arena должен деградировать в дефолт"

        # Страница модели: строка Arena с Elo и effort; без Arena — N/A и пометка.
        model_html = client.get("/model/alpha").get_data(as_text=True)
        assert "Arena WebDev" in model_html and "Elo Arena 1900" in model_html, "разбивка без Arena"
        # Вклады в пунктах: 3 категории + 3 группы + 8 бенчмарков у alpha (Arena есть).
        assert model_html.count("к итогу") == 14, "вклады категорий/групп/бенчмарков не показаны"
        assert model_html.count('class="bench-contrib"') == 8, "столбец вклада бенчмарков не показан"
        assert model_html.count("bench-group-contrib") == 3, "суммы вкладов групп не показаны"
        assert '<li class="cat-coding" data-bench-key="frontier_code"' in model_html
        # Подпись над списком не двигает вёрстку при hover: высота зафиксирована.
        css = client.get("/static/css/console.css").get_data(as_text=True)
        assert ".weights-active { height: 1.6em;" in css, "подпись шкалы весов должна резервировать высоту"
        beta_html = client.get("/model/beta").get_data(as_text=True)
        assert 'data-bench-key="arena_webdev"' in beta_html
        assert "нет записи Arena" in beta_html
        # У beta Arena нет: вклады 7 AA-бенчмарков, категории — с нормой на 95.
        assert beta_html.count('class="bench-contrib"') == 7, "вклад Arena при её отсутствии показан"
        assert beta_html.count("к итогу") == 13

        # Методика: раздел Arena со ссылкой на Arena и направление фронтента в стеке.
        meth = client.get("/methodology").get_data(as_text=True)
        assert "Оригинал на Arena" in meth and "bench-arena_webdev" in meth
        assert "Фронтенд и UI-дизайн" in meth

        # Сравнение: остров несёт бенчмарк Arena.
        comp = client.get("/compare").get_data(as_text=True)
        assert "arena_webdev" in comp, "остров сравнения без Arena"
    print("rating arena component visibility: OK")


def test_aa_style_charts_context():
    """AA-диаграммы: лаборатория по префиксу, top-12 с ничьей, Pareto/None."""
    assert server.lab_key_for_name("Claude Fable 5.2") == "anthropic"
    assert server.lab_key_for_name("GPT-6.3 Astra") == "openai"
    assert server.lab_key_for_name("gemini 4 neon") == "google"
    assert server.lab_key_for_name("Kimi K3.1 Pro") == "kimi"
    assert server.lab_key_for_name("Muse Wonder Full") == "meta"
    assert server.lab_key_for_name("Qwen4 Max") == "alibaba"
    assert server.lab_key_for_name("Grok 4.7") == "spacexai"
    assert server.lab_key_for_name("DeepSeek V4.1 Flash") == "deepseek"
    assert server.lab_key_for_name("MiniMax-M4") == "minimax"
    assert server.lab_key_for_name("Mistral Small 4") == "mistral"
    assert server.lab_key_for_name("GLM-5.3-Flash") == "zai"
    assert server.lab_key_for_name("Solar Pro 4") == "upstage"
    assert server.lab_key_for_name("Apodex 1.1") == "other"
    assert server.lab_key_for_name(None) == "other"

    def row(mid, name, rank, personal, coding=None, price=None, frozen=False):
        return {
            "id": mid,
            "name": name,
            "rank": rank,
            "ext_personal": personal,
            "ext_coding": personal if coding is None else coding,
            "ext_knowledge": personal,
            "ext_general": personal,
            "ext_price": price,
            "ext_frozen": frozen,
        }

    # 14 моделей: 12-е и 13-е по personal равны — решает место (rank)
    pool = [
        row(f"m{i:02d}", f"Model {i:02d}", i + 1, 100.0 - i)
        for i in range(14)
    ]
    pool[11]["ext_personal"] = 50.0  # rank 12
    pool[12]["ext_personal"] = 50.0  # rank 13, та же personal
    pool[13]["ext_personal"] = 49.0
    pool[0]["ext_coding"] = 1.0  # coding-топ не совпадает с personal-топом
    pool[5]["ext_frozen"] = True
    pool[13]["ext_coding"] = 100.0
    charts = server.charts_context(pool)
    assert charts is not None
    assert [m["key"] for m in charts["metrics"]] == [
        "personal", "coding", "knowledge", "general",
    ]
    personal_bars = charts["metrics"][0]["bars"]
    assert len(personal_bars) == 12
    assert personal_bars[11]["id"] == "m11", "ничья на границе: меньшее место"
    assert all(b["id"] != "m12" for b in personal_bars)
    assert personal_bars[0]["value_int"] == 100
    assert personal_bars[0]["height"] == 85.71, "динамическая шкала: 40–110"
    assert personal_bars[11]["height"] == 14.29, "динамическая шкала: низ набора"
    assert personal_bars[5]["frozen"] is True, "замороженная модель в барах"
    coding_bars = charts["metrics"][1]["bars"]
    assert coding_bars[0]["id"] == "m13", "coding-топ пересчитан по категории"
    assert charts["scatter"] is None, "без цен scatter отсутствует"

    # Динамическая шкала: набор 49.7–58.8 -> границы 45/65 (спека)
    span_values = [58.8, 58.0, 57.0, 56.0, 55.0, 54.0, 53.0, 52.0, 51.5, 51.0, 50.5, 49.7]
    span_pool = [
        row(f"s{i:02d}", f"Span {i:02d}", i + 1, v) for i, v in enumerate(span_values)
    ]
    span_charts = server.charts_context(span_pool)
    assert span_charts is not None
    span_bars = span_charts["metrics"][0]["bars"]
    assert span_bars[0]["height"] == 69.0, "верх набора 58.8 на шкале 45–65"
    assert span_bars[-1]["height"] == 23.5, "низ набора 49.7 на шкале 45–65"

    # Все значения равны и кратны 5: шкала не вырождена, высоты равны
    equal_pool = [row(f"e{i:02d}", f"Equal {i:02d}", i + 1, 60.0) for i in range(12)]
    equal_charts = server.charts_context(equal_pool)
    assert equal_charts is not None
    equal_bars = equal_charts["metrics"][0]["bars"]
    assert {b["height"] for b in equal_bars} == {50.0}, "равные значения — равные высоты"

    # Scatter: A дешёвая слабая, B средняя сильная, C дорогая сильнейшая,
    # D дорогая но слабее B — фронт A, B, C; D не подписана
    priced = [
        row("a", "Alpha Cheap", 3, 30.0, price=0.1),
        row("b", "Beta Mid", 2, 50.0, price=1.0, frozen=True),
        row("c", "Gamma Top", 1, 60.0, price=10.0),
        row("d", "Delta Dom", 4, 40.0, price=20.0),
        row("e", "Epsilon NoPrice", 5, 55.0),
    ]
    priced[0].update(
        ext_task_price=0.41, ext_task_input_tokens=3400000,
        ext_task_output_tokens=44000, ext_task_cost_effort="max")
    priced[1].update(
        ext_task_price=12.25, ext_task_cost_effort="max",
        ext_effort_used="headline")
    # F: цены $/1M нет (0), цена задачи есть — только task-ось, не blended.
    # G: обе цены нулевые — ни на одну ось (лог-шкала).
    priced.append(row("f", "Foxtrot TaskOnly", 6, 45.0, price=0.0))
    priced[5].update(ext_task_price=3.3)
    priced.append(row("g", "Golf Free", 7, 10.0, price=0.0))
    priced[6].update(ext_task_price=0.0)
    scatter = server.scatter_context(priced)
    assert scatter is not None
    assert scatter["count"] == 4, "модель без цены не попадает в blended-выборку scatter"
    assert 'data-finish-id="f"' in scatter["svg"], "task-only точка эмиттится в объединение"
    assert scatter["svg"].count('style="display:none"') == 1, "task-only точка скрыта в серверной blended-картинке"
    assert 'data-finish-id="g"' not in scatter["svg"], "нулевые обе цены — модель вне обеих осей"
    assert 'data-price="$0.00"' in scatter["svg"], "нулевая blended-цена форматируется честно"
    assert scatter["frontier_count"] == 3
    assert 'class="scatter-label"' not in scatter["svg"], "постоянных подписей точек нет"
    assert 'data-name="Beta Mid"' in scatter["svg"]
    assert 'data-score="50.0"' in scatter["svg"]
    assert 'data-price="$1.00"' in scatter["svg"]
    assert 'data-lab-label="' in scatter["svg"]
    assert 'class="scatter-quadrant"' in scatter["svg"]
    assert 'class="scatter-pareto"' in scatter["svg"]
    assert 'data-finish-id="b"' in scatter["svg"]
    assert 'data-frozen="1"' in scatter["svg"], "замороженная точка помечена"
    assert "больше не оценивается" in scatter["svg"]
    assert 'data-price-value="1.0"' in scatter["svg"], "сырая цена точки для JS-проекции"
    assert 'data-score-value="50.0"' in scatter["svg"], "сырой балл точки для JS-проекции"
    assert scatter["svg"].count('data-frontier="1"') == scatter["frontier_count"] == 3
    assert 'data-x-lo="-1"' in scatter["svg"] and 'data-x-hi="2"' in scatter["svg"]
    assert 'data-y-max="60"' in scatter["svg"]
    assert 'data-lim-x-lo="-2"' in scatter["svg"] and 'data-lim-x-hi="1.301' in scatter["svg"]
    assert 'data-lim-y-max="100"' in scatter["svg"]
    assert 'data-med-price="5.5"' in scatter["svg"] and 'data-med-score="45.0"' in scatter["svg"]
    assert scatter["task_count"] == 3, "task-выборка независима: task_price > 0 без требования blended"
    assert 'data-task-count="3"' in scatter["svg"] and 'data-pool-count="4"' in scatter["svg"]
    assert 'data-task-x-lo="-1"' in scatter["svg"] and 'data-task-x-hi="2"' in scatter["svg"]
    assert 'data-task-lim-x-lo="-2"' in scatter["svg"] and 'data-task-lim-x-hi="2.0"' in scatter["svg"]
    assert 'data-task-med-price="3.3"' in scatter["svg"] and 'data-task-med-score="45.0"' in scatter["svg"], "медианы task-выборки по её полному составу (0.41/3.3/12.25)"
    assert 'data-task-cost-value="0.41"' in scatter["svg"] and 'data-task-cost="$0.41"' in scatter["svg"]
    assert 'data-task-tokens="вход 3.4M · выход 44k"' in scatter["svg"]
    assert 'data-task-effort-mismatch="1"' in scatter["svg"]
    assert 'data-task-effort-used="headline"' in scatter["svg"]
    assert 'data-axis-title-task="Стоимость задачи AA' in scatter["svg"]
    assert 'class="scatter-bg"' in scatter["svg"] and 'class="scatter-grid-layer"' in scatter["svg"]
    assert 'id="scatter-clip"' in scatter["svg"] and 'clip-path="url(#scatter-clip)"' in scatter["svg"]
    assert 'class="scatter-ticks-layer"' in scatter["svg"], "подписи тиков вне клипа плато"
    assert 'data-w="1000"' in scatter["svg"] and 'data-h="600"' in scatter["svg"]
    assert 'data-left="64"' in scatter["svg"] and 'data-right="20"' in scatter["svg"]
    assert 'data-top="18"' in scatter["svg"] and 'data-bottom="52"' in scatter["svg"]
    assert "$10.00" in scatter["svg"], "декады форматируются как format_price"
    assert scatter["svg"].count('class="scatter-median scatter-median-v"') == 1
    assert scatter["svg"].count('class="scatter-median scatter-median-h"') == 1
    assert 'class="scatter-median scatter-median-v" x1="595.4"' in scatter["svg"], "вертикальная медиана цены"
    assert 'class="scatter-median scatter-median-h" x1="64.0" y1="150.5"' in scatter["svg"], "горизонтальная медиана балла"
    assert server.scatter_context([row("x", "No Price", 1, 10.0)]) is None
    print("aa-style charts context: OK")


def test_aa_style_home_page():
    """Главная: столбцы AA-стиля без ленты; scatter только при ценах."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        html = client.get("/").get_data(as_text=True)
        assert "data-strip-figure" not in html, "ленты фотофиниша нет"
        assert "finish-strip" not in html
        assert "prev-tick" not in html, "черты прошлого снимка на доске нет"
        assert "prev-legend" not in html and "prev-caption" not in html
        assert 'data-chart-set="personal"' in html
        assert 'data-chart-metric="coding"' in html
        assert 'data-chart-metric="general"' in html
        assert 'class="aa-bar' in html, "столбцы рендерятся"
        assert 'href="/model/alpha"' in html
        assert "data-scatter-figure" not in html, "без цен scatter нет"
        assert "Итоговый балл vs цена" not in html

        snap = json.loads(_snapshot_fixture())
        snap["models"]["alpha"]["pricing"] = {
            "input": 2.0, "output": 10.0, "cache_discount": 95,
        }
        snap["models"]["beta"]["pricing"] = {
            "input": 0.3, "output": 1.2, "cache_discount": 98,
        }
        _write(paths["snapshot"], json.dumps(snap, ensure_ascii=False))
        data_cache.clear()
        html = client.get("/").get_data(as_text=True)
        assert "data-scatter-figure" in html, "с ценами scatter появляется"
        assert 'class="scatter-quadrant"' in html
        assert 'data-scatter-tip' in html, "контейнер тултипа scatter есть"
        assert 'class="scatter-label"' not in html, "постоянных подписей точек нет"
        assert 'data-finish-id="alpha"' in html
        assert "Итоговый балл vs цена · 2 моделей с ценой" in html
        assert "data-scatter-controls hidden" in html, "кнопки вида скрыты до JS"
        assert "data-scatter-reset" in html and "Весь график" in html
        assert "data-scatter-hint hidden" in html, "подсказка жестов скрыта до JS"
        assert "Ctrl/Cmd + колесо или щипок — масштаб" in html, "подсказка называет модификатор зума колесом"
        assert "Точка — модель с известной blended-ценой" not in html, "старый caption убран"
    print("aa-style home page: OK")


def test_board_pagination():
    """Пагинация главной доски: 50/страница после выборки, сквозные места,
    зажим вне диапазона, сброс сортировкой, экспорт полон от страницы."""
    with _temp_storage() as paths:
        models_yaml, snapshot_text = _many_models_fixture(120)
        _write(paths["models"], models_yaml)
        _write(paths["snapshot"], snapshot_text)
        data_cache.clear()
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def visible_ids(html: str) -> list[str]:
            return [
                re.search(r'data-model-id="([^"]+)"', row).group(1)
                for row in _rating_rows(html)
            ]

        html1 = client.get("/").get_data(as_text=True)
        all_ids = [
            re.search(r'data-model-id="([^"]+)"', row).group(1)
            for row in _all_rating_rows(html1)
        ]
        assert len(all_ids) == 120, len(all_ids)
        assert visible_ids(html1) == all_ids[:50]
        assert "data-board-pagination" in html1
        assert 'aria-current="page">1<' in html1
        assert 'href="/?page=2"' in html1
        assert 'data-board-page="3"' in html1
        # Счётчик — по полной выборке, места сквозные
        assert "Моделей: 120" in html1 or "120" in html1

        html2 = client.get("/?page=2").get_data(as_text=True)
        assert visible_ids(html2) == all_ids[50:100]
        assert 'aria-current="page">2<' in html2
        assert 'data-rank="51"' in _rating_rows(html2)[0]

        html9 = client.get("/?page=9").get_data(as_text=True)
        assert visible_ids(html9) == all_ids[100:]
        assert 'aria-current="page">3<' in html9

        html_bad = client.get("/?page=abc").get_data(as_text=True)
        assert visible_ids(html_bad) == all_ids[:50]

        # Поиск сужает выборку до 100 (m-000..m-099): страницы и ссылки
        html_q = client.get("/?page=2&q=m-0").get_data(as_text=True)
        assert 'href="/?q=m-0&amp;page=2"' in html_q or "page=2" in html_q
        # Ссылки сортировки страницу не несут (сброс на первую при клике)
        assert 'href="/?q=m-0&amp;sort=personal&amp;dir=asc"' in html_q

        # Экспорт при открытой странице отдаёт всю выборку
        resp = client.get("/export/rating.csv?page=2")
        assert resp.status_code == 200
        text = resp.get_data(as_text=True)
        lines = text.lstrip("\ufeff").rstrip("\r\n").split("\r\n")
        assert len(lines) == 121, len(lines)
        resp = client.get("/export/rating.json?page=99")
        payload = resp.get_json()
        assert payload["count"] == 120, payload.get("count")
    print("board pagination: OK")


def test_mobile_rating_card_grid():
    """Мобильная карточка строки (change fix-mobile-leaderboard-grid):
    четыре равные колонки, цена явно в строке 2 / колонке 4, балл в
    колонке 4 строки 1, текст названия не выходит за блок."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        css = client.get("/static/css/console.css").get_data(as_text=True)
        assert "grid-template-columns: repeat(4, minmax(0, 1fr))" in css, (
            "мобильная сетка строки — не четыре равные колонки")
        assert "grid-template-columns: repeat(3, minmax(0, 1fr))" not in css, (
            "старая трёхколоночная сетка снова появилась")
        assert ".rating-card td.personal-cell { grid-column: 4;" in css, (
            "итоговый балл не в колонке 4 мобильной карточки")
        assert ".rating-card td.num-cell:nth-child(7) { grid-column: 4; grid-row: 2; white-space: normal; overflow-wrap: anywhere; }" in css, (
            "цена не размещена явно в мобильной сетке")
        assert ".rating-card td.num-cell:nth-child(8) { grid-column: 4; grid-row: 3; white-space: normal; overflow-wrap: anywhere; }" in css, (
            "цена за задачу не размещена явно в мобильной сетке")
        assert ".rating-card td.model-cell .edit-link { overflow-wrap: anywhere; }" in css, (
            "название модели может выйти за блок на мобильной ширине")
    print("mobile rating card grid: OK")


def test_progress_board_and_profile():
    """Progress Index: на доске колонки и сортировки нет (старый ключ
    деградирует в порядок по умолчанию), медали только текущей эры,
    Progress остался в профиле модели; скрытие headline."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        saved_section = server._external_section

        def _progress_section(index_data, ids, snapshot=None):
            section = dict(saved_section(index_data, ids, snapshot=snapshot))
            models = dict(section["models"])
            alpha = dict(models["alpha"])
            alpha.update({
                "frozen": True,
                "aa_index_version": "4.0.0",
                "personal_fixed": False,
                "display_fixed": True,
                "progress_index": 320.4,
                "progress_index_version": "1",
                "effort_used": "headline",
            })
            models["alpha"] = alpha
            models["gamma"] = {
                "personal": None,
                "categories": {"coding": None, "knowledge": None, "general": None},
                "aa_index": None, "effort_used": None, "briefcase_norm": None,
                "briefcase_out_of_range": False, "price": None,
                "task_price": None, "task_input_tokens": None,
                "task_output_tokens": None, "task_cost_effort": None,
                "pricing": None, "frozen": False, "personal_fixed": False,
                "display_fixed": False, "progress_index": 286.5,
                "progress_index_version": "1", "last_seen_at": None,
                "aa_index_version": "5.0.2",
            }
            section["models"] = models
            section["aa_index_version"] = "5.0.2"
            return section

        try:
            server._external_section = _progress_section
            selection = server.rating_selection(server.ensure_index(), "")
            pool_ids = [m["id"] for m in selection["models_pool"]]
            assert pool_ids == ["alpha", "beta", "gamma"], pool_ids
            gamma = selection["models_pool"][-1]
            assert gamma["rank"] is None and gamma["ext_personal"] is None
            assert "ext_progress" not in gamma
            # Alpha — замороженная чужая эра с высшим баллом: без медали.
            assert selection["medals"] == {"beta": 1}, selection["medals"]

            home = client.get("/").get_data(as_text=True)
            assert 'data-sort-col="progress"' not in home, "колонка Progress осталась на доске"
            assert 'data-progress=' not in home, "значение Progress осталось на доске"
            assert 'value="progress:desc"' not in home, "опция сортировки Progress осталась"
            assert "Больше не оценивается · версия 4.0.0" in home, "нет подписи чужой эры"
            assert home.index('data-model-id="alpha"') < home.index('data-model-id="gamma"')

            sorted_home = client.get("/?sort=progress&dir=desc").get_data(as_text=True)
            assert "sort=progress" not in sorted_home, "старый ключ сортировки не деградировал"
            assert (
                sorted_home.index('data-model-id="alpha"')
                < sorted_home.index('data-model-id="beta"')
                < sorted_home.index('data-model-id="gamma"')
            ), "sort=progress должен показать порядок по умолчанию (Personal desc)"

            methodology = client.get("/methodology").get_data(as_text=True)
            assert "Progress Index: сравнение через годы" not in methodology, \
                "раздел Progress остался в методике"

            profile = client.get("/model/gamma").get_data(as_text=True)
            assert "Progress Index" in profile, "нет Progress в профиле Progress-only"
            assert "Итогового балла по текущей корзине у этой модели нет" in profile
            assert "headline" not in profile, "headline не должен показываться пользователю"

            alpha_profile = client.get("/model/alpha").get_data(as_text=True)
            assert "headline" not in alpha_profile, "headline утёк в профиль alpha"
            assert "Progress Index" in alpha_profile
        finally:
            server._external_section = saved_section
    print("progress board/profile: OK")


def _offer_keys(html: str, include_hidden: bool = False):
    """Ключи строк таблицы /offers; по умолчанию только видимые (без hidden)."""
    keys = []
    for match in re.finditer(r'<tr class="offer-row"([^>]*)>', html):
        attrs = match.group(1)
        if not include_hidden and re.search(r'\bhidden\b', attrs):
            continue
        key = re.search(r'data-group-key="([^"]+)"', attrs)
        if key:
            keys.append(key.group(1))
    return keys


def test_offers_modes():
    """Режимы /offers (change offers-board-modes-gateways): дефолт «Мои
    модели» по Personal, «Все каталоги» по цене, «Бесплатные» и легаси
    free=1, цена с комиссией меняет лучшего шлюза."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        my_html = client.get("/offers").get_data(as_text=True)
        assert _offer_keys(my_html) == ["alpha", "beta"], _offer_keys(my_html)
        assert "Показано 2 из 2" in my_html
        assert "Моделей доски без доступного маршрута: 0 из 2" in my_html
        assert "№1" in my_html and "№2" in my_html, "место в доске рядом с баллом"
        assert "offer-score" in my_html and "offer-rank" in my_html, \
            "балл и место раздельными элементами (ревью)"
        assert ">Итоговый балл" in my_html, "колонка названа «Итоговый балл», не Personal"
        assert ">Personal<" not in my_html
        assert 'value="my" checked' in my_html, "сегмент режима: выбраны «Мои модели»"
        assert 'data-sort-col="personal" class="num-col" aria-sort="descending"' in my_html, \
            "дефолт сортировки my — итоговый балл по убыванию, стрелка в заголовке"
        assert 'name="sort" value="personal"' in my_html, "скрытое поле sort в форме"
        assert "sort-link" in my_html and "sort-arrow" in my_html, \
            "сортировка по клику на заголовке колонки, как на доске"
        assert "<select name=\"sort\"" not in my_html, "отдельного select сортировки нет"

        all_html = client.get("/offers?mode=all&sort=price").get_data(as_text=True)
        assert _offer_keys(all_html) == ["freebie", "cheap", "alpha", "beta"], \
            _offer_keys(all_html)
        assert 'data-group-key="free"' not in all_html, "псевдо-роутер не порождает группу"

        free_html = client.get("/offers?mode=free").get_data(as_text=True)
        assert _offer_keys(free_html) == ["freebie"], _offer_keys(free_html)
        legacy_html = client.get("/offers?free=1").get_data(as_text=True)
        assert _offer_keys(legacy_html) == ["freebie"], "легаси free=1 ведёт в режим free"

        bogus_html = client.get("/offers?mode=bogus").get_data(as_text=True)
        assert _offer_keys(bogus_html) == ["alpha", "beta"], "неизвестный mode деградирует в my"

        # Сортировки по цене по убыванию и по имени (ревью): новые параметры
        # ?sort=price&dir=desc и совместимость со старыми значениями.
        desc_html = client.get("/offers?mode=all&sort=price&dir=desc").get_data(as_text=True)
        assert _offer_keys(desc_html) == ["beta", "alpha", "cheap", "freebie"], \
            _offer_keys(desc_html)
        legacy_desc = client.get("/offers?mode=all&sort=price-desc").get_data(as_text=True)
        assert _offer_keys(legacy_desc) == ["beta", "alpha", "cheap", "freebie"], \
            _offer_keys(legacy_desc)
        name_html = client.get("/offers?mode=all&sort=name").get_data(as_text=True)
        assert _offer_keys(name_html) == ["alpha", "beta", "cheap", "freebie"], \
            _offer_keys(name_html)
        name_desc = client.get("/offers?mode=all&sort=name&dir=desc").get_data(as_text=True)
        assert _offer_keys(name_desc) == ["freebie", "cheap", "beta", "alpha"], \
            _offer_keys(name_desc)
        # Ссылка смены колонки сохраняет фильтры и переворачивает активную.
        link_html = client.get("/offers?mode=all&sort=price&dir=asc&q=lab").get_data(as_text=True)
        assert "sort=price&amp;dir=desc" in link_html, "клик по активной колонке переворачивает"
        assert "mode=all" in link_html and "q=lab" in link_html, \
            "ссылка сортировки сохраняет фильтры"

        # Комиссия 5.5% у OpenRouter переворачивает лучшего для alpha:
        # каталог — OpenRouter $1.00, с комиссией — Vercel $1.04 < $1.055.
        fee_html = client.get("/offers?mode=my&fee=1").get_data(as_text=True)
        alpha_row = re.search(
            r'data-group-key="alpha".*?</tr>', fee_html, re.S).group(0)
        assert "Vercel AI Gateway" in alpha_row, "с комиссией лучший — Vercel"
        assert "OpenRouter" in my_html.split('data-group-key="alpha"')[1].split("</tr>")[0]
        assert "ещё 1 провайдер" in all_html, "склонение в свёрнутом списке провайдеров"
        print("offers modes: OK")


def test_offers_model_links():
    """Имена моделей на /offers одного шрифта; ↗ отличает кликабельные,
    ссылки в выпадайке сохраняют приглушённый стиль строки."""
    assert server._plural_providers(1) == "ещё 1 провайдер"
    assert server._plural_providers(2) == "ещё 2 провайдера"
    assert server._plural_providers(7) == "ещё 7 провайдеров"
    assert server._plural_providers(11) == "ещё 11 провайдеров"
    assert server._plural_providers(21) == "ещё 21 провайдер"
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        snap = json.loads(paths["offers_snapshot"].read_text(encoding="utf-8"))
        for pkey, host in (("openrouter", "https://openrouter.ai"),
                           ("vercel", "https://vercel.com/ai-gateway/models")):
            for rec in snap["providers"][pkey]["models"]:
                if rec["id"] == "lab/alpha":
                    rec["url"] = f"{host}/{rec['id']}"
        saved = provider_offers.load_snapshot
        try:
            provider_offers.load_snapshot = lambda path=None: snap
            html = client.get("/offers?mode=all").get_data(as_text=True)
            alpha_row = re.search(
                r'data-group-key="alpha".*?</tr>', html, re.S).group(0)
            beta_row = re.search(
                r'data-group-key="beta".*?</tr>', html, re.S).group(0)
            assert 'class="offer-model-link" href="https://openrouter.ai/lab/alpha"' in alpha_row
            assert '<span class="offer-ext" aria-hidden="true">↗</span>' in alpha_row
            assert 'class="offer-model-name">Beta</span>' in beta_row, beta_row
            assert "offer-model-link" not in beta_row
            css = (Path(server.__file__).parent / "static/css/console.css").read_text(encoding="utf-8")
            assert ".offer-model-link, .offer-model-name { color: var(--accent); text-decoration: none; }" in css, \
                "жёлтый акцент должен быть у имён и со ссылкой, и без неё"
            assert ".offer-model-name { color: var(--text)" not in css, \
                "некликабельные имена не должны выпадать из жёлтого формата"
            assert 'class="offer-more-link" href="https://vercel.com/ai-gateway/models/lab/alpha"' in alpha_row
            assert 'offer-ext-legend' in html, "легенда ↗ в шапке колонки"
            assert "шлюз." not in html, "старый счётчик «ещё N шлюз.» убран"
        finally:
            provider_offers.load_snapshot = saved
    print("offers model links: OK")


def test_offers_filter_dock():
    """Док фильтров `/offers` (change offers-filter-redesign): сегменты со
    счётчиками пулов, режимные счётчики шлюзов, мультивыбор provider
    (объединение), активные чипы, сброс с сохранением сортировки."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        root = client.get("/offers").get_data(as_text=True)
        assert "<select name=\"provider\"" not in root, "селект шлюза заменён чипами"
        for mode, total in (("my", 2), ("free", 1), ("all", 4)):
            assert f'data-mode-count="{mode}">{total}<' in root, mode
        assert 'data-provider-count="openrouter">2<' in root
        assert 'data-provider-count="vercel">1<' in root
        assert 'data-offers-full="0"' in root
        assert 'data-offers-mode="my"' in root
        facets = json.loads(re.search(
            r'data-offers-facets="([^"]+)"', root).group(1).replace("&#34;", '"'))
        assert facets["all"]["total"] == 4 and facets["all"]["providers"]["openrouter"] == 4, facets
        assert facets["all"]["providers"]["vercel"] == 1, facets
        assert 'name="sort" value="personal"' in root

        free_html = client.get("/offers?mode=free").get_data(as_text=True)
        assert 'data-provider-count="openrouter">1<' in free_html
        assert 'data-provider-count="vercel">0<' in free_html

        # Легаси одной ссылкиprovider и новый повторяющийся параметр.
        single = client.get("/offers?mode=all&provider=vercel").get_data(as_text=True)
        assert _offer_keys(single) == ["alpha"], _offer_keys(single)
        assert _offer_keys(single, include_hidden=True) == [
            "freebie", "cheap", "alpha", "beta"
        ], "весь пул режима в DOM — фильтр шлюза снимается без перезагрузки"
        assert 'value="vercel" checked' in single

        multi = client.get(
            "/offers?mode=all&provider=openrouter&provider=vercel").get_data(as_text=True)
        assert _offer_keys(multi) == ["freebie", "cheap", "alpha", "beta"], _offer_keys(multi)
        assert 'value="openrouter" checked' in multi and 'value="vercel" checked' in multi
        # Ссылка сортировки сохраняет оба выбранных шлюза.
        assert "provider=openrouter&amp;provider=vercel" in multi
        # Активный чип снимает только один шлюз, сброс держит режим и сортировку.
        assert 'data-offers-remove="provider" data-offers-value="vercel"' in multi
        assert 'data-offers-remove="provider" data-offers-value="openrouter"' in multi
        reset = re.search(r'href="([^"]+)" data-offers-reset', multi).group(1)
        assert "mode=all" in reset and "sort=price" in reset, reset
        assert "provider=" not in reset and "q=" not in reset, reset

        q_multi = client.get(
            "/offers?mode=my&q=alpha&offers=1&fee=1").get_data(as_text=True)
        assert 'data-offers-remove="q"' in q_multi
        assert 'data-offers-remove="offers"' in q_multi
        assert 'data-offers-remove="fee"' in q_multi
        assert "Поиск: «alpha»" in q_multi
        assert 'hidden' not in re.search(
            r'<div class="offers-active"[^>]*>', q_multi).group(0)

        bogus_provider = client.get(
            "/offers?mode=all&provider=unknown").get_data(as_text=True)
        assert _offer_keys(bogus_provider) == ["freebie", "cheap", "alpha", "beta"]
        print("offers filter dock: OK")


def test_offers_search_clear_keeps_pool():
    """Очистка поиска на /offers без перезагрузки: в DOM весь пул текущего
    режима, несовпавшие строки скрыты hidden (серверная GET-фильтрация без JS
    работает), поэтому клиент возвращает все строки после очистки поля."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        filtered = client.get("/offers?mode=all&q=alpha").get_data(as_text=True)
        assert _offer_keys(filtered) == ["alpha"], _offer_keys(filtered)
        assert _offer_keys(filtered, include_hidden=True) == [
            "freebie", "cheap", "alpha", "beta"
        ], "в DOM должен остаться весь пул режима для снятия фильтра"
        assert 'id="offers-table-wrap"' in filtered
        assert re.search(r'data-offers-empty[^>]*\bhidden\b', filtered), \
            "пустое состояние скрыто, когда есть совпадения"

        empty = client.get("/offers?mode=my&q=no-such-model").get_data(as_text=True)
        assert _offer_keys(empty) == [], _offer_keys(empty)
        assert _offer_keys(empty, include_hidden=True) == ["alpha", "beta"]
        empty_tag = re.search(
            r'<p class="empty-state" data-offers-empty[^>]*>', empty).group(0)
        assert "hidden" not in empty_tag, "пустое состояние видно без JS"
        wrap_tag = re.search(
            r'<div class="table-wrap" id="offers-table-wrap"[^>]*>', empty).group(0)
        assert "hidden" in wrap_tag, "таблица скрыта при нулевом результате"

        plain = client.get("/offers?mode=all").get_data(as_text=True)
        assert _offer_keys(plain) == ["freebie", "cheap", "alpha", "beta"]
        assert 'class="offer-row" hidden' not in plain
        assert re.search(r'data-offers-empty[^>]*\bhidden\b', plain)
        print("offers search clear keeps pool: OK")


def test_offers_hide_controls_live():
    """Скрытие моделей на /offers доступно и в живой консоли, не только в
    слепке: кнопка в строке, строка счётчика скрытых и показ скрытых."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        html = client.get("/offers?mode=all").get_data(as_text=True)
        assert 'id="offers-hidden-line"' in html
        assert 'id="offers-hidden-count"' in html
        assert 'id="offers-show-hidden"' in html
        alpha_row = re.search(
            r'data-group-key="alpha".*?</tr>', html, re.S).group(0)
        assert 'data-hide-offer="alpha"' in alpha_row
        assert 'class="row-action-btn hide-model-btn offer-hide-btn"' in alpha_row
        assert 'aria-label="Скрыть модель Alpha"' in alpha_row
        css = (Path(server.__file__).parent / "static/css/console.css").read_text(
            encoding="utf-8")
        assert "body[data-mirror-root] .offer-hide-btn" not in css, \
            "кнопка скрытия не должна быть mirror-only"
        assert ".offer-hide-btn { display: inline-flex;" in css
        print("offers hide controls live: OK")


def test_routers_page():
    """Страница «Шлюзы» (change offers-board-modes-gateways): секции по
    классам биллинга, метрики подключённых из снапшота, комиссия,
    подсветка навигации."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        resp = client.get("/routers")
        assert resp.status_code == 200, resp.status_code
        html = resp.get_data(as_text=True)
        assert "Подключённые к ежедневному синку цен" in html
        assert "Self-hosted: свои ключи провайдеров" in html
        assert 'href="/providers" class="is-active"' in html, \
            "подсветка раздела «Провайдеры» на странице списка"

        def card(key):
            return re.search(
                rf'data-gateway-key="{key}"[^>]*>(.*?)</section>', html, re.S).group(1)

        openrouter = card("openrouter")
        assert "Моделей доски с маршрутом: 2 из 2" in openrouter, openrouter
        assert "бесплатных маршрутов: 1" in openrouter, openrouter
        assert "лучшая цена на доске: 2" in openrouter, openrouter
        assert "Комиссия пополнения: 5.5%" in openrouter, openrouter

        vercel = card("vercel")
        assert "Моделей доски с маршрутом: 1 из 2" in vercel, vercel
        assert "Комиссия пополнения: 0%" in vercel, vercel

        # Self-hosted карточка — в своей секции, без метрик синка.
        assert html.index("Self-hosted") < html.index('data-gateway-key="litellm"')
        assert "Моделей доски" not in card("litellm")

        offers_html = client.get("/offers").get_data(as_text=True)
        assert 'href="/providers" class="is-active"' in offers_html, \
            "подстраница цен подсвечивает раздел «Провайдеры»"
        assert 'href="/routers">Список провайдеров</a>' in offers_html, \
            "вкладка списка провайдеров на странице цен"
        print("routers page: OK")


def test_providers_hub():
    """Хаб раздела «Провайдеры» (ревью-навигация): карточки подстраниц,
    статистика из снапшота, один пункт меню подсвечен на всех трёх."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        resp = client.get("/providers")
        assert resp.status_code == 200, resp.status_code
        html = resp.get_data(as_text=True)
        assert 'href="/providers" class="is-active"' in html
        assert 'href="/offers">Цены и предложения</a>' in html
        assert 'href="/routers">Список провайдеров</a>' in html
        assert "Моделей доски с маршрутом: 2 из 2" in html, html[:2000]
        assert "Подключено к синку цен: 2" in html, html[:2000]
        home_html = client.get("/").get_data(as_text=True)
        assert ">Предложения</a>" not in home_html
        assert ">Шлюзы</a>" not in home_html
        assert ">Провайдеры</a>" in home_html
        assert "data-settings-toggle" not in html, \
            "в живой консоли кнопки настроек на хабе нет"
        print("providers hub: OK")


if __name__ == "__main__":
    test_key_changes_per_file()
    test_data_key_external_digest()
    test_builder_runs_once()
    test_clear_resets()
    test_parallel_cached_single_build()
    test_requests_do_not_reread_journal()
    test_routes_smoke()
    test_snapshot_staleness()
    test_progress_board_and_profile()
    test_version_badge()
    test_changelog_page()
    test_pair_hints_island()
    test_tables_scope_col()
    test_summary_line()
    test_progress_card_states()
    test_progress_card_counts_unanswered_models()
    test_wave3_rating_search_sort()
    test_rating_momentum_indicator()
    test_live_search_main_contract()
    test_wave3_export_routes()
    test_wave3_read_only_degrade()
    test_wave4_profile()
    test_wave5_chart_links()
    test_compare_icon_button()
    test_compare_page_and_island()
    test_rating_price_column_and_sort()
    test_rating_arena_component_visibility()
    test_aa_style_charts_context()
    test_aa_style_home_page()
    test_board_pagination()
    test_mobile_rating_card_grid()
    test_offers_modes()
    test_offers_model_links()
    test_offers_filter_dock()
    test_offers_search_clear_keeps_pool()
    test_offers_hide_controls_live()
    test_routers_page()
    test_providers_hub()
    print("\nALL DATA CACHE TESTS PASSED")
