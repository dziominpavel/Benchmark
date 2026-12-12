#!/usr/bin/env python3
"""
test_export.py — статический слепок витрины: read-only режим и команда экспорта.

Проверяет:
  * 1.1 — в обычном рендере плашки зеркала нет, в read-only есть
    (плашка со ссылкой в каталог, футер без «локальной консоли», favicon).
  * 1.2 — в read-only нет POST-форм и write-ссылок; обычный режим не изменился.
  * 1.3 — в read-only устаревший index.json пересчитывается без записи файла.
  * 2.1 — состав и детерминизм вывода export_web.py.
  * 2.2 — каждая внутренняя ссылка слепка разрешается в файл, маркеров нет.
  * 2.3 — целостность и пороги: нарушитель → ненулевой код, чистая сборка → 0.
  * 3.1 — строки архива и остров реестра «Рейтинга», номера рангов в span.
  * 3.2 — шаблон строк архива матрицы «Настроек» и данные участников истории.
  * 3.3 — JSON-остров аналитики содержит все модели полного состава.
  * Волна 2: аннулированные строки истории в слепке (пометка, причина,
    участники), контролы аннулирования недоступны, фильтр «Показывать
    аннулированные» сохраняется, mirror.js знает про оба маркера.
  * Волна 4: страницы задач в слепке (`task/<id>/index.html`), бейдж таска
    и ID настроек ведут на статическую страницу задачи, слепок без записи
    (нет кнопки, task.md, форм аннулирования); аналитика A1–A8 в слепке без
    live-контролов (линии/период, ссылки ячеек матрицы, разбивка по таскам
    только при 2+ активных); профиль — место/последний матч/покрытие, ссылки
    вердиктов, поиск и сортировка «Личных встреч» остаются в слепке (read-only),
    aria-sort обновляется клиентом.
  * Версия и сборка консоли: маркеры `.footer-version` (тег релиза) и
    `.footer-build` (время коммита) в подвале слепка.

Запуск: python tools/test_export.py
"""

from __future__ import annotations

import io
import json
import re
import sys
import tempfile
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_cache
import elo
import export_web
import external_rating
import lookups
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


@contextmanager
def _temp_storage():
    """tmp-хранилище с подменой путей elo/server/lookups на время теста."""
    with tempfile.TemporaryDirectory(prefix="bench_export_") as tmp_str:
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


@contextmanager
def _read_only():
    """Включает режим «только просмотр» и гарантированно возвращает флаг."""
    saved = bool(server.app.config.get("READ_ONLY"))
    server.app.config["READ_ONLY"] = True
    try:
        yield
    finally:
        server.app.config["READ_ONLY"] = saved


def test_read_only_two_modes():
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # Обычная локальная консоль: плашки зеркала нет
        html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" not in html, "плашка не должна появляться в локальной консоли"
        assert "локальная консоль" in html, "пропал футер локальной консоли"
        assert "__catalog__" not in html, "маркер каталога просочился в обычный рендер"

        # Read-only слепок: плашка, ссылка в каталог, favicon, футер зеркала
        with _read_only():
            html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" in html, "в read-only нет плашки зеркала"
        assert "только просмотр" in html, "нет пометки «только просмотр»"
        assert "__catalog__" in html, "нет ссылки в каталог по маркеру"
        assert '__root__icon.png' in html, "нет favicon по маркеру __root__"
        assert "локальная консоль" not in html, "футер read-only упоминает локальную консоль"
        assert "демонстрационная копия" in html

        # Возврат к обычному режиму: плашка исчезает
        html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" not in html, "флаг read-only не вернулся в исходное состояние"
    print("1.1 read-only two modes: OK")


