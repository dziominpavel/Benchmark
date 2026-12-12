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
import lookups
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


SETTINGS_YAML = """\
current_task: T-001
tasks:
  T-001: active
"""

FLAGS_YAML = """\
answer_flags:
  T-001:
    alpha: true
    beta: true
"""

LOOKUPS_YAML = """\
harnesses:
  - Harness
developers:
  - Dev
providers:
  - Prov
"""

JOURNAL_LINE = (
    '{"version": 1, "seq": 1, "task": "T-001", "matchup": "T-001/001", '
    '"model_a": "alpha", "model_b": "beta", "model_a_id": "alpha", '
    '"model_b_id": "beta", "winner": "a", "date": "2026-01-02", '
    '"recorded_at": "2026-01-02T10:00:00+03:00", '
    '"elo": {"alpha": {"before": 1200, "after": 1220, "delta": 20}, '
    '"beta": {"before": 1200, "after": 1180, "delta": -20}}}\n'
)

TASK_MD = """\
---
id: T-001
title: "Smoke"
project: "Benchmark"
baseline_commit: ""
---

Тело smoke-задачи.
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    """Команда git в тестовом репозитории (тихий вывод, ошибка — исключение)."""
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True,
    )


@contextmanager
def _temp_storage():
    """tmp-хранилище с подменой путей elo/server/lookups на время теста."""
    with tempfile.TemporaryDirectory(prefix="bench_cache_") as tmp_str:
        tmp = Path(tmp_str)
        paths = {
            "tmp": tmp,
            "journal": tmp / "matchups" / "journal.jsonl",
            "models": tmp / "models.yaml",
            "flags": tmp / "answer_flags.yaml",
            "settings": tmp / "settings.yaml",
            "lookups": tmp / "lookups.yaml",
            "index": tmp / "index.json",
            "tasks": tmp / "tasks",
        }
        _write(paths["models"], MODELS_YAML)
        _write(paths["settings"], SETTINGS_YAML)
        _write(paths["flags"], FLAGS_YAML)
        _write(paths["lookups"], LOOKUPS_YAML)
        _write(paths["journal"], JOURNAL_LINE)
        _write(paths["tasks"] / "T-001-smoke" / "task.md", TASK_MD)

        saved = {
            "elo.JOURNAL_PATH": elo.JOURNAL_PATH,
            "elo.MODELS_PATH": elo.MODELS_PATH,
            "elo.ANSWER_FLAGS_PATH": elo.ANSWER_FLAGS_PATH,
            "elo.SETTINGS_PATH": elo.SETTINGS_PATH,
            "elo.TASKS_DIR": elo.TASKS_DIR,
            "elo.INDEX_PATH": elo.INDEX_PATH,
            "lookups.LOOKUPS_PATH": lookups.LOOKUPS_PATH,
            "server.INDEX_PATH": server.INDEX_PATH,
            "server.MODELS_PATH": server.MODELS_PATH,
            "server.TASKS_DIR": server.TASKS_DIR,
        }
        elo.JOURNAL_PATH = paths["journal"]
        elo.MODELS_PATH = paths["models"]
        elo.ANSWER_FLAGS_PATH = paths["flags"]
        elo.SETTINGS_PATH = paths["settings"]
        elo.TASKS_DIR = paths["tasks"]
        elo.INDEX_PATH = paths["index"]
        lookups.LOOKUPS_PATH = paths["lookups"]
        server.INDEX_PATH = paths["index"]
        server.MODELS_PATH = paths["models"]
        server.TASKS_DIR = paths["tasks"]
        data_cache.clear()
        try:
            yield paths
        finally:
            data_cache.clear()
            elo.JOURNAL_PATH = saved["elo.JOURNAL_PATH"]
            elo.MODELS_PATH = saved["elo.MODELS_PATH"]
            elo.ANSWER_FLAGS_PATH = saved["elo.ANSWER_FLAGS_PATH"]
            elo.SETTINGS_PATH = saved["elo.SETTINGS_PATH"]
            elo.TASKS_DIR = saved["elo.TASKS_DIR"]
            elo.INDEX_PATH = saved["elo.INDEX_PATH"]
            lookups.LOOKUPS_PATH = saved["lookups.LOOKUPS_PATH"]
            server.INDEX_PATH = saved["server.INDEX_PATH"]
            server.MODELS_PATH = saved["server.MODELS_PATH"]
            server.TASKS_DIR = saved["server.TASKS_DIR"]


def test_key_changes_per_file():
    with _temp_storage() as paths:
        key = data_cache.data_key()
        assert data_cache.data_key() == key, "ключ должен быть стабилен без правок"

        # Любой управляющий файл меняет ключ (дописывание меняет размер)
        for name in ("models", "flags", "settings", "lookups"):
            path = paths[name]
            path.write_text(
                path.read_text(encoding="utf-8") + "\n", encoding="utf-8",
            )
            new_key = data_cache.data_key()
            assert new_key != key, f"правка {name} не изменила ключ"
            key = new_key

        # Журнал: дозапись строки
        with paths["journal"].open("a", encoding="utf-8") as f:
            f.write(JOURNAL_LINE)
        new_key = data_cache.data_key()
        assert new_key != key, "дозапись журнала не изменила ключ"
        key = new_key

        # Журнал: перезапись того же размера — ловится по mtime
        text = paths["journal"].read_text(encoding="utf-8")
        paths["journal"].write_text(
            text.replace('"winner": "a"', '"winner": "b"', 1),
            encoding="utf-8",
        )
        st = paths["journal"].stat()
        os.utime(paths["journal"], ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        new_key = data_cache.data_key()
        assert new_key != key, "перезапись журнала не изменила ключ"
        key = new_key

        # Возврат к прежнему содержимому — снова другой ключ (дайджест вернулся)
        paths["journal"].write_text(text, encoding="utf-8")
        st = paths["journal"].stat()
        os.utime(paths["journal"], ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000))
        assert data_cache.data_key() != key
    print("2.1 key changes per file: OK")


def test_data_key_external_digest():
    """Внешний дайджест — последний элемент ключа; [0] остаётся журнальным."""
    import external_rating

    with _temp_storage():
        with tempfile.TemporaryDirectory() as tmp:
            snap = Path(tmp) / "aa_snapshot.json"
            amap = Path(tmp) / "aa_map.yaml"
            snap.write_text('{"models": {}}', encoding="utf-8")
            amap.write_text("models: {}\n", encoding="utf-8")
            old_snap, old_map = external_rating.SNAPSHOT_PATH, external_rating.AA_MAP_PATH
            try:
                external_rating.SNAPSHOT_PATH = snap
                external_rating.AA_MAP_PATH = amap
                data_cache.clear()
                key1 = data_cache.data_key()
                assert key1[0] == elo.matchups_digest(), "первый элемент — дайджест журнала"
                assert key1[-1] == external_rating.external_digest()
                snap.write_text('{"models": {"x": {}}}', encoding="utf-8")
                key2 = data_cache.data_key()
                assert key2 != key1, "правка снапшота не изменила ключ"
                assert key2[0] == key1[0], "журнальный элемент не должен прыгать"
                assert key2[-1] != key1[-1]
            finally:
                external_rating.SNAPSHOT_PATH = old_snap
                external_rating.AA_MAP_PATH = old_map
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
    with _temp_storage() as paths:
        reads = {"parse": 0, "digest": 0}
        real_load = elo.load_matchups
        real_digest = elo.matchups_digest

        def counting_load():
            reads["parse"] += 1
            return real_load()

        def counting_digest():
            reads["digest"] += 1
            return real_digest()

        saved_server_load = server.load_matchups
        server.load_matchups = counting_load
        elo.matchups_digest = counting_digest
        try:
            server.get_pair_stats()
            server.get_pair_stats()
            assert reads == {"parse": 1, "digest": 1}, (
                f"повторный запрос перечитал журнал: {reads}"
            )

            # Правка models.yaml: memo пересобирается, журнал парсится
            # заново, но дайджест не перехэшируется (stat не менялся)
            paths["models"].write_text(MODELS_YAML + "\n", encoding="utf-8")
            server.get_pair_stats()
            assert reads == {"parse": 2, "digest": 1}, (
                f"журнал/хэш пересобраны некорректно: {reads}"
            )

            # Дозапись журнала: stat изменился, дайджест пересчитан
            with paths["journal"].open("a", encoding="utf-8") as f:
                f.write(JOURNAL_LINE)
            server.get_pair_stats()
            assert reads == {"parse": 3, "digest": 2}, (
                f"правка журнала не инвалидировала memo: {reads}"
            )

            # ensure_index без перечитывания index.json
            idx1 = server.ensure_index()
            idx2 = server.ensure_index()
            assert idx1 is idx2, "ensure_index перечитал/пересобрал index"
            assert paths["index"].exists(), "index.json не сохранён"
        finally:
            server.load_matchups = saved_server_load
            elo.matchups_digest = real_digest
    print("2.2 requests do not reread journal: OK")


def test_routes_smoke():
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        get_routes = [
            "/",
            "/settings",
            "/add",
            "/model/alpha",
            "/model/gamma",
            "/edit/alpha",
            "/add_task",
            "/edit_task/T-001",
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
        assert "Записать результат" not in home_html, "форма вердикта убрана с главной"
        assert "Рекомендуемые модели к прогону" not in home_html, "sidebar рекомендаций убран"
        assert "Итоговый балл" in home_html, "нет колонки «Итоговый балл»"
        assert client.get("/stats").status_code == 404, "страница аналитики удалена"
        assert client.get("/history").status_code == 404, "страница истории удалена"
        assert client.get("/history/results").status_code == 404
        assert client.get("/task/T-001").status_code == 404
        assert client.get("/stats/models/resolve").status_code == 404
        assert 'href="/stats"' not in home_html, "ссылки на аналитику в шапке нет"

        # Очередь рекомендаций удалена (V2 фаза 2, шаг 4)
        settings_html = client.get("/settings").get_data(as_text=True)
        assert "Очередь рекомендаций" not in settings_html
        assert "Наличие ответов" not in settings_html

        # Подтверждение удаления значения справочника — на форме
        assert 'onsubmit="return confirmDelete(this)"' in settings_html
        assert 'data-value="Dev"' in settings_html
        assert "function confirmDelete" in settings_html

        # Подтверждение архивации модели — на форме редактирования
        edit_html = client.get("/edit/alpha").get_data(as_text=True)
        assert 'onsubmit="return confirmModelStatus(this)"' in edit_html
        assert 'data-status="active"' in edit_html
        assert 'data-name="Alpha"' in edit_html
        assert "function confirmModelStatus" in edit_html

        # Запись вердиктов удалена (V2 фаза 2, шаг 4): роутов нет
        assert client.post("/verdict", data={}).status_code == 404
        assert client.post("/verdict/void", data={}).status_code == 404

    print("2.4 routes smoke: OK")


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
    version_mark = f'<span class="footer-version" title="Версия консоли">{version}</span>'
    build_mark = f'<span class="footer-build" title="Дата и время сборки">сборка {build}</span>'
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        for url in ("/", "/settings", "/model/alpha", "/add"):
            html = client.get(url).get_data(as_text=True)
            assert version_mark in html, f"{url}: в подвале нет версии {version}"
            assert build_mark in html, f"{url}: в подвале нет сборки {build}"
            assert 'class="brand-version"' not in html, (
                f"{url}: бейдж версии остался в шапке"
            )
        settings = client.get("/settings").get_data(as_text=True)
        assert 'id="about"' not in settings, (
            "/settings: секция «О консоли» вернулась в шаблон"
        )
        assert 'href="#about"' not in settings, (
            "/settings: пункт «О консоли» вернулся в локальную навигацию"
        )
        assert "<dt>Версия</dt>" not in settings, (
            "/settings: пары «Версия»/«Сборка» вернулись в страницу"
        )
        assert "последний выпущенный релиз" not in settings, (
            "/settings: пояснение происхождения значений вернулось в страницу"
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


def test_merge_history_feed_unit():
    """merge_history_feed: порядок по seq, пометки voided, пустая секция."""
    applied = [
        {"matchup": "T-001/001", "seq": 1, "model_a_id": "alpha", "model_b_id": "beta"},
        {"matchup": "T-001/003", "seq": 3, "model_a_id": "alpha", "model_b_id": "beta"},
    ]
    voided = [{
        "matchup": "T-001/002", "seq": 2, "model_a_id": "alpha", "model_b_id": "gamma",
        "void": {"reason": "ошибка", "date": "2026-01-03",
                 "recorded_at": "2026-01-03T10:00:00+03:00", "matchup": "T-001/004"},
    }]
    feed = render_helpers.merge_history_feed(applied, voided)
    assert [h["matchup"] for h in feed] == ["T-001/003", "T-001/002", "T-001/001"]
    assert not feed[0].get("voided") and not feed[2].get("voided")
    assert feed[1]["voided"] is True
    # исходные словари не мутируются
    assert "voided" not in applied[0] and "voided" not in voided[0]

    # Пустая секция аннулированных: только применённые в обратном порядке
    feed2 = render_helpers.merge_history_feed(applied)
    assert [h["matchup"] for h in feed2] == ["T-001/003", "T-001/001"]

    # format_elo_history: passthrough matchup/voided/void_str с причиной и датой
    items = render_helpers.format_elo_history(
        feed, {"alpha": "Alpha", "beta": "Beta", "gamma": "Gamma"}
    )
    assert items[1]["voided"] is True and items[1]["matchup"] == "T-001/002"
    assert "аннулировано" in items[1]["void_str"]
    assert "ошибка" in items[1]["void_str"]
    assert items[0]["voided"] is False and items[0]["void_str"] == ""
    print("wave2 merge history feed: OK")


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


def test_pagination_items_window():
    """Окно виджета: первая/последняя/текущая ±2, троеточия, склейка разрыва."""
    items = render_helpers.pagination_items
    assert items(1, 1) == [1]
    assert items(1, 2) == [1, 2]
    assert items(2, 2) == [1, 2]
    assert items(5, 8) == [1, 2, 3, 4, 5, 6, 7, 8]
    assert items(10, 10) == list(range(1, 11))
    # pages = 11: окно уже действует, троеточия с обеих сторон
    assert items(6, 11) == [1, None, 4, 5, 6, 7, 8, None, 11]
    # Длинная история: начало, середина, конец
    assert items(1, 27) == [1, 2, 3, None, 27]
    assert items(14, 27) == [1, None, 12, 13, 14, 15, 16, None, 27]
    assert items(27, 27) == [1, None, 25, 26, 27]
    # Разрыв ровно в одну страницу печатается номером, больший — троеточием
    assert items(5, 12) == [1, 2, 3, 4, 5, 6, 7, None, 12]
    print("2.7 pagination items window: OK")


def _history_journal(
    events: int, winners: str | None = None, day: str = "2026-01-02",
) -> str:
    """Журнал alpha vs beta с ELO-снэпшотами, посчитанными тем же реплеем.

    winners — строка исходов 'a'/'b' по событию (по умолчанию чередование).
    day — дата всех событий (YYYY-MM-DD).
    """
    elo_a = elo_b = elo.DEFAULT_ELO
    games_a = games_b = 0
    lines: list[str] = []
    for seq in range(1, events + 1):
        winner = winners[seq - 1] if winners else ("a" if seq % 2 else "b")
        s_a, s_b = (1.0, 0.0) if winner == "a" else (0.0, 1.0)
        before_a, before_b = elo_a, elo_b
        e_a = elo.expected_score(before_a, before_b)
        new_a, new_b = elo.update_elo(
            before_a, elo.k_factor(games_a), s_a, e_a,
            before_b, elo.k_factor(games_b), s_b, 1.0 - e_a,
        )
        elo_a, elo_b = new_a, new_b
        games_a += 1
        games_b += 1
        lines.append(json.dumps({
            "version": elo.VERDICT_VERSION,
            "seq": seq,
            "task": "T-001",
            "matchup": f"T-001/{seq:03d}",
            "model_a": "alpha",
            "model_b": "beta",
            "model_a_id": "alpha",
            "model_b_id": "beta",
            "winner": winner,
            "date": day,
            "recorded_at": f"{day}T10:{seq % 60:02d}:00+03:00",
            "elo": {
                "alpha": {"before": before_a, "after": new_a, "delta": new_a - before_a},
                "beta": {"before": before_b, "after": new_b, "delta": new_b - before_b},
            },
        }, ensure_ascii=False))
    return "\n".join(lines) + "\n"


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


def test_caption_contrast_tokens():
    """Токены подписей моделей: контраст >= 4.5:1 в обеих темах (AA)."""
    css_path = Path(__file__).resolve().parent / "static" / "css" / "console.css"
    text = css_path.read_text(encoding="utf-8")
    light_at = text.index('[data-theme="light"]')
    parts = {"тёмная": text[:light_at], "светлая": text[light_at:]}

    def token(part: str, name: str) -> str:
        m = re.search(rf"{name}:\s*([^;]+);", part)
        assert m, f"токен {name} не найден в теме"
        return m.group(1).strip()

    def rgb(value: str) -> tuple[int, int, int]:
        assert re.fullmatch(r"#[0-9a-fA-F]{6}", value), f"не hex-цвет: {value}"
        return tuple(int(value[i:i + 2], 16) for i in (1, 3, 5))

    for theme, part in parts.items():
        surface = rgb(token(part, "--surface"))
        muted = rgb(token(part, "--muted"))
        alpha = float(token(part, "--caption-opacity"))
        blended = tuple(
            m * alpha + s * (1 - alpha) for m, s in zip(muted, surface)
        )
        ratio = _wcag_contrast(blended, surface)
        assert ratio >= 4.5, f"{theme} тема: контраст подписи {ratio:.2f}:1 < 4.5:1"
        print(f"  контраст подписи ({theme}): {ratio:.2f}:1")
    print("1.1 caption contrast tokens: OK")


def test_filter_miss_opacity_tokens():
    """Степень приглушения неотобранных строк: 0.30 / 0.25, hover 0.85."""
    css_path = Path(__file__).resolve().parent / "static" / "css" / "console.css"
    css = css_path.read_text(encoding="utf-8")
    light_at = css.index('[data-theme="light"]')
    base = css[:light_at]

    def token(part: str, name: str) -> str:
        m = re.search(rf"{name}:\s*([^;]+);", part)
        assert m, f"токен {name} не найден"
        return m.group(1).strip()

    def rule(selector: str) -> str:
        m = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", css)
        assert m, f"правило {selector} не найдено"
        return m.group(1)

    def opacity(selector: str) -> str:
        m = re.search(r"opacity:\s*([^;]+);", rule(selector))
        assert m, f"в правиле {selector} нет opacity"
        return m.group(1).strip()

    # Токены — одно значение для обеих тем (светлая наследует базовый блок).
    assert token(base, "--filter-miss-opacity") == "0.30"
    assert token(base, "--filter-miss-archived-opacity") == "0.25"

    # Правила приглушения ссылаются на токены, hover — 0.85.
    assert opacity("tr.filter-miss td") == "var(--filter-miss-opacity)"
    assert opacity("tr.archived.filter-miss td") == "var(--filter-miss-archived-opacity)"
    assert opacity(".history-item.filter-miss") == "var(--filter-miss-opacity)"
    assert opacity("tr.filter-miss:hover td") == "0.85"
    assert opacity("tr.archived.filter-miss:hover td") == "0.85"
    assert opacity(".history-item.filter-miss:hover") == "0.85"

    # Соседние правила не тронуты: бары графика и отобранные архивные строки.
    assert opacity("rect.dist-pt.filter-miss") == "0.5"
    assert opacity("tr.archived.filter-hit td") == "0.8"

    # Старых литералов в правилах приглушения не осталось.
    for selector in ("tr.filter-miss td", "tr.archived.filter-miss td",
                     ".history-item.filter-miss"):
        body = rule(selector)
        assert "0.55" not in body and "0.45" not in body, selector
    print("filter-miss opacity tokens: OK")


def test_main_highlight_dimming():
    """Главная: строки приглушены только когда отобрана часть строк."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def row_heads(html: str) -> dict[str, str]:
            heads: dict[str, str] = {}
            for row in _rating_rows(html):
                mid = re.search(r"/model/([\w-]+)", row)
                if mid:
                    heads[mid.group(1)] = row.split(">", 1)[0]
            return heads

        # (а) Отобрана часть строк: отобранные — filter-hit, прочие — filter-miss.
        html = client.get("/?view=highlight&filter=active").get_data(as_text=True)
        heads = row_heads(html)
        assert heads, "строки таблицы рейтинга не отрендерены"
        assert "filter-hit" in heads["alpha"], "отобранная строка без filter-hit"
        assert "filter-miss" not in heads["alpha"], "отобранная строка приглушена"
        assert "filter-miss" in heads["gamma"], "неотобранная строка не приглушена"
        assert "filter-hit" not in heads["gamma"], "неотобранная строка подсвечена"

        # (б) Поиск в подсветке не сужает состав: совпадение выделено,
        # несовпавшие строки остаются в таблице и приглушаются.
        html = client.get("/?q=alp&view=highlight&filter=all").get_data(
            as_text=True
        )
        heads = row_heads(html)
        assert len(_rating_rows(html)) == 3, "поиск скрыл строки в подсветке"
        assert "filter-hit" in heads["alpha"], "совпадение не подсвечено"
        assert "filter-miss" in heads["beta"], "несовпавшая строка не приглушена"
        assert "filter-miss" in heads["gamma"]
        assert (
            'data-live-count-value>3</a> · подсвечено '
            '<span data-live-hits-value>1</span>'
        ) in html
        assert 'data-live-empty="search" hidden' in html

        # (в) Поиск без совпадений в подсветке: строки видны, приглушения нет,
        # вместо пустого состояния — подпись «ничего не подсвечено».
        html = client.get("/?q=zzz&view=highlight&filter=all").get_data(
            as_text=True
        )
        assert len(_rating_rows(html)) == 3, "пустой поиск скрыл строки"
        heads = row_heads(html)
        for mid, head in heads.items():
            assert "filter-hit" not in head and "filter-miss" not in head, (
                f"{mid}: приглушение без подсвеченных строк — {head}"
            )
        assert "data-live-hit-hint" in html and "data-live-hit-hint hidden" not in html
        assert 'data-live-empty="search" hidden' in html

        # (г) Не отобрана ни одна строка — приглушения нет (спецификация).
        models_yaml = ["models:"]
        for mid in ("n01", "n02"):
            models_yaml += [
                f"  - id: {mid}",
                f"    name: Model {mid}",
                "    agent: Agent",
                "    provider: Prov",
                "    added: 2026-01-01",
                "    status: active",
            ]
        _write(paths["models"], "\n".join(models_yaml) + "\n")
        _write(paths["journal"], "")
        data_cache.clear()
        html = client.get("/?view=highlight&filter=inactive").get_data(as_text=True)
        heads = row_heads(html)
        assert heads, "строки таблицы рейтинга не отрендерены"
        for mid, head in heads.items():
            assert "filter-hit" not in head and "filter-miss" not in head, (
                f"{mid}: строка приглушена без отобранных — {head}"
            )
        assert "Ничего не подсвечено" in html, "нет подсказки о пустом отборе"
    print("main highlight dimming: OK")