def test_read_only_inert_controls():
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # Обычный режим: контролы записи на месте (условия их не отключили)
        home = client.get("/").get_data(as_text=True)
        assert 'method="POST"' in home and 'action="/verdict"' in home
        assert "usePair(" in home, "пропал скрипт формы вердикта"
        assert "this.form.submit()" in home, "фильтры обычной консоли потеряли автоприменение"
        model_html = client.get("/model/alpha").get_data(as_text=True)
        assert 'href="/edit/alpha"' in model_html
        settings = client.get("/settings").get_data(as_text=True)
        assert 'action="/answer_flags"' in settings
        assert 'href="/add"' in settings and 'href="/add_task"' in settings

        # Слепок: POST-форм и write-адресов нет, контролы — в disabled fieldset
        with _read_only():
            home = client.get("/").get_data(as_text=True)
            model_html = client.get("/model/alpha").get_data(as_text=True)
            settings = client.get("/settings").get_data(as_text=True)

        for name, page in (("главная", home), ("модель", model_html),
                           ("настройки", settings)):
            assert "method=" + '"POST"' not in page, f"{name}: осталась POST-форма"
            for ref in ('href="/edit', 'href="/add', 'action="/verdict"',
                        'action="/answer_flags"', 'action="/lookups',
                        'action="/task/'):
                assert ref not in page, f"{name}: остался write-адрес {ref}"

        assert "<fieldset disabled" in home and "<fieldset disabled" in settings
        assert "Прогнать" in home and "disabled>Прогнать</button>" in home
        assert 'onclick="usePair(' not in home, "кнопка запуска осталась активной"
        assert "function validate" not in home, "скрипт записи отрендерен в read-only"
        assert 'aria-disabled="true"' in model_html, "«Изменить» не обезврежена"
        assert 'title="Запись доступна только администратору."' in model_html
        assert 'title="Запись доступна только администратору."' in settings
    print("1.2 read-only inert controls: OK")


def test_read_only_no_cache_write():
    with _temp_storage() as paths:
        # Заведомо устаревший кэш: дайджест не совпадает с журналом
        _write(paths["index"], json.dumps({"matchups_digest": "stale"}))
        stale_text = paths["index"].read_text(encoding="utf-8")

        server.app.config["TESTING"] = True
        client = server.app.test_client()

        with _read_only():
            resp = client.get("/")
            assert resp.status_code == 200
            assert paths["index"].read_text(encoding="utf-8") == stale_text, (
                "read-only перезаписал устаревший index.json"
            )
            idx = server.ensure_index()
            assert idx.get("matchups_digest") != "stale", (
                "устаревший индекс не пересчитан в памяти"
            )

        # Обычный режим: тот же устаревший кэш обновляется на диске
        data_cache.clear()
        client.get("/")
        assert paths["index"].read_text(encoding="utf-8") != stale_text, (
            "обычный режим не обновил устаревший index.json"
        )
    print("1.3 read-only keeps stale cache: OK")


def _big_journal(count: int) -> str:
    """Синтетический журнал на count вердиктов между alpha и beta."""
    base = datetime(2026, 1, 2, 10, 0, 0)
    lines = []
    for seq in range(1, count + 1):
        ts = base + timedelta(minutes=seq)
        lines.append(json.dumps({
            "version": 1,
            "seq": seq,
            "task": "T-001",
            "matchup": f"T-001/{seq:04d}",
            "model_a": "alpha",
            "model_b": "beta",
            "model_a_id": "alpha",
            "model_b_id": "beta",
            "winner": "a" if seq % 2 else "b",
            "date": ts.date().isoformat(),
            "recorded_at": ts.isoformat(timespec="seconds"),
        }, ensure_ascii=False))
    return "\n".join(lines) + "\n"


def test_export_output_and_determinism():
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_a_") as dir_a, \
                tempfile.TemporaryDirectory(prefix="bench_mirror_b_") as dir_b:
            with _read_only():
                assert export_web.main(["--out", dir_a]) == 0
                assert export_web.main(["--out", dir_b]) == 0
            files_a = {
                p.relative_to(dir_a).as_posix(): p.read_bytes()
                for p in Path(dir_a).rglob("*") if p.is_file()
            }
            files_b = {
                p.relative_to(dir_b).as_posix(): p.read_bytes()
                for p in Path(dir_b).rglob("*") if p.is_file()
            }
            assert set(files_a) == set(files_b), "состав сборок различается"
            for name, data in files_a.items():
                assert files_b[name] == data, f"содержимое различается: {name}"
            for expected in (
                "index.html", "history/index.html", "stats/index.html",
                "settings/index.html", "model/alpha/index.html",
                "model/gamma/index.html", "task/T-001/index.html",
                "static/css/console.css",
                "static/js/theme.js", "static/js/mirror.js",
                "static/js/filter-panel.js", "icon.png",
            ):
                assert expected in files_a, f"нет файла вывода: {expected}"
    print("2.1 export output and determinism: OK")