def test_tables_scope_col():
    """Все заголовки таблиц консоли имеют scope="col"."""
    with _temp_storage() as _paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        for url in ("/", "/settings"):
            html = client.get(url).get_data(as_text=True)
            ths = re.findall(r"<th\b[^>]*>", html)
            assert ths, f"{url}: таблиц с th не найдено"
            bad = [t for t in ths if 'scope="col"' not in t]
            assert not bad, f"{url}: th без scope=\"col\": {bad[:3]}"
    print("1.3 tables scope col: OK")


def test_rec_alternatives():
    """Карточки рекомендаций на главной больше нет (change v2-personal-main)."""
    with _temp_storage() as paths:
        ids = ["m01", "m02", "m03", "m04"]
        models_yaml = ["models:"]
        for mid in ids:
            models_yaml += [
                f"  - id: {mid}",
                f"    name: Model {mid}",
                "    agent: Agent",
                "    provider: Prov",
                "    added: 2026-01-01",
                "    status: active",
            ]
        flags_yaml = ["answer_flags:", "  T-001:"]
        flags_yaml += [f"    {mid}: true" for mid in ids]
        _write(paths["models"], "\n".join(models_yaml) + "\n")
        _write(paths["flags"], "\n".join(flags_yaml) + "\n")
        _write(paths["journal"], "")
        data_cache.clear()

        server.app.config["TESTING"] = True
        client = server.app.test_client()
        html = client.get("/").get_data(as_text=True)

        assert html.count('class="rec-item rec-variant"') == 0, "карточки рекомендаций удалены"
        assert "Другая пара" not in html
        assert 'onclick="cycleRecommendation()"' not in html
        assert "Рекомендуемые модели к прогону" not in html

    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        html = client.get("/").get_data(as_text=True)
        assert html.count('class="rec-item rec-variant"') == 0
        assert "Другая пара" not in html
        assert 'onclick="cycleRecommendation()"' not in html
    print("2.2 rec alternatives: OK")


def test_rematch_count_unit():
    """R = вердикты − уникальные пары (синтетический индекс)."""
    with _temp_storage() as _paths:
        saved = server.ensure_index
        try:
            server.ensure_index = lambda: {
                "matchups_summary": {"total": 3},
                "elo_history": [
                    {"model_a_id": "a", "model_b_id": "b"},
                    {"model_a_id": "a", "model_b_id": "b"},
                    {"model_a_id": "a", "model_b_id": "c"},
                ],
            }
            data_cache.clear()
            assert server.memo_rematch_count() == 1, "повторная встреча не посчитана"

            # Fallback без matchups_summary: счётчик — по matchups_index
            server.ensure_index = lambda: {
                "matchups_index": [{"n": 1}, {"n": 2}],
                "elo_history": [
                    {"model_a_id": "a", "model_b_id": "b"},
                    {"model_a_id": "a", "model_b_id": "c"},
                ],
            }
            data_cache.clear()
            assert server.memo_rematch_count() == 0, "без повторов R должен быть 0"
        finally:
            server.ensure_index = saved
    print("3.1 rematch count: OK")


def test_summary_line():
    """Единая сводка: состав, ссылки, счётчик рематчей."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def segment(html: str) -> str:
            marker = '<div class="stats stats-summary"'
            assert marker in html, "нет блока сводки"
            return html.split(marker, 1)[1].split(">", 1)[1].split("</div>")[0]

        html = client.get("/").get_data(as_text=True)
        seg = segment(html)
        assert (
            'Моделей: <a href="/settings#models" data-live-count-value>2</a> из 3'
            in seg
        ), seg
        assert 'Вердиктов:' not in seg, seg
        assert "рематчей" not in seg, "рематчи в сводке не показываются"
        assert 'Пары:' not in seg, seg
        assert 'Таски:' not in seg, seg
        assert "Обновлено:" in seg
        assert "Прогресс" not in seg, "слово «Прогресс» в сводке запрещено"

        settings_html = client.get("/settings").get_data(as_text=True)
        settings_seg = segment(settings_html)
        assert 'Моделей: <a href="#models">2 из 3</a>' in settings_seg, settings_seg
        assert 'Вердиктов:' not in settings_seg
        assert "рематчей" not in settings_seg
        assert settings_html.index("settings-nav") < settings_html.index("stats stats-summary"), (
            "сводка должна идти после анкор-навигации"
        )

        # 2 вердикта одной пары: сегмент рематчей в сводке не появляется никогда
        _write(paths["journal"], _history_journal(2))
        data_cache.clear()
        html2 = client.get("/").get_data(as_text=True)
        assert "(рематчей: 1)" not in segment(html2), "рематч не должен показываться на главной"
        settings2 = client.get("/settings").get_data(as_text=True)
        assert "(рематчей: 1)" not in segment(settings2), "рематч не должен показываться в настройках"
    print("3.2 summary line: OK")


def test_progress_card_states():
    """Плашки прогресса на главной больше нет (change v2-personal-main)."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html, "плашка прогресса удалена с главной"
        assert "Прогресс прогона" not in html

        _write(paths["journal"], "")
        data_cache.clear()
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

        # Флаг ответа больше не виден на главной (очередь живёт в настройках до шага 4).
        _write(
            paths["flags"],
            FLAGS_YAML + "    gamma: true\n",
        )
        data_cache.clear()
        html2 = client.get("/").get_data(as_text=True)
        assert "progress-card" not in html2
        assert "готовы к прогону" not in html2
    print("3.4 progress card counts unanswered models: OK")