def test_export_links_and_markers():
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_links_") as out:
            with _read_only():
                assert export_web.main(["--out", out, "--catalog-depth", "3"]) == 0
            errors = export_web.check_output(Path(out), 3)
            assert not errors, f"целостность нарушена: {errors}"
            html = (Path(out) / "index.html").read_text(encoding="utf-8")
            assert "../../../" in html, "ссылка в каталог не учла --catalog-depth"
            assert "__root__" not in html and "__catalog__" not in html
            history = (Path(out) / "history" / "index.html").read_text(encoding="utf-8")
            assert 'href="../static/css/console.css"' in history
            model = (Path(out) / "model" / "alpha" / "index.html").read_text(encoding="utf-8")
            assert 'src="../../static/js/theme.js"' in model
            assert 'data-mirror-root="../../"' in model, \
                "страница модели без корня слепка для клиентских ссылок"

            # Кнопка «Настройки фильтра» и её скрипт есть на всех уровнях слепка
            for name, page, src in (
                ("главной", html, "static/js/filter-panel.js"),
                ("истории", history, "../static/js/filter-panel.js"),
                ("модели", model, "../../static/js/filter-panel.js"),
            ):
                assert f'src="{src}"' in page, f"слепок {name}: нет filter-panel.js"

            # Версия и сборка запечены в подвал слепка (та же строка shell)
            version = server.app_version()
            build = server.app_build_time()
            version_mark = f'<span class="footer-version" title="Версия консоли">{version}</span>'
            build_mark = f'<span class="footer-build" title="Дата и время сборки">сборка {build}</span>'
            for name, page in (("главной", html), ("истории", history), ("модели", model)):
                assert version_mark in page, f"слепок {name} без версии в подвале"
                assert build_mark in page, f"слепок {name} без сборки в подвале"

            # Волна 3: read-only фильтры, сортировка и клиентский экспорт
            # остаются, live-only элементы — нет
            assert 'name="q"' in html and "filter-search" in html
            assert "data-search=" in html
            assert "export-links" in html and 'data-export="rating"' in html
            assert "/export/rating" not in html
            assert "sort-link" in html
            for marker in ("data-combobox", "combobox.js"):
                assert marker not in html, f"слепок главной: live-only {marker}"
            assert "export-links" in history and 'data-export="history"' in history
            assert "/export/history" not in history
            assert 'name="pair"' in history, "слепок истории: пропал поиск по паре"
            assert 'name="task"' in history
            assert 'name="from"' in history and 'name="to"' in history
            assert 'name="outcome"' in history
            assert 'name="only_voided"' in history
            for marker in ("data-combobox", "combobox.js"):
                assert marker not in history, f"слепок истории: live-only {marker}"
            assert 'name="h2h_q"' in model, "слепок модели: пропал поиск соперника"
            assert "data-h2h-empty" in model
            assert "sort-link" in model and "aria-sort" in model
            assert 'class="badge-task" href="../task/T-001/"' in history
            assert "matchup-chip" in history and "/history?v=" not in history

            # Живой поиск: скрипт не подключён, live-разметки нет,
            # но сами поля поиска и data-search в слепке остаются.
            for name, page in (("главной", html), ("истории", history),
                               ("модели", model)):
                assert "live-search.js" not in page, f"слепок {name}: подключён live-search.js"
                for marker in ("data-live-search", "data-live-input",
                               "data-live-count", "data-live-empty",
                               "data-live-reset", "data-live-link"):
                    assert marker not in page, f"слепок {name}: live-only {marker}"
            assert "data-search=" in html
            assert "data-search=" in model
            assert "data-a=" in history, "слепок истории: строки без пары для поиска"

            # Клиентский слой ищет те же поля локально, без сервера
            mirror_js = (Path(out) / "static" / "js" / "mirror.js").read_text(
                encoding="utf-8")
            for marker in ('input[name="q"]', 'input[name="pair"]',
                           'input[name="h2h_q"]', "dataset.search"):
                assert marker in mirror_js, f"mirror.js: нет поиска {marker}"
    print("2.2 links and markers: OK")