def _wave3_journal() -> str:
    """Журнал волны 3: T-001 и T-002, разные даты и исходы (replay ELO)."""
    elo_a = elo_b = elo.DEFAULT_ELO
    games_a = games_b = 0
    counters = {"T-001": 0, "T-002": 0}
    events = [
        ("T-001", "a", "2026-01-02"),
        ("T-002", "b", "2026-01-10"),
        ("T-002", "draw", "2026-01-20"),
    ]
    lines: list[str] = []
    for seq, (task, winner, day) in enumerate(events, start=1):
        if winner == "a":
            s_a, s_b = 1.0, 0.0
        elif winner == "b":
            s_a, s_b = 0.0, 1.0
        else:
            s_a, s_b = 0.5, 0.5
        before_a, before_b = elo_a, elo_b
        e_a = elo.expected_score(before_a, before_b)
        new_a, new_b = elo.update_elo(
            before_a, elo.k_factor(games_a), s_a, e_a,
            before_b, elo.k_factor(games_b), s_b, 1.0 - e_a,
        )
        elo_a, elo_b = new_a, new_b
        games_a += 1
        games_b += 1
        counters[task] += 1
        lines.append(json.dumps({
            "version": elo.VERDICT_VERSION,
            "seq": seq,
            "task": task,
            "matchup": f"{task}/{counters[task]:03d}",
            "model_a": "alpha",
            "model_b": "beta",
            "model_a_id": "alpha",
            "model_b_id": "beta",
            "winner": winner,
            "date": day,
            "recorded_at": f"{day}T10:00:00+03:00",
            "elo": {
                "alpha": {"before": before_a, "after": new_a, "delta": new_a - before_a},
                "beta": {"before": before_b, "after": new_b, "delta": new_b - before_b},
            },
        }, ensure_ascii=False))
    return "\n".join(lines) + "\n"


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


def test_sort_tags_by_elo_uses_full_registry():
    """«По ELO» учитывает архивные модели при сортировке чипов."""
    models = {
        "old": {"developer": "Old", "elo": 1500, "status": "archived"},
        "new": {"developer": "New", "elo": 1300, "status": "active"},
    }
    assert server._sort_tags_by_elo(["New", "Old"], models, "developer") == [
        "Old", "New",
    ]
    print("sort tags by elo: OK")


def test_facet_chip_availability():
    """Доступность чипов зависит от статуса, других чипов и не зависит от поиска."""
    with _temp_storage() as paths:
        _write(paths["models"], FACET_MODELS_YAML)
        data_cache.clear()
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        assert "hidden" not in _chip_label(html, "developers", "Dev")
        assert "hidden" in _chip_label(html, "developers", "Old")
        assert "hidden" in _chip_label(html, "providers", "Cursor")

        html = client.get("/?harnesses=Codex").get_data(as_text=True)
        assert "hidden" not in _chip_label(html, "providers", "Prov")
        assert "hidden" in _chip_label(html, "providers", "Cursor")
        assert "hidden" in _chip_label(html, "harnesses", "Devin")

        # Выбранное значение остаётся доступным, даже если стало пустым.
        html = client.get("/?harnesses=Codex&providers=Cursor").get_data(as_text=True)
        assert "hidden" not in _chip_label(html, "providers", "Cursor")
        assert 'name="providers" value="Cursor" checked' in html

        # Текстовый поиск не меняет набор чипов.
        html = client.get("/?q=alpha").get_data(as_text=True)
        assert "hidden" in _chip_label(html, "developers", "Old")

        html = client.get("/settings?harnesses=Codex").get_data(as_text=True)
        assert "hidden" in _chip_label(html, "providers", "Cursor")

        # Пустые сегменты «Показывать» приглушены, но остаются доступными.
        html = client.get("/?harnesses=Codex").get_data(as_text=True)
        segment = _segment_label(html, "filter", "inactive")
        assert "segment-empty" in segment and "0 моделей" in segment
        assert "disabled" not in segment
        html = client.get("/?harnesses=Codex&filter=inactive").get_data(as_text=True)
        assert 'value="inactive" checked' in html

        print("facet chip availability: OK")