def test_export_queue_pages():
    ids = [f"m{i:02d}" for i in range(15)]
    with _temp_storage() as paths:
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

        with tempfile.TemporaryDirectory(prefix="bench_mirror_queue_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            assert (root / "settings" / "queue-002" / "index.html").is_file(), \
                "нет второй страницы очереди"
            page1 = (root / "settings" / "index.html").read_text(encoding="utf-8")
            assert "queue-002/" in page1, "ссылка на вторую страницу не переписана в файл"
            assert "queue_page=" not in page1, "остались query-ссылки очереди"
            page2 = (root / "settings" / "queue-002" / "index.html").read_text(
                encoding="utf-8")
            assert "page-arrow" in page2, "на второй странице нет виджета пагинации"
            assert 'class="rank">101</td>' in page2, "вторая страница без строк 101+"
            assert 'id="mirror-models"' in page2, "страница очереди без острова реестра"
            assert 'href="../task/T-001/"' in page1, "ячейка таска очереди без ссылки"
            index = (root / "index.html").read_text(encoding="utf-8")
            assert 'href="task/T-001/"' in index, "таск карточки рекомендации без ссылки"
    print("2.2 queue pages: OK")


def _island_of(html: str, island_id: str) -> dict:
    """Разбирает JSON-остров зеркала по id."""
    match = re.search(
        r'<script type="application/json" id="' + island_id + r'">(.*?)</script>',
        html, re.S)
    assert match, f"нет острова {island_id}"
    return json.loads(match.group(1))


def test_export_mirror_layer():
    """3.1–3.3: острова данных, шаблоны архива, скрипт зеркала, снятые onchange.

    Обычный рендер (без экспорта) автоприменение фильтров сохраняет — его
    снимает именно postprocess слепка, чью работу исполняет mirror.js.
    """
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_layer_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")
            history = (root / "history" / "index.html").read_text(encoding="utf-8")
            stats = (root / "stats" / "index.html").read_text(encoding="utf-8")
            settings = (root / "settings" / "index.html").read_text(encoding="utf-8")

            # Скрипт зеркала подключён относительной ссылкой, файл в сборке
            assert 'src="static/js/mirror.js"' in index
            assert 'src="../static/js/mirror.js"' in settings
            assert 'src="../static/js/filter-panel.js"' in stats
            assert 'src="../static/js/filter-panel.js"' in settings
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            for marker in ("mirror-archived-rows", "mirror-table-wrap",
                           "mirror-stats-data", "HISTORY_PAGE_SIZE",
                           "rating-legend", "MIRROR_ROOT", "modelHref"):
                assert marker in script, f"mirror.js: нет маркера {marker}"
            assert "matchesSearch(li.dataset.search" in script, (
                "mirror.js: поиск не сужает секцию архива")
            # Клиентский слой строит ссылки моделей от корня слепка, а не от
            # корня домена: на витрине «/model/…» уводит за пределы слепка.
            assert 'href="/model/' not in script, "mirror.js: корневая ссылка модели"
            assert 'data-mirror-root=""' in index, "главная без корня слепка"
            assert 'data-mirror-root="../"' in stats, "аналитика без корня слепка"

            # Навигационные onchange фильтров сняты (их роль играет mirror.js)
            for name, page in (("главная", index), ("история", history),
                               ("аналитика", stats), ("настройки", settings)):
                assert "this.form.submit()" not in page, f"{name}: остался onchange фильтров"

            # Остров реестра: полный состав, архивы отмечены
            island = _island_of(index, "mirror-models")
            assert set(island) == {"alpha", "beta", "gamma"}
            assert island["alpha"]["s"] == "active" and island["gamma"]["s"] == "archived"
            assert _island_of(history, "mirror-models") == island
            assert _island_of(settings, "mirror-models") == island
            assert set(_island_of(stats, "mirror-stats-data")) == {"alpha", "beta", "gamma"}

            # 3.1: номера рангов выделены в span под клиентскую перенумерацию
            assert '<span class="rank-num">1</span>' in index
            assert '<span class="rank-num">2</span>' in index

            # 3.1: шаблон архива главной несёт строку gamma (и только её)
            assert '<template id="mirror-archived-rows">' in index
            index_tpl = index.split('<template id="mirror-archived-rows">', 1)[1]
            index_tpl = index_tpl.split("</template>", 1)[0]
            assert "model/gamma/" in index_tpl, "в шаблоне архива нет ссылки на gamma"
            assert 'class="archived' in index_tpl, "строка архива без статусной пометки"
            assert "model/alpha/" not in index_tpl and "model/beta/" not in index_tpl

            # 3.2: шаблон архива матрицы «Настроек» — строка gamma с чекбоксами
            assert '<template id="mirror-archived-rows">' in settings
            settings_tpl = settings.split('<template id="mirror-archived-rows">', 1)[1]
            settings_tpl = settings_tpl.split("</template>", 1)[0]
            assert 'value="gamma||T-001"' in settings_tpl

            # 3.2: строки истории несут участников для серверных фильтров
            assert 'data-a="alpha" data-b="beta"' in history
    print("3.x mirror data layer: OK")


def _void_export_journal() -> str:
    """Журнал: две записи alpha vs beta и tombstone на первую."""
    base = datetime(2026, 1, 2, 10, 0, 0)
    events = []
    for seq, winner in ((1, "a"), (2, "b")):
        ts = base + timedelta(minutes=seq)
        events.append(json.dumps({
            "version": 1,
            "seq": seq,
            "task": "T-001",
            "matchup": f"T-001/{seq:03d}",
            "model_a": "alpha",
            "model_b": "beta",
            "model_a_id": "alpha",
            "model_b_id": "beta",
            "winner": winner,
            "date": ts.date().isoformat(),
            "recorded_at": ts.isoformat(timespec="seconds"),
        }, ensure_ascii=False))
    ts = base + timedelta(minutes=3)
    events.append(json.dumps({
        "version": 1,
        "seq": 3,
        "task": "T-001",
        "matchup": "T-001/003",
        "void_of": "T-001/001",
        "reason": "ошибка протокола",
        "date": ts.date().isoformat(),
        "recorded_at": ts.isoformat(timespec="seconds"),
    }, ensure_ascii=False))
    return "\n".join(events) + "\n"


def test_export_history_voided():
    """Волна 2: аннулированные строки в слепке; контролы записи недоступны."""
    with _temp_storage() as paths:
        _write(paths["journal"], _void_export_journal())
        data_cache.clear()

        with tempfile.TemporaryDirectory(prefix="bench_mirror_void_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            history = (root / "history" / "index.html").read_text(encoding="utf-8")
            home = (root / "index.html").read_text(encoding="utf-8")

            # Аннулированная строка собрана в слепок: пометка, причина, участники
            assert "history-item-voided" in history, "нет пометки аннулированной строки"
            assert "ошибка протокола" in history, "нет причины аннулирования"
            rows = re.findall(
                r'<div data-a="[^"]*" data-b="[^"]*" class="history-item[^"]*"[^>]*>.*?</div>',
                history, re.S,
            )
            assert len(rows) == 2, f"строк истории: {len(rows)}"
            assert "history-item-voided" not in rows[0], "порядок ленты нарушен"
            assert "history-item-voided" in rows[1], "аннулированная строка не помечена"
            assert 'data-a="alpha" data-b="beta"' in rows[1], "нет участников у строки"

            # Контролы записи в зеркале недоступны, фильтр отображения остаётся
            assert 'action="/verdict/void"' not in history
            assert "Аннулировать" not in history
            assert "Показывать аннулированные" in history
            assert 'name="include_voided"' in history
            assert 'name="include_voided" value="1" checked' not in history, (
                "чекбокс аннулированных пришёл отмеченным — фильтр не скрыт по умолчанию"
            )
            assert "function swapModels" not in home
            assert 'name="date"' in home
            assert "Поменять A ↔ B" in home

            # Клиентский слой зеркала знает про аннулированные строки и фильтр
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            for marker in ("history-item-voided", "include_voided"):
                assert marker in script, f"mirror.js: нет маркера {marker}"
    print("wave2 export history voided: OK")


def test_export_task_pages():
    """Волна 4: страницы задач в слепке — без записи, ссылки разрешаются."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_task_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            task_file = root / "task" / "T-001" / "index.html"
            assert task_file.is_file(), "нет страницы задачи в слепке"
            task = task_file.read_text(encoding="utf-8")

            # Шапка и прогресс на месте, действий записи нет
            assert "Smoke" in task and "Benchmark" in task
            assert 'aria-disabled="true">Записать вердикт по таску' in task
            assert 'title="Запись доступна только администратору."' in task
            assert 'href="/?task=' not in task and 'href="/task' not in task
            assert "task/T-001/md" not in task, "ссылка task.md просочилась в слепок"
            assert "void-form-open" not in task and "Аннулировать" not in task
            assert "page-jump" not in task and "history-pagination" not in task
            assert '<div class="stat-value">1 из 1</div>' in task
            assert "T-001/001" in task and 'class="badge-task"' not in task

            # Переходы: ID таски в настройках — на статическую страницу задачи
            settings = (root / "settings" / "index.html").read_text(encoding="utf-8")
            assert 'href="../task/T-001/"' in settings, "ID таски настроек без ссылки"
    print("wave4 export task pages: OK")


def test_export_stats_analytics():
    """Волна 6: слепок аналитики — карточка «Рейтинг», live-контролы вырезаны."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_stats_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            stats = (Path(out) / "stats" / "index.html").read_text(encoding="utf-8")

            # Карточка «Рейтинг» и SVG-ссылки на профили (разрешаются в файлы)
            assert "Рейтинг" in stats and "Динамика ELO" in stats
            assert 'aria-label="Рейтинг: 2 моделей' in stats
            assert 'href="../model/alpha/"' in stats
            assert "line-legend" in stats and "нет матчей в периоде" not in stats

            # «Динамика ELO»: календарная ось и дневная подсказка
            assert "Матчи выбранных моделей по дням" in stats
            assert "в порядке записи" not in stats
            assert 'aria-label="Динамика ELO: линий 2, матчей 1, дней 1"' in stats
            assert "02.01.2026" in stats
            assert 'class="chart-line-hit"' in stats

            # Live-контролы выбора линий и периода в слепке не рендерятся
            assert "lines-form" not in stats
            assert 'name="lines"' not in stats and 'name="period"' not in stats
            assert "lines-presets" not in stats
            assert "lines-picker" not in stats

            # Удалённые блоки в слепке отсутствуют
            assert "Активность по дням" not in stats
            assert "Матрица пар" not in stats
            assert "Исходы" not in stats
            assert "Интервалы рейтинга" not in stats
            assert "Распределение Elo" not in stats

            # «Рейтинг» статичен: фильтры страницы в слепке не меняют SVG
            assert 'class="chart chart-rating"' in stats

            # Легенда пометки «≈» в слепке есть, надписи над строками нет
            assert 'id="rating-legend"' in stats, "в слепке нет легенды «Рейтинг»"
            assert "interval-group-label" not in stats, "в слепке осталась надпись группы"

            # Остальные карточки на месте
            assert "Разработчики, провайдеры и харнессы" in stats and "card-subtitle" in stats
            assert "Взлёты и падения" in stats and "delta-list" in stats
            assert "Сила оппозиции" in stats
            assert "Остывшие" not in stats

            # Волна 5: бары рейтинга и линии A2 кликабельны (ссылки моделей
            # разрешаются в файлы)
            assert 'class="dist-link"' in stats, "бары рейтинга слепка без ссылок"
            assert 'class="chart-line-hit"' in stats, "линии A2 слепка без ссылок"

            # Таблица «Силы оппозиции» собрана со всех страниц: каждая
            # активная модель — ровно одна строка
            opp = stats.split('id="opposition"', 1)[1]
            opp_models = re.findall(r'<td><a href="\.\./model/([^/]+)/">', opp)
            assert len(opp_models) == len(set(opp_models)), "строки оппозиции задвоены"
            assert len(opp_models) == 2, f"в слепке {len(opp_models)} строк оппозиции"
    print("wave6 export stats analytics: OK")


def test_check_output_violations():
    with tempfile.TemporaryDirectory(prefix="bench_mirror_bad_") as out:
        root = Path(out)
        (root / "bad.html").write_text(
            '<a href="/root">1</a>'
            '<a href="https://example.com/x">2</a>'
            '<a href="missing.html">3</a>'
            '<form method="POST" action="/x"></form>'
            "маркер __root__",
            encoding="utf-8",
        )
        (root / "static" / "js").mkdir(parents=True)
        (root / "static" / "js" / "mirror.js").write_text(
            'var html = \'<a href="/model/alpha">Alpha</a>\';',
            encoding="utf-8",
        )
        errors = export_web.check_output(root, 2)
        text = "\n".join(errors)
        assert "корневой адрес" in text
        assert "внешний ресурс" in text
        assert "файл не найден" in text
        assert "POST-форма" in text
        assert "остаточный маркер" in text
        assert "mirror.js" in text and "клиентском слое" in text
        assert len(errors) >= 6, errors
    print("2.3 check violations: OK")


def test_export_history_threshold_warning():
    with _temp_storage() as paths:
        count = export_web.HISTORY_WARN_RECORDS + 100
        _write(paths["journal"], _big_journal(count))
        data_cache.clear()

        buffer = io.StringIO()
        with tempfile.TemporaryDirectory(prefix="bench_mirror_big_") as out:
            with redirect_stdout(buffer):
                with _read_only():
                    code = export_web.main(["--out", out])
            assert code == 0, "сборка с большой историей упала"
            printed = buffer.getvalue()
            assert "ПРЕДУПРЕЖДЕНИЕ" in printed and "история" in printed, printed
            assert "Слепок собран" in printed, printed
            history_html = (Path(out) / "history" / "index.html").read_text(
                encoding="utf-8")
            rows = history_html.count('<div data-a="')
            assert rows == count, f"история неполная: {rows} из {count}"
    print("2.3 history threshold warning: OK")


def test_export_profile():
    """Волна 4: слепок профиля — место, последний матч, покрытие, без H2H-контролов."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_profile_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            page = (Path(out) / "model" / "alpha" / "index.html").read_text(
                encoding="utf-8")

            # 5.1: место/тренд и «Последний матч» со ссылкой на вердикт
            assert 'class="profile-rank">Место 1 из 2</span>' in page
            assert "мало игр для тренда" in page
            assert 'id="profile-last-match"' in page
            assert 'href="../../history/?v=1#v-1"' in page

            # Волна 5: точки графика динамики ведут к записям вердиктов
            assert 'class="chart-dot-link"' in page, "точки графика слепка без ссылок"

            # 5.3: кнопка «Показать в истории» ведёт на экспортированную историю
            assert 'href="../../history/?model=alpha"' in page
            assert "Показать в истории" in page

            # 5.2: покрытие по таскам ведёт на экспортированные страницы задач
            assert 'href="../../task/T-001/"' in page

            # 5.3: поиск H2H и сортировка — read-only, они остаются в слепке
            assert "h2h-controls" in page
            assert 'name="h2h_q"' in page
            assert 'method="GET"' in page
            assert "sort-link" in page
            assert "aria-sort" in page
    print("wave4 export profile: OK")


def test_export_captions_toggle():
    """Слепок повторяет переключатель «Отражать атрибуты модели».

    Подписи в статике предрендерены и видны по умолчанию; скрытие ведёт
    клиентский слой по `?captions=hide` — как в живой консоли.
    """
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_captions_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")
            history = (root / "history" / "index.html").read_text(encoding="utf-8")

            # Флажок «Отражать атрибуты модели» есть в панели настроек.
            assert 'name="captions" value="show"' in index, "в слепке нет флажка подписи"
            assert 'name="captions" value="show"' in history, "в слепке истории нет флажка"

            # Подписи предрендерены (данные) и видны по умолчанию.
            assert "Dev · Prov · Harness" in index, "подписи не попали в статику"
            assert 'class="captions-off"' not in index, "подписи скрыты по умолчанию"
            css = (root / "static" / "css" / "console.css").read_text(encoding="utf-8")
            assert "body.captions-off .model-caption" in css, "нет правила гашения подписи"

            # В запечённых ссылках параметра нет: состояние ведёт клиент.
            assert "captions=show" not in index, "в ссылках слепка остался параметр подписей"

            # Клиентский слой знает про параметр и умеет его применять.
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            assert 'input[name="captions"]' in script, "mirror.js не знает про флажок"
            assert 'params.get("captions")' in script, "mirror.js не читает параметр"
            assert "applyCaptions" in script, "mirror.js не применяет состояние подписей"
            assert '!== "hide"' in script, "mirror.js не знает про дефолт «видны»"

            # Остров реестра сохраняет подписи (это данные, а не вид).
            island = _island_of(index, "mirror-models")
            assert island["alpha"]["c"] == "Dev · Prov · Harness", "подпись не сохранена в острове"
    print("export captions toggle: OK")


def _visible_chips(html: str, name: str) -> list[str]:
    """Значения видимых чипов группы (без hidden)."""
    values = []
    pattern = (
        r'<label class="chip"([^>]*)>\s*<input[^>]*name="'
        + re.escape(name) + r'" value="([^"]*)"'
    )
    for match in re.finditer(pattern, html):
        if "hidden" not in match.group(1):
            values.append(match.group(2))
    return values


def test_export_filter_facets():
    """Слепок: чипы архивных значений скрыты, зеркало пересчитывает фасеты."""
    with _temp_storage() as paths, \
            tempfile.TemporaryDirectory(prefix="bench_mirror_facets_") as out:
        _write(paths["models"], FACET_MODELS_YAML)
        data_cache.clear()
        assert export_web.main(["--out", out]) == 0
        root = Path(out)
        index = (root / "index.html").read_text(encoding="utf-8")

        match = re.search(
            r'<label class="chip"[^>]*>\s*<input[^>]*name="developers" '
            r'value="Old"', index,
        )
        assert match and "hidden" in match.group(0), \
            "в слепке не скрыт чип разработчика без активных моделей"

        # Парная проверка: тот же фильтр по умолчанию даёт тот же набор
        # доступных чипов в живой консоли и в собранном слепке.
        server.app.config["TESTING"] = True
        live = server.app.test_client().get("/").get_data(as_text=True)
        for name in ("developers", "providers", "harnesses"):
            assert _visible_chips(index, name) == _visible_chips(live, name), \
                f"фасеты {name} расходятся между консолью и слепком"

        script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
        assert "refreshChipAvailability" in script, \
            "mirror.js не пересчитывает доступность чипов"
        for init_name in ("initRating", "initHistory", "initStats", "initSettings"):
            start = script.find("function " + init_name + "(")
            assert start != -1, f"в mirror.js нет {init_name}"
            end = script.find("\n  function ", start + 1)
            block = script[start:end if end != -1 else len(script)]
            assert "refreshChipAvailability(" in block, \
                f"{init_name} не вызывает пересчёт доступности чипов"
        assert "fetch(" not in script and "XMLHttpRequest" not in script, \
            "зеркало не должно обращаться к серверу"
    print("export filter facets: OK")


def test_export_frozen_fresh_snapshot():
    """Замороженная модель: остров f=1 и подпись; новый снапшот без
    перегенерации индекса подхватывается экспортом без записи файла."""
    evals = {
        "aa_briefcase": 1500, "automation_bench": 50, "gdp_pdf": 50,
        "frontier_code": 50, "terminal_bench": 50, "terminal_bench_science": 50,
        "critpt_hard": 50, "omniscience_accuracy": 50,
        "omniscience_non_hallucination": 50, "hle_diamond": 50,
    }

    def write_snap(path: Path, frozen: bool) -> None:
        entry = {"effort_used": "max", "aa_index": 50, "evaluations": evals}
        if frozen:
            entry.update({
                "frozen": True,
                "last_seen_at": "2026-01-01T00:00:00+00:00",
                "aa_index_version": "5.0.2",
            })
        path.write_text(json.dumps({
            "fetched_at": "2026-01-02T00:00:00+00:00",
            "aa_index_version": "5.0.2",
            "models": {"slug-alpha": entry},
        }), encoding="utf-8")

    with _temp_storage() as paths:
        tmp = paths["tmp"]
        amap = tmp / "aa_map.yaml"
        amap.write_text("models:\n  alpha:\n    aa_slug: slug-alpha\n", encoding="utf-8")
        snap = tmp / "aa_snapshot.json"
        write_snap(snap, frozen=False)
        old_snap, old_map = external_rating.SNAPSHOT_PATH, external_rating.AA_MAP_PATH
        try:
            external_rating.SNAPSHOT_PATH = snap
            external_rating.AA_MAP_PATH = amap
            data_cache.clear()
            with tempfile.TemporaryDirectory(prefix="bench_frozen_") as out:
                with _read_only():
                    assert export_web.main(["--out", out]) == 0
                index = (Path(out) / "index.html").read_text(encoding="utf-8")
                island = _island_of(index, "mirror-models")
                assert island["alpha"]["x"]["f"] == 0, island["alpha"]["x"]
                assert island["alpha"]["x"]["p"] is not None
                assert "ушла из AA" not in index
            assert not paths["index"].exists(), "экспорт не должен писать index.json"

            # Новый снапшот (замороженная запись) без перегенерации индекса
            write_snap(snap, frozen=True)
            with tempfile.TemporaryDirectory(prefix="bench_frozen2_") as out:
                with _read_only():
                    assert export_web.main(["--out", out]) == 0
                root = Path(out)
                index = (root / "index.html").read_text(encoding="utf-8")
                island = _island_of(index, "mirror-models")
                assert island["alpha"]["x"]["f"] == 1, island["alpha"]["x"]
                assert "ушла из AA" in index
                profile = (root / "model" / "alpha" / "index.html").read_text(encoding="utf-8")
                assert "ушла из AA" in profile
                assert "последнее значение от 2026-01-01" in profile
            assert not paths["index"].exists(), "экспорт не должен писать index.json"
        finally:
            external_rating.SNAPSHOT_PATH = old_snap
            external_rating.AA_MAP_PATH = old_map
            data_cache.clear()
    print("export frozen/fresh snapshot: OK")


if __name__ == "__main__":
    test_read_only_two_modes()
    test_read_only_inert_controls()
    test_read_only_no_cache_write()
    test_export_output_and_determinism()
    test_export_links_and_markers()
    test_export_queue_pages()
    test_export_mirror_layer()
    test_export_history_voided()
    test_export_task_pages()
    test_export_stats_analytics()
    test_export_profile()
    test_export_captions_toggle()
    test_export_filter_facets()
    test_check_output_violations()
    test_export_history_threshold_warning()
    test_export_frozen_fresh_snapshot()
    print("\nALL EXPORT TESTS PASSED")