def test_wave3_rating_search_sort():
    """Волна 3: поиск `q` и сортировка таблицы рейтинга."""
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
        assert 'data-live-count-value>1</a> из 3' in html

        # Полный пул с учётом фильтра «Все»: несовпавшие строки остаются
        # в DOM с hidden и возвращаются после очистки поля.
        html = client.get("/?q=alph&filter=all").get_data(as_text=True)
        assert len(_rating_rows(html)) == 1
        assert len(_all_rating_rows(html)) == 3
        for model_id in ("beta", "gamma"):
            row = next(r for r in _all_rating_rows(html) if f"model/{model_id}" in r)
            assert re.search(r"<tr\b[^>]*\bhidden\b", row), model_id

        # Пустой результат: таблица скрыта, пустое состояние видно.
        html = client.get("/?q=zzz").get_data(as_text=True)
        assert _rating_rows(html) == []
        assert 'data-live-table hidden' in html
        assert 'data-live-empty="search"' in html
        assert 'data-live-empty="search" hidden' not in html

        # «Сбросить» переключается без перезагрузки; data-other-active
        # сохраняет её при активном фильтре после очистки поиска.
        html = client.get("/?q=alpha").get_data(as_text=True)
        reset = re.search(r'<a[^>]*class="filter-reset"[^>]*>', html).group(0)
        assert "data-live-reset" in reset and " hidden" not in reset
        html = client.get("/?q=alpha&filter=all").get_data(as_text=True)
        reset = re.search(r'<a[^>]*class="filter-reset"[^>]*>', html).group(0)
        assert 'data-other-active="1"' in reset and " hidden" not in reset
        html = client.get("/").get_data(as_text=True)
        reset = re.search(r'<a[^>]*class="filter-reset"[^>]*>', html).group(0)
        assert " hidden" in reset

        _write(paths["models"], MODELS_YAML + """\
  - id: delta
    name: Delta
    developer: Other
    provider: Other
    harness: Other
    added: 2026-01-01
    status: active
""")
        data_cache.clear()
        # Комбинация с чипами разработчиков (И между группами)
        html = client.get("/?q=elta&developers=Other").get_data(as_text=True)
        rows = _rating_rows(html)
        assert len(rows) == 1 and "model/delta" in rows[0]
        html = client.get("/?q=elta&developers=Dev").get_data(as_text=True)
        assert _rating_rows(html) == []
        assert "Ничего не найдено по запросу" in html and "elta" in html
        assert 'data-live-table hidden' in html
        assert 'data-live-empty="search" hidden' not in html
        # Подсветка: поиск не сужает список — совпадение выделено, прочие
        # строки остаются видимыми и приглушаются.
        html = client.get("/?q=elta&view=highlight").get_data(as_text=True)
        assert len(_rating_rows(html)) == 4, "поиск сузил список в подсветке"
        assert (
            'data-live-count-value>4</a> · подсвечено '
            '<span data-live-hits-value>1</span>'
        ) in html
        delta_head = next(
            r for r in _all_rating_rows(html) if "model/delta" in r
        ).split(">", 1)[0]
        alpha_head = next(
            r for r in _all_rating_rows(html) if "model/alpha" in r
        ).split(">", 1)[0]
        assert "filter-hit" in delta_head and "filter-miss" not in delta_head
        assert "filter-miss" in alpha_head and "filter-hit" not in alpha_head
        # Все строки пула несут data-search; скрытые возвращает очистка.
        assert all("data-search=" in r for r in _all_rating_rows(html))

        # Невалидный sort игнорируется
        html = client.get("/?sort=hack").get_data(as_text=True)
        assert "aria-sort" not in html
        assert len(_rating_rows(html)) == 3

        # Прежде сортировка по ELO больше не поддерживается: деградация в порядок по умолчанию
        html = client.get("/?sort=elo&dir=asc").get_data(as_text=True)
        rows = _rating_rows(html)
        assert "model/alpha" in rows[0], "sort=elo деградирует в порядок по умолчанию"
        assert "aria-sort" not in html
        assert 'href="/?sort=elo' not in html, "колонки ELO больше нет"
        assert 'href="/?sort=trend' not in html, "колонки «Тренд» больше нет"
        # Сортировка по «Итоговый балл»: aria-sort и стрелка только у активной колонки
        html = client.get("/?sort=personal&dir=desc").get_data(as_text=True)
        assert html.count('aria-sort="descending"') == 1
        assert 'href="/?sort=personal&amp;dir=asc"' in html
        assert '<span class="rank-num">—</span>' in _rating_rows(html)[0], "у неоценённых нет места"

        # Ссылки сортировки сохраняют поиск и чипы
        html = client.get("/?q=alpha&developers=Dev&sort=name&dir=asc").get_data(as_text=True)
        assert 'href="/?q=alpha&amp;developers=Dev&amp;sort=name&amp;dir=desc"' in html
        assert 'href="/?q=alpha&amp;developers=Dev&amp;sort=personal&amp;dir=desc"' in html

        # По умолчанию — по месту, без aria-sort и стрелок; комбобокс подключён
        html = client.get("/").get_data(as_text=True)
        assert "aria-sort" not in html
        assert "sort-arrow" not in html
        assert 'id="verdictForm"' not in html, "формы вердикта на главной нет"
    print("wave3 rating search and sort: OK")


def test_archive_section_search():
    """Секция «Архивные модели (N)»: поиск q сужает её, как и таблицу."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # Совпадение с архивной моделью: пункт виден, счётчик 1, секция открыта
        html = client.get("/?q=gamm").get_data(as_text=True)
        section = re.search(r'<details class="archived-section"[^>]*>', html)
        assert section, "секция архива пропала"
        assert " hidden" not in section.group(0), "секция скрыта при совпадении"
        assert "Архивные модели (<span data-archived-count>1</span>)" in html
        item = re.search(r'<li[^>]*data-search="gamma gamma"[^>]*>', html)
        assert item and " hidden" not in item.group(0)

        # Поиск мимо архива: пункты и секция скрыты, счётчик 0
        html = client.get("/?q=alph").get_data(as_text=True)
        section = re.search(r'<details class="archived-section"[^>]*>', html)
        assert section and " hidden" in section.group(0)
        assert "Архивные модели (<span data-archived-count>0</span>)" in html
        items = re.findall(r'<li[^>]*data-search="[^"]*"[^>]*>', html)
        assert items and all(" hidden" in item for item in items)

        # Пустой запрос: все архивные пункты возвращаются
        html = client.get("/").get_data(as_text=True)
        section = re.search(r'<details class="archived-section"[^>]*>', html)
        assert section and " hidden" not in section.group(0)
        assert "Архивные модели (<span data-archived-count>1</span>)" in html
        assert re.search(r'<li[^>]*data-search="gamma gamma"[^>]*>', html)
    print("archive section search: OK")


def test_rating_momentum_indicator():
    """Тренда на главной больше нет; sort=trend деградирует в порядок по умолчанию."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        _write(paths["journal"], _history_journal(16, "baaaaaaaaaaaaaaa"))
        data_cache.clear()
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
        assert "data-live-reset" in html
        assert "data-live-link" in html
        assert "data-archived-section" in html, "секция архива без live-маркера"
        assert "data-archived-count" in html, "счётчик архива без live-маркера"
        assert 'data-live-status' in html and 'aria-live="polite"' in html
        # Ссылка сортировки и экспорта помечены для синхронизации
        assert 'class="sort-link" data-live-link' in html
        assert 'href="/export/rating.csv' in html
        # Серверный onchange сохранён для no-JS
        assert 'name="q" value=""' in html
        assert "this.form.submit()" in html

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
            assert "data-archived-section" in html
            assert "data-archived-count" in html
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
        _write(paths["journal"], _wave3_journal())
        data_cache.clear()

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
            "Место;id;Имя;Разработчик;Провайдер;Харнесс;Итоговый балл;"
            "Программирование;Деловые задачи;Знания и точность;Заморожена"
        )
        assert "ELO" not in lines[0] and "Винрейт" not in lines[0]
        for line in lines[1:]:
            assert line.count(";") == 10, line
        assert any(";beta;Beta;" in line for line in lines[1:])

        resp = client.get("/export/rating.json?sort=personal&dir=asc&q=beta")
        payload = resp.get_json()
        assert payload["count"] == 1 and payload["rows"][0]["id"] == "beta"
        assert payload["sort"] == "personal" and payload["dir"] == "asc"
        assert payload["filters"]["q"] == "beta"
        assert payload["generated_at"]
        assert payload["external"]["personal_index_version"] == "p1"
        assert set(payload["rows"][0]) == {
            "place", "id", "name", "developer", "provider", "harness",
            "personal", "coding", "knowledge", "general", "frozen",
        }

        # Экспорт истории удалён (V2 фаза 2, шаг 4)
        assert client.get("/export/history.csv").status_code == 404
        assert client.get("/export/history.json").status_code == 404

        # Экспорт — только чтение: журнал не меняется
        journal_before = paths["journal"].read_bytes()
        client.get("/export/rating.csv")
        assert paths["journal"].read_bytes() == journal_before
    print("wave3 export routes: OK")


def test_wave3_read_only_degrade():
    """Волна 3: в слепке нет комбобокса; фильтры, сортировка, экспорт и поиск остаются."""
    with _temp_storage() as paths:
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        _write(paths["journal"], _wave3_journal())
        data_cache.clear()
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

        # 5.2: метаданные частичные — добавлена и статус, без версии и релиза
        assert 'id="model-meta"' in html
        assert "<dt>Добавлена</dt><dd>2026-01-01</dd>" in html
        assert "<dt>Статус</dt><dd>активна</dd>" in html
        assert "<dt>Версия</dt>" not in html and "<dt>Релиз</dt>" not in html

        # Архивная модель рендерится без ELO-места
        gamma = client.get("/model/gamma").get_data(as_text=True)
        assert "detail-elo" not in gamma

        # 5.2: полные метаданные — все пять полей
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
        assert "<dt>Версия</dt><dd>1.2</dd>" in full
        assert "<dt>Релиз</dt><dd>2025-12-01</dd>" in full
        assert "<dt>Добавлена</dt><dd>2026-01-01</dd>" in full
        assert "<dt>Статус</dt><dd>активна</dd>" in full
        assert "<dt>Заметки</dt><dd>Тестовая заметка</dd>" in full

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


def test_filter_settings_trigger():
    """Триггер «Настройки фильтра» — кнопка в шапке, подписи и бейдж."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        html = client.get("/").get_data(as_text=True)
        actions = html.index('<span class="filter-head-actions">')
        rows = html.index('<div class="filter-rows">')
        assert actions < html.index('<details class="filter-settings">') < rows
        assert "Режим отображения" in html
        assert "Сортировка чипов" in html
        assert ">Режим<" not in html and ">Чипы<" not in html
        assert "Порядок чипов" not in html, "старый aria-label не остался"

        # «Сбросить» живёт в той же обёртке шапки, что и кнопка настроек
        filtered = client.get("/?developers=Dev").get_data(as_text=True)
        actions = filtered.index('<span class="filter-head-actions">')
        rows = filtered.index('<div class="filter-rows">')
        assert actions < filtered.index('class="filter-reset"') < rows

        # Подпись-бейдж не-дефолтных настроек не изменилась
        state = client.get("/?view=highlight&chips=elo").get_data(as_text=True)
        assert "Настройки фильтра — подсветка · чипы по ELO" in state
    print("filter settings trigger: OK")


def test_history_row_grid_css():
    """Строка ленты — сетка с областями; перечёркивание не задевает чип и действие."""
    css_path = Path(__file__).resolve().parent / "static" / "css" / "console.css"
    css = css_path.read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)  # комментарии не часть селектора

    def rule_for(selector: str) -> str | None:
        """Тело правила, в списке селекторов которого есть selector."""
        for m in re.finditer(r"([^{}]+)\{([^}]*)\}", css):
            selectors = [s.strip() for s in m.group(1).split(",")]
            if selector in selectors:
                return m.group(2)
        return None

    item = rule_for(".history-item")
    assert item, "правило .history-item не найдено"
    assert "display: grid" in item, "строка ленты не переведена на сетку"
    assert "aelo" in item and "belo" in item, "нет областей для счёта сторон"
    assert "flex-wrap" not in item, "строка осталась flex-потоком"

    assert rule_for(".history-item-no-task"), "нет модификатора строки без бейджа"
    assert rule_for('.history-side[data-side="a"]'), "сторона A не размещена по колонке"
    assert rule_for('.history-elo-group[data-side="a"]'), "счёт A не размещён по колонке"
    assert rule_for(".history-meta"), "нет кластера метаданных"

    # Перечёркивание аннулированных — адресное: чип пары и действие не задеты.
    strike = rule_for(".history-item-voided .history-side a")
    assert strike and "line-through" in strike
    for selector in (".history-item-voided .matchup-chip",
                     ".history-item-voided .void-form",
                     ".history-item-voided > span"):
        assert rule_for(selector) is None, f"правило {selector} не должно быть"
    print("history row grid css: OK")


def _caption_inputs(html: str) -> list[str]:
    """Все поля с именем `captions` (флажок панели и скрытые копии)."""
    return re.findall(r'<input[^>]*\bname="captions"[^>]*>', html)


def test_caption_toggle_server():
    """Переключатель «Отражать атрибуты модели»: дефолт — видны,
    `captions=hide` — скрыты; состояние переносится в бейдж, hidden-поля
    и ссылку «Сбросить»."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def page(url: str) -> str:
            return client.get(url).get_data(as_text=True)

        # Дефолт: флажок отмечен, подписи видны, параметра в адресе нет.
        default = page("/")
        boxes = _caption_inputs(default)
        assert len(boxes) == 2, f"ожидались флажок и hidden-компаньон: {boxes}"
        checkbox = next(b for b in boxes if 'type="checkbox"' in b)
        assert "checked" in checkbox, "флажок подписи снят по умолчанию"
        assert "model-caption" in default, "подписи скрыты по умолчанию"
        assert "подписи скрыты" not in default, "бейдж показывает не-дефолтное состояние"
        assert "captions=" not in default, "в дефолтном адресе лишний параметр"

        # Скрытие: флажок снят, подписи погашены, состояние живёт в URL.
        hidden_page = page("/?captions=hide")
        boxes = _caption_inputs(hidden_page)
        checkbox = next(b for b in boxes if 'type="checkbox"' in b)
        assert "checked" not in checkbox, "флажок подписи отмечен при captions=hide"
        assert "model-caption" not in hidden_page, "подписи не скрылись"
        assert "подписи скрыты" in hidden_page, "бейдж не сообщает о скрытии"

        # Ссылка «Сбросить» сохраняет состояние флажка.
        assert 'href="/?captions=hide"' in hidden_page, "«Сбросить» вернул подписи"

        # Hidden-поля отдельных форм страницы сохраняют состояние.
        settings = page("/settings?captions=hide")
        hidden = [i for i in _caption_inputs(settings) if 'type="hidden"' in i]
        assert hidden, "hidden-поля не сохраняют скрытие подписей"
        assert all('value="hide"' in i for i in hidden), "hidden-поле с чужим значением"

        # Невалидное значение — дефолт (флажок отмечен, подписи видны).
        invalid = page("/?captions=lol")
        boxes = _caption_inputs(invalid)
        checkbox = next(b for b in boxes if 'type="checkbox"' in b)
        assert "checked" in checkbox, "невалидное значение не дефолт"
        assert "model-caption" in invalid, "невалидное значение не дефолт"
    print("caption toggle server: OK")


def test_caption_hidden_per_page():
    """Подписи гаснут на страницах с блоком «Фильтр» и остаются на
    страницах без него; экспорт данных подписи сохраняет (3.4, 3.5)."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        def page(url: str) -> str:
            return client.get(url).get_data(as_text=True)

        # Страницы с блоком «Фильтр»: подпись видна по умолчанию
        # и скрывается только явным `captions=hide`.
        for url, marker in (
            ("/", "model-caption"),
            ("/add", "model-caption"),
            ("/settings", "model-caption"),
        ):
            assert marker in page(url), f"{url}: подпись не выведена по умолчанию"
            assert marker not in page(f"{url}?captions=hide"), f"{url}: подпись не скрылась"

        # Страницы задачи нет (удалена в V2, фаза 2 шаг 4).
        assert client.get("/task/T-001").status_code == 404

        # Экспорт — это данные, а не вид: колонки подписи остаются.
        csv = client.get("/export/rating.csv?captions=show").get_data(as_text=True)
        assert "Разработчик" in csv and "Провайдер" in csv and "Харнесс" in csv, "в CSV экспорта нет колонок подписи"
        payload = json.loads(
            client.get("/export/rating.json?captions=show").get_data(as_text=True)
        )
        assert payload["rows"], "экспорт рейтинга пуст"
        assert payload["rows"][0]["developer"] == "Dev"
        assert payload["rows"][0]["provider"] == "Prov"
        assert payload["rows"][0]["harness"] == "Harness"
    print("caption hidden per page: OK")


if __name__ == "__main__":
    test_key_changes_per_file()
    test_data_key_external_digest()
    test_builder_runs_once()
    test_clear_resets()
    test_parallel_cached_single_build()
    test_requests_do_not_reread_journal()
    test_routes_smoke()
    test_version_badge()
    test_merge_history_feed_unit()
    test_pair_hints_island()
    test_caption_contrast_tokens()
    test_tables_scope_col()
    test_pagination_items_window()
    test_rec_alternatives()
    test_rematch_count_unit()
    test_summary_line()
    test_progress_card_states()
    test_progress_card_counts_unanswered_models()
    test_sort_tags_by_elo_uses_full_registry()
    test_facet_chip_availability()
    test_wave3_rating_search_sort()
    test_archive_section_search()
    test_rating_momentum_indicator()
    test_live_search_main_contract()
    test_wave3_export_routes()
    test_wave3_read_only_degrade()
    test_wave4_profile()
    test_wave5_chart_links()
    test_filter_settings_trigger()
    test_filter_miss_opacity_tokens()
    test_main_highlight_dimming()
    test_history_row_grid_css()
    test_caption_toggle_server()
    test_caption_hidden_per_page()
    print("\nALL DATA CACHE TESTS PASSED")
