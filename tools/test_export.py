#!/usr/bin/env python3
"""
test_export.py — статический слепок витрины: read-only режим и команда экспорта.

Проверяет:
  * 1.1 — в обычном рендере ссылки в каталог нет, в read-only она над
    брендом в шапке (плашки зеркала нет нигде, футер без «локальной
    консоли» и без фраз про копию и слепок, favicon по маркеру).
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
import provider_offers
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
    with tempfile.TemporaryDirectory(prefix="bench_export_") as tmp_str:
        tmp = Path(tmp_str)
        paths = {
            "tmp": tmp,
            "models": tmp / "models.yaml",
            "index": tmp / "index.json",
            "snapshot": tmp / "aa_snapshot.json",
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
            "elo.MODELS_PATH": elo.MODELS_PATH,
            "elo.INDEX_PATH": elo.INDEX_PATH,
            "server.INDEX_PATH": server.INDEX_PATH,
            "provider_offers.SNAPSHOT_PATH": provider_offers.SNAPSHOT_PATH,
            "provider_offers.HISTORY_PATH": provider_offers.HISTORY_PATH,
            "provider_offers.GATEWAY_REGISTRY_PATH": provider_offers.GATEWAY_REGISTRY_PATH,
            "provider_offers.SUBSCRIPTIONS_PATH": provider_offers.SUBSCRIPTIONS_PATH,
        }
        _er.SNAPSHOT_PATH = paths["snapshot"]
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
            elo.MODELS_PATH = saved["elo.MODELS_PATH"]
            elo.INDEX_PATH = saved["elo.INDEX_PATH"]
            server.INDEX_PATH = saved["server.INDEX_PATH"]
            provider_offers.SNAPSHOT_PATH = saved["provider_offers.SNAPSHOT_PATH"]
            provider_offers.HISTORY_PATH = saved["provider_offers.HISTORY_PATH"]
            provider_offers.GATEWAY_REGISTRY_PATH = saved["provider_offers.GATEWAY_REGISTRY_PATH"]
            provider_offers.SUBSCRIPTIONS_PATH = saved["provider_offers.SUBSCRIPTIONS_PATH"]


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

        # Обычная локальная консоль: ссылки в каталог и плашки нет
        html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" not in html, "плашка не должна появляться в локальной консоли"
        assert "brand-portal" not in html, "мини-бренд портала не должен появляться в локальной консоли"
        assert "brand-portal-mark" not in html, "логотип портала не должен появляться в локальной консоли"
        assert "локальная консоль" in html, "пропал футер локальной консоли"
        assert "__catalog__" not in html, "маркер каталога просочился в обычный рендер"

        # Read-only слепок: ссылка в каталог над брендом, без плашки,
        # favicon, подвал с версией и сборкой без фраз про копию и слепок
        with _read_only():
            html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" not in html, "плашка зеркала должна быть убрана из слепка"
        assert "brand-portal" in html, "в read-only нет мини-бренда портала над брендом"
        assert "brand-portal-mark" in html, "в read-only нет логотипа портала"
        assert 'href="__catalog__"' in html, "нет ссылки в каталог по маркеру"
        assert 'src="__catalog__static/img/logo.png"' in html, \
            "логотип портала не берётся каноническим файлом витрины"
        assert '<span class="brand-portal-text">AppMarket</span>' in html, \
            "нет подписи AppMarket у мини-бренда портала"
        assert "Мои приложения" not in html, "старая подпись ссылки в каталог осталась"
        portal_link = re.search(r'<a class="brand-portal"[^>]*>(.*?)</a>', html, re.S)
        assert portal_link and "<img" in portal_link.group(1) \
            and "<svg" not in portal_link.group(1), \
            "в ссылке портала должен быть логотип, а не стрелка назад"
        assert html.index("brand-portal") < html.index('class="brand"'), \
            "мини-бренд портала должен стоять над брендом в шапке"
        assert '__root__icon.png' in html, "нет favicon по маркеру __root__"
        assert "локальная консоль" not in html, "футер read-only упоминает локальную консоль"
        assert "данные на момент сборки слепка" not in html, \
            "подвал read-only упоминает данные на момент сборки слепка"
        assert "footer-version" in html, "в подвале слепка нет версии приложения"
        assert "footer-build" in html, "в подвале слепка нет сборки"

        # Возврат к обычному режиму: ссылки в каталог нет
        html = client.get("/").get_data(as_text=True)
        assert "mirror-banner" not in html, "плашка появилась в локальной консоли"
        assert "brand-portal" not in html, "флаг read-only не вернулся в исходное состояние"
        assert "__catalog__" not in html, "маркер каталога остался после возврата режима"
    print("1.1 read-only two modes: OK")


def test_read_only_inert_controls():
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        # Обычный режим: записи в UI больше нет вовсе — ни формы вердикта,
        # ни редактирования, ни настроек.
        home = client.get("/").get_data(as_text=True)
        assert 'id="verdictForm"' not in home, "формы вердикта на главной больше нет"
        assert "this.form.submit()" in home, "поиск обычной консоли потерял автоприменение"
        assert 'href="/settings"' not in home, "ссылки на настройки в шапке нет"
        model_html = client.get("/model/alpha").get_data(as_text=True)
        assert 'href="/edit/alpha"' not in model_html, "редактирования модели больше нет"
        assert client.get("/settings").status_code == 404

        # Слепок: POST-форм и write-адресов нет на обеих страницах.
        with _read_only():
            home = client.get("/").get_data(as_text=True)
            model_html = client.get("/model/alpha").get_data(as_text=True)

        for name, page in (("главная", home), ("модель", model_html)):
            assert "method=" + '"POST"' not in page, f"{name}: осталась POST-форма"
            for ref in ('href="/edit', 'href="/add', 'action="/verdict"',
                        'action="/answer_flags"', 'action="/lookups',
                        'action="/task/'):
                assert ref not in page, f"{name}: остался write-адрес {ref}"

        assert 'id="verdictForm"' not in home, "формы вердикта нет и в слепке"
    print("1.2 read-only inert controls: OK")


def test_read_only_no_cache_write():
    with _temp_storage() as paths:
        # Заведомо устаревший кэш: внешний дайджест не совпадает
        _write(paths["index"], json.dumps({"external_digest": "stale"}))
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
            assert idx.get("external_digest") != "stale", (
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
                "index.html",
                "model/alpha/index.html",
                "model/gamma/index.html",
                "changelog/index.html",
                "static/css/console.css",
                "static/js/theme.js", "static/js/client-prefs.js", "static/js/mirror.js",
                "static/js/filter-panel.js", "icon.png",
            ):
                assert expected in files_a, f"нет файла вывода: {expected}"
            assert "settings/index.html" not in files_a, "страницы настроек в слепке быть не должно"
            assert "history/index.html" not in files_a, "страница истории в слепке есть"
            assert "task/T-001/index.html" not in files_a, "страница задачи в слепке есть"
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
            assert "prev-tick" not in html and "prev-legend" not in html and "prev-caption" not in html
            model = (Path(out) / "model" / "alpha" / "index.html").read_text(encoding="utf-8")
            assert "prev-tick" not in model and "prev-legend" not in model
            assert 'src="../../static/js/theme.js"' in model
            assert 'data-mirror-root="../../"' in model, \
                "страница модели без корня слепка для клиентских ссылок"
            # Логотип портала: канонический файл витрины по глубине каталога
            assert 'src="../../../static/img/logo.png"' in html, \
                "логотип портала на главной не учёл --catalog-depth"
            assert 'src="../../../../../static/img/logo.png"' in model, \
                "логотип портала на странице модели не учёл глубину файла"
            # Кнопка «назад»: скрипт на всех страницах, пилюля только на вложенных
            assert 'src="static/js/brand-back.js"' in html, "нет brand-back.js на главной слепка"
            assert 'src="../../static/js/brand-back.js"' in model, \
                "нет brand-back.js на странице модели слепка"
            assert "data-brand-back" not in html, "пилюля «назад» на главной слепка лишняя"
            assert "data-brand-back" in model, "на странице модели слепка нет пилюли «назад»"

            # Скрипт раскрывающихся блоков есть на всех уровнях слепка
            for name, page, src in (
                ("главной", html, "static/js/filter-panel.js"),
                ("модели", model, "../../static/js/filter-panel.js"),
            ):
                assert f'src="{src}"' in page, f"слепок {name}: нет filter-panel.js"

            # Версия и сборка запечены в подвал слепка (та же строка shell)
            version = server.app_version()
            build = server.app_build_time()
            build_mark = f'<span class="footer-build" title="Дата и время сборки">сборка {build}</span>'
            for name, page, version_mark in (
                ("главной", html, f'<a class="footer-version" href="changelog/#{version}" title="Версия консоли: список изменений">{version}</a>'),
                ("модели", model, f'<a class="footer-version" href="../../changelog/#{version}" title="Версия консоли: список изменений">{version}</a>'),
            ):
                assert version_mark in page, f"слепок {name} без ссылки на список изменений в подвале"
            for name, page in (("главной", html), ("модели", model)):
                assert build_mark in page, f"слепок {name} без сборки в подвале"

            changelog = (Path(out) / "changelog" / "index.html").read_text(encoding="utf-8")
            assert f'id="{version}"' in changelog, "слепок: нет секции текущей версии на странице изменений"
            assert "бейджем «новое» в течение недели" in changelog, "слепок: нет пользовательского пункта v1.0.8"
            assert "NEW_MODEL_DAYS" not in changelog, "слепок: инженерная деталь попала на страницу изменений"
            assert 'href="https://github.com/dziominpavel/Benchmark/releases"' in changelog, "слепок: страница изменений без ссылки на релизы GitHub"

            # Волна 3: read-only фильтры, сортировка и клиентский экспорт
            # остаются, live-only элементы — нет
            assert 'name="q"' in html and "filter-search" in html
            assert "data-search=" in html
            assert "export-links" in html and 'data-export="rating"' in html
            assert "/export/rating" not in html
            assert "sort-link" in html
            for marker in ("data-combobox", "combobox.js"):
                assert marker not in html, f"слепок главной: live-only {marker}"
            assert 'name="h2h_q"' not in model, "слепок модели: поиска соперника больше нет"
            assert "data-h2h-empty" not in model
            assert "sort-link" not in model and "aria-sort" not in model

            # Живой поиск: скрипт не подключён, live-разметки нет,
            # но сами поля поиска и data-search в слепке остаются.
            for name, page in (("главной", html), ("модели", model)):
                assert "live-search.js" not in page, f"слепок {name}: подключён live-search.js"
                for marker in ("data-live-search", "data-live-input",
                               "data-live-count", "data-live-empty",
                               "data-live-reset", "data-live-link"):
                    assert marker not in page, f"слепок {name}: live-only {marker}"
            assert "data-search=" in html
            assert "data-search=" not in model, "data-search модели был только у строк H2H"

            # Клиентский слой ищет те же поля локально, без сервера
            mirror_js = (Path(out) / "static" / "js" / "mirror.js").read_text(
                encoding="utf-8")
            for marker in ('input[name="q"]', "dataset.search"):
                assert marker in mirror_js, f"mirror.js: нет поиска {marker}"
    print("2.2 links and markers: OK")


def _island_of(html: str, island_id: str) -> dict:
    """Разбирает JSON-остров зеркала по id."""
    match = re.search(
        r'<script type="application/json" id="' + island_id + r'">(.*?)</script>',
        html, re.S)
    assert match, f"нет острова {island_id}"
    return json.loads(match.group(1))


def test_export_mirror_layer():
    """3.1–3.3: остров данных, скрипт зеркала, снятые onchange.

    Обычный рендер (без экспорта) автоприменение поиска сохраняет — его
    снимает именно postprocess слепка, чью работу исполняет mirror.js.
    Страницы настроек и шаблонов архива в слепке больше нет.
    """
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_layer_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")

            # Скрипт зеркала подключён относительной ссылкой, файл в сборке
            assert 'src="static/js/mirror.js"' in index
            method_page = root / "methodology" / "index.html"
            assert method_page.exists(), "нет страницы методики в слепке"
            method_html = method_page.read_text(encoding="utf-8")
            assert "FrontierCode-AA 2.0" in method_html, "нет бенчмарков на странице методики"
            assert "Деловые задачи" in method_html, "нет категорий на странице методики"
            assert 'href="methodology/"' in index, "ссылка на методику не относительная"
            # Ссылки блока на разделы бенчмарков сохраняются в слепке как
            # относительные с фрагментами; сами якоря разделов — на месте.
            # Хвостовых ссылок на #method-stack/#method-excluded/#method-price
            # с главной больше нет: разделы методики остаются на своей странице.
            for key in external_rating.BENCHMARK_META:
                assert f'href="methodology/#bench-{key}"' in index, (
                    f"ссылка на #bench-{key} потеряна или не относительная в слепке"
                )
                assert f'id="bench-{key}"' in method_html, (
                    f"якорь #bench-{key} потерян в слепке методики"
                )
            for anchor in ("method-stack", "method-excluded", "method-price"):
                assert f'id="{anchor}"' in method_html, (
                    f"якорь #{anchor} потерян в слепке методики"
                )
                assert f'href="methodology/#{anchor}"' not in index, (
                    f"хвостовая ссылка на #{anchor} осталась на главной слепка"
                )
            assert not (root / "settings" / "index.html").exists()
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            assert "dataset.modelId" in script, "mirror.js: id из data-атрибута строки"
            assert "mirror-archived-rows" not in script, (
                "mirror.js: шаблон архива должен быть удалён")
            # Клиентский слой строит ссылки моделей от корня слепка, а не от
            # корня домена: на витрине «/model/…» уводит за пределы слепка.
            assert 'href="/model/' not in script, "mirror.js: корневая ссылка модели"
            assert 'data-mirror-root=""' in index, "главная без корня слепка"

            # Навигационный onchange поиска снят postprocess-ом слепка
            assert "this.form.submit()" not in index, "главная: остался onchange поиска"

            # Остров реестра: полный состав, без статусов и фасетных ключей
            island = _island_of(index, "mirror-models")
            assert set(island) == {"alpha", "beta", "gamma"}
            for gone_key in ("s", "d", "p", "h", "c"):
                assert gone_key not in island["alpha"], f"остров: лишний ключ {gone_key}"

            # Оценённые строки имеют места; прочерков в рангах нет
            assert '<span class="rank-num">—</span>' not in index
            assert '<template id="mirror-archived-rows">' not in index
    print("3.x mirror data layer: OK")


def test_check_output_violations():
    with tempfile.TemporaryDirectory(prefix="bench_mirror_bad_") as out:
        root = Path(out)
        (root / "bad.html").write_text(
            '<a href="/root">1</a>'
            '<a href="https://example.com/x">2</a>'
            '<a href="missing.html">3</a>'
            '<form method="POST" action="/x"></form>'
            '<img src="../../static/img/logo.png">'
            '<img src="../../evil.png">'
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
        assert "evil.png" in text and "вне слепка" in text, \
            "чужой адрес за пределы слепка должен оставаться ошибкой"
        assert "logo.png" not in text, \
            "канонический логотип портала по адресу каталога должен проходить проверку"
        assert len(errors) >= 6, errors
    print("2.3 check violations: OK")


def test_export_profile():
    """Слепок профиля V2: метаданные есть, ELO-разделов и H2H-контролов нет."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_profile_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            page = (Path(out) / "model" / "alpha" / "index.html").read_text(
                encoding="utf-8")

            assert 'class="profile-rank"' not in page
            assert "мало игр для тренда" not in page
            assert 'id="profile-last-match"' not in page
            assert 'class="chart-dot-link"' not in page, "графика ELO в слепке нет"
            assert "Показать в истории" not in page
            assert "h2h-controls" not in page
            assert 'name="h2h_q"' not in page
            assert "sort-link" not in page
            assert "aria-sort" not in page
            assert 'id="model-meta"' in page, "метаданные в слепке профиля сохраняются"
    print("wave4 export profile: OK")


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
            "models": {"alpha": entry},
        }), encoding="utf-8")

    with _temp_storage() as paths:
        tmp = paths["tmp"]
        snap = paths["snapshot"]
        write_snap(snap, frozen=False)
        data_cache.clear()
        with tempfile.TemporaryDirectory(prefix="bench_frozen_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            index = (Path(out) / "index.html").read_text(encoding="utf-8")
            island = _island_of(index, "mirror-models")
            assert island["alpha"]["x"]["f"] == 0, island["alpha"]["x"]
            assert island["alpha"]["x"]["p"] is not None
            assert "больше не оценивается" not in index
            assert "frozen-row" not in index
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
            assert "Больше не оценивается" in index
            assert "frozen-row" in index
            assert 'data-rank="1"' in index, "место замороженной модели остаётся числовым"
            profile = (root / "model" / "alpha" / "index.html").read_text(encoding="utf-8")
            assert "Больше не оценивается" in profile
            assert "последнее значение от 1 янв 2026" in profile
        assert not paths["index"].exists(), "экспорт не должен писать index.json"
    print("export frozen/fresh snapshot: OK")


def test_export_compare_icon():
    """Слепок: контрол эталона — призрачная иконка весов в колонке действий
    после «Цены» (change quiet-row-actions), та же разметка, что на живой
    консоли: svg, data-tip равен aria-label, нет title, текста кнопки,
    подписи и подсказки над таблицей."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_compare_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            html = (Path(out) / "index.html").read_text(encoding="utf-8")

            buttons = re.findall(
                r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*>', html
            )
            assert buttons, "слепок: кнопок сравнения в строках нет"

            assert re.search(r'class="model-head">\s*<button', html) is None, (
                "слепок: кнопка осталась внутри model-head перед названием"
            )
            for m_btn in re.finditer(
                r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*data-compare=',
                html,
            ):
                window = html[max(0, m_btn.start() - 900):m_btn.start()]
                actions_pos = window.rfind('class="row-actions"')
                assert actions_pos != -1, "слепок: кнопка не в ячейке действий"
                assert "</td>" not in window[actions_pos:], (
                    "слепок: кнопка не внутри ячейки действий"
                )
                price_pos = window.rfind(">$" + "/task</span>")
                assert price_pos != -1 and price_pos < actions_pos, (
                    "слепок: ячейка действий не идёт после ячейки цены"
                )

            for btn in buttons:
                m_label = re.search(r'aria-label="([^"]*)"', btn)
                m_tip = re.search(r'data-tip="([^"]*)"', btn)
                assert m_label and m_tip, f"слепок: нет aria-label/data-tip: {btn[:200]}"
                assert "title=" not in btn, "слепок: на кнопке остался нативный title"
                assert m_tip.group(1) == m_label.group(1), "слепок: data-tip не равен aria-label"
                assert m_label.group(1).startswith("Сравнивать остальные модели с "), m_label.group(1)

            icons = re.findall(
                r'<button type="button" class="[^"]*compare-btn[^"]*"[^>]*>\s*<svg[^>]*aria-hidden="true"',
                html,
            )
            assert len(icons) == len(buttons), "слепок: не в каждой кнопке svg-иконка"

            assert ">Сравнить</button>" not in html, "слепок: текст «Сравнить» остался"
            assert "compare-hint" not in html, "слепок: подсказка над таблицей осталась"
            assert "compare-ref-label" not in html, "слепок: подпись «Эталон» осталась"
            assert "compare-check" not in html, "слепок: галочка compare-check осталась"
            assert ("$/task" + " AA") not in html, "слепок: на доске остался «$/task AA»"
            assert ("Цена за задачу" + " AA") not in html, "слепок: в настройках осталась подпись AA"
            assert html.count("num-col") == 6, "слепок: num-col у шести заголовков"
            exported_css = (Path(out) / "static" / "css" / "console.css").read_text(encoding="utf-8")
            assert ".num-cell, .personal-cell, .num-col { text-align: right; }" in exported_css, (
                "слепок: заголовки числовых колонок не выровнены вправо"
            )
    print("export compare icon: OK")


def test_export_compare_page():
    """Слепок: страница сравнения — файл compare/index.html с JSON-островом
    подоценок, ассет compare.js скопирован и проходит проверку корневых
    адресов, вход со страницы модели переписан в относительный адрес,
    плашка эталона на доске слепка содержит выбор второй модели."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_cmp_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            page = root / "compare" / "index.html"
            assert page.exists(), "в слепке нет compare/index.html"
            html = page.read_text(encoding="utf-8")
            assert 'id="compare-models"' in html, "нет острова сравнения в слепке"
            assert "_root_" not in html and "__root__" not in html
            assert (root / "static" / "js" / "compare.js").exists(), (
                "compare.js не скопирован в слепок"
            )
            assert "static/js/compare.js" in html or "compare.js" in html
            mirror_js = (root / "static" / "js" / "compare.js").read_text(
                encoding="utf-8"
            )
            assert "colspan" not in mirror_js, (
                "colspan в compare.js слепка сдвигает категории и итог вправо"
            )

            island = json.loads(
                re.search(r'id="compare-models">(.*?)</script>', html, re.S).group(1)
            )
            assert island["models"], "остров сравнения в слепке пуст"
            assert len(island["bench"]) == 8
            assert any(b["k"] == "arena_webdev" and b["w"] == 5 for b in island["bench"]), (
                "остров сравнения без бенчмарка Arena"
            )

            first_id = island["order"][0]
            model_html = (
                root / "model" / first_id / "index.html"
            ).read_text(encoding="utf-8")
            assert 'action="/compare"' not in model_html, (
                "форма входа в сравнение осталась корневой в слепке"
            )
            assert "compare/" in model_html, (
                "форма входа не переписана на относительный адрес сравнения"
            )

            index_html = (root / "index.html").read_text(encoding="utf-8")
            assert "data-compare-second" in index_html, (
                "в слепке нет выбора второй модели в плашке эталона"
            )
    print("export compare page: OK")


def test_export_price_column_and_island():
    """Цена в зеркале: колонка, остров pr, мета-ключи, сборка без снапшота."""
    with _temp_storage() as paths:
        snap = json.loads(_snapshot_fixture())
        snap["models"]["alpha"]["pricing"] = {
            "input": 2.0, "output": 10.0, "cache_discount": 95,
            "cost_per_task": 12.25}
        snap["models"]["alpha"]["progress_index"] = 320.4
        snap["models"]["alpha"]["progress_index_version"] = "1"
        snap["models"]["gamma"] = {
            "effort_used": None, "aa_index": None, "evaluations": {},
            "progress_index": 286.5, "progress_index_version": "1"}
        _write(paths["snapshot"], json.dumps(snap, ensure_ascii=False))
        data_cache.clear()
        with tempfile.TemporaryDirectory(prefix="bench_mirror_price_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")
            assert 'data-sort-col="price"' in index
            assert 'data-sort-col="progress"' not in index, "колонка Progress осталась в зеркале"
            assert 'data-progress=' not in index, "значение Progress осталось в зеркале"
            assert 'data-model-id="gamma"' in index, "Progress-only строка в зеркале"
            assert index.index('data-model-id="alpha"') < index.index('data-model-id="gamma"')
            assert "$1.47" in index
            island = _island_of(index, "mirror-models")
            assert abs(island["alpha"]["x"]["pr"] - 1.47) < 1e-9
            assert island["beta"]["x"]["pr"] is None
            assert island["gamma"]["x"]["pr"] is None
            assert island["alpha"]["x"]["tp"] == 12.25
            assert island["beta"]["x"]["tp"] is None
            assert "pg" not in island["alpha"]["x"], "Progress остался в острове моделей"
            assert "pg" not in island["gamma"]["x"]
            assert island["gamma"]["x"]["p"] is None
            assert island["gamma"]["x"]["df"] == 0
            meta = _island_of(index, "mirror-meta")
            assert meta["ext_keys"]["price"] == "pr"
            assert meta["ext_keys"]["taskprice"] == "tp"
            assert "progress" not in meta["ext_keys"], "Progress остался в мета-ключах"
            assert "progress" not in meta["sort_defaults"], "сортировка Progress осталась в мете"
            assert meta["ext_keys"]["personal"] == "p"
            assert meta["sort_defaults"]["price"] == "asc"
            assert meta["sort_defaults"]["taskprice"] == "asc"
            assert meta["sort_defaults"]["personal"] == "desc"
            assert meta["fetched_at"] and meta["aa_index_version"] == "5.0.2"
            assert "personal_index_version" not in meta
            assert "weights_fingerprint" not in meta
            fixed_island = _island_of(
                export_web.build_models_island(
                    {
                        "models": {"alpha": {"name": "Alpha"}},
                        "external": {
                            "models": {
                                "alpha": {
                                    "personal": 42.5,
                                    "categories": {},
                                    "price": None,
                                    "frozen": True,
                                    "personal_fixed": True,
                                    "display_fixed": True,
                                    "briefcase_out_of_range": False,
                                    "last_seen_at": None,
                                    "aa_index_version": "5.0.2",
                                }
                            }
                        },
                    },
                    "mirror-models",
                ),
                "mirror-models",
            )
            assert fixed_island["alpha"]["x"]["fx"] == 1
            assert fixed_island["alpha"]["x"]["df"] == 1
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            assert 'price: "asc"' in script, "mirror.js: фолбэк сортировки по цене"
            assert 'price: "pr"' in script, "mirror.js: фолбэк ключа цены"

        # Без снапшота сборка успешна: rated-пул пуст, остров несёт pr=null
        Path(paths["snapshot"]).unlink()
        data_cache.clear()
        with tempfile.TemporaryDirectory(prefix="bench_mirror_price_none_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            index = (Path(out) / "index.html").read_text(encoding="utf-8")
            island = _island_of(index, "mirror-models")
            assert island["alpha"]["x"]["pr"] is None
            assert island["beta"]["x"]["pr"] is None
            meta = _island_of(index, "mirror-meta")
            assert meta["ext_keys"]["price"] == "pr"
    print("export price column and island: OK")


def test_export_aa_charts_mirror():
    """AA-диаграммы в зеркале: столбцы и scatter, ленты нет, JS/CSS на месте."""
    with _temp_storage() as paths:
        snap = json.loads(_snapshot_fixture())
        snap["models"]["alpha"]["pricing"] = {
            "input": 2.0, "output": 10.0, "cache_discount": 95}
        snap["models"]["beta"]["pricing"] = {
            "input": 0.3, "output": 1.2, "cache_discount": 98}
        _write(paths["snapshot"], json.dumps(snap, ensure_ascii=False))
        data_cache.clear()
        with tempfile.TemporaryDirectory(prefix="bench_mirror_charts_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")
            assert "data-strip-figure" not in index, "зеркало: лента осталась"
            assert 'data-chart-set="personal"' in index
            assert 'data-chart-metric="coding"' in index
            assert 'class="aa-bar' in index
            assert "data-scatter-figure" in index, "зеркало: scatter с ценами есть"
            assert 'data-finish-id="alpha"' in index
            assert 'class="scatter-quadrant"' in index
            assert 'data-scatter-tip' in index, "зеркало: тултип scatter есть"
            assert 'class="scatter-label"' not in index, "зеркало: подписей точек нет"
            js = (root / "static" / "js" / "finish.js").read_text(encoding="utf-8")
            assert "initCharts" in js and "data-chart-metric" in js
            assert "showTip" in js and "data-scatter-tip" in js
            assert '"wheel"' in js and "pointerdown" in js, "навигация scatter в JS слепка есть"
            assert "dataset.frontier" in js, "Pareto-бейдж в JS слепка есть"
            assert "toFixed(3)" in js, "субцентовые цены scatter — три знака, без клампа вверх"
            assert "Math.max(v, 0.01)" not in js, "клампа цен вверх до $0.01 больше нет"
            assert "моделей с ценой за задачу" in js, "подпись task-оси называет свою выборку"
            assert "p.price !== null && p.price > 0" in js, "blended-ось фильтрует по своей цене независимо"
            assert "data-scatter-controls" in index and "data-scatter-hint" in index
            assert "data-scatter-favorite-legend" in index, "зеркало: пункт легенды избранного есть"
            assert "В избранном" in index
            assert "BenchmarkPrefs" in js and "onChange" in js, "зеркало: scatter подписан на prefs"
            assert "prefsHidden" in js and "is-favorite-point" in js
            assert 'setAttribute("r"' in js, "зеркало: избранная точка меняет радиус"
            assert "aa-tip-favorite" in js
            assert "Ctrl/Cmd + колесо или щипок — масштаб" in index, "зеркало: подсказка называет модификатор зума колесом"
            assert "ctrlKey" in js and "metaKey" in js, "зеркало: зум колесом только с модификатором"
            assert 'scatter-median-v' in index and "data-price-value" in index
            assert "initStrip" not in js, "зеркало: старый initStrip остался"
            css = (root / "static" / "css" / "console.css").read_text(encoding="utf-8")
            assert "--lab-anthropic" in css and "--lab-openai" in css
            assert "--chart-favorite" in css and "is-favorite-point" in css and "swatch-favorite" in css
            assert "finish-strip" not in css, "зеркало: CSS ленты остался"
    print("export aa charts mirror: OK")


def test_board_pagination_mirror():
    """Пагинация доски в зеркале: виджет в слепке, все строки пула
    в разметке, остров полон, клиентский слой режет страницы."""
    with _temp_storage() as paths:
        models_yaml, snapshot_text = _many_models_fixture(120)
        _write(paths["models"], models_yaml)
        _write(paths["snapshot"], snapshot_text)
        data_cache.clear()
        with tempfile.TemporaryDirectory(prefix="bench_mirror_pagination_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")
            row_ids = re.findall(r'data-model-id="([^"]+)"', index)
            assert len(row_ids) == 120, len(row_ids)
            assert "data-board-pagination" in index
            assert 'aria-current="page">1<' in index
            assert 'data-board-page="2"' in index
            assert "page=2" in index
            island = _island_of(index, "mirror-models")
            assert len(island) == 120, len(island)
            script = (root / "static" / "js" / "mirror.js").read_text(encoding="utf-8")
            assert "BOARD_PAGE_SIZE = 50" in script, "mirror.js: размер страницы доски"
            assert "data-board-page-link" in script, "mirror.js: ссылки виджета"
            assert "boardPage" in script, "mirror.js: состояние страницы"
    print("export board pagination mirror: OK")


def test_export_mobile_rating_card_grid():
    """Мобильная карточка строки в зеркале (change
    fix-mobile-leaderboard-grid): экспортированный CSS несёт те же
    правила, что и живая консоль."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_mirror_mobile_grid_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            css = (Path(out) / "static" / "css" / "console.css").read_text(
                encoding="utf-8")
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
    print("export mobile rating card grid: OK")


def test_client_settings_mirror():
    """Локальные клиентские настройки слепка (change client-settings):
    модуль префов в слепке и в проверяемых ассетах, кнопка скрытия и
    панель настроек только в слепке (в живой консоли их нет), маркеры
    фильтра скрытых в клиентском слое, навигация «Главная»."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()

        live = client.get("/").get_data(as_text=True)
        assert 'aria-current="page">Главная</a>' in live, \
            "живая консоль: навигация не «Главная»"
        assert "data-settings-toggle" not in live
        assert "data-hide-model=" not in live
        assert "data-favorite=" not in live
        assert "data-hide-toast" not in live
        assert "client-prefs.js" not in live
        live_model = client.get("/model/alpha").get_data(as_text=True)
        assert ">Главная</a>" in live_model, "крошки живой консоли не «Главная»"

        with tempfile.TemporaryDirectory(prefix="bench_mirror_prefs_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            index = (root / "index.html").read_text(encoding="utf-8")

            assert 'src="static/js/client-prefs.js"' in index
            assert index.index("client-prefs.js") < index.index("static/js/mirror.js"), \
                "слепок: client-prefs.js должен грузиться раньше mirror.js"
            assert 'aria-current="page">Главная</a>' in index
            assert "data-settings-toggle" in index
            assert 'id="client-settings-panel"' in index
            assert index.count("data-settings-toggle") == 1, \
                "кнопка настроек слепка одна (change settings-toggle-in-header)"
            header_end = index.index("</header>")
            assert index.index(">Провайдеры</a>") < \
                index.index("data-settings-toggle") < \
                index.index('id="theme-toggle"') < header_end, \
                "кнопка настроек — в персональном кластере шапки у кнопки темы"
            assert index.index('id="client-settings-panel"') < header_end, \
                "панель настроек — внутри шапки слепка"
            assert "header-settings-icon" in index, \
                "кнопка настроек с иконкой-шестерёнкой в шапке слепка"
            assert "data-show-all-hidden" in index
            assert "data-reset-prefs" in index
            assert "data-hide-toast" in index
            assert "data-hide-toast-undo" in index

            row_ids = re.findall(r'data-model-id="([^"]+)"', index)
            hide_ids = re.findall(r'data-hide-model="([^"]+)"', index)
            assert row_ids, "слепок: строк рейтинга нет"
            assert len(hide_ids) == len(row_ids), \
                "слепок: кнопка скрытия не в каждой строке доски"
            assert set(hide_ids) == set(row_ids)

            fav_ids = re.findall(r'data-favorite="([^"]+)"', index)
            assert len(fav_ids) == len(row_ids), \
                "слепок: звезда избранного не в каждой строке доски"
            assert set(fav_ids) == set(row_ids)

            model_page = (root / "model" / "alpha" / "index.html").read_text(
                encoding="utf-8")
            assert ">Главная</a>" in model_page, "крошки слепка не «Главная»"
            assert "data-settings-toggle" not in model_page, \
                "кнопки настроек нет на странице модели слепка"
            offers_page = (root / "offers" / "index.html").read_text(
                encoding="utf-8")
            assert "data-settings-toggle" in offers_page, \
                "кнопка настроек есть на странице предложений слепка (ревью)"
            for section_page in ("providers", "routers"):
                section_html = (root / section_page / "index.html").read_text(
                    encoding="utf-8")
                assert "data-settings-toggle" in section_html, \
                    f"кнопка настроек есть на странице {section_page} слепка (ревью)"
            assert "../../static/js/client-prefs.js" in model_page

            assert "static/js/client-prefs.js" in export_web._MIRROR_ASSETS
            prefs_js = (root / "static" / "js" / "client-prefs.js").read_text(
                encoding="utf-8")
            assert "benchmark:prefs:v1" in prefs_js, \
                "client-prefs.js: нет стабильного ключа хранилища"
            assert "BenchmarkPrefs" in prefs_js
            for marker in ("getFavorites", "setFavorites", "toggleFavorites", "LIST_KEYS",
                           "getDisplay", "setDisplay", "show_price_1m",
                           "show_price_task", "scatter_axis"):
                assert marker in prefs_js, f"client-prefs.js: нет маркера {marker}"
            assert "prefs.favorites = load().favorites.slice()" in prefs_js, \
                "сброс настроек сохраняет избранное (client-prefs.reset)"

            script = (root / "static" / "js" / "mirror.js").read_text(
                encoding="utf-8")
            for marker in ("hiddenIds", "data-hide-model", "data-restore-model",
                           "data-settings-toggle", "renderHiddenPanel",
                           "BenchmarkPrefs", "favoriteIds", "data-favorite",
                           "is-favorite", "applyFavoriteStates",
                           "showHideToast", "data-hide-toast-undo",
                           "data-price-col-toggle", "applyPriceVisibility",
                           "saveDisplay", "showPrice1m", "showPriceTask"):
                assert marker in script, f"mirror.js: нет маркера {marker}"
            assert "favoriteIds.clear()" not in script, \
                "сброс в mirror.js не очищает локальный список избранного"

            css = (root / "static" / "css" / "console.css").read_text(
                encoding="utf-8")
            assert ".hide-model-btn" in css and ".client-settings-panel" in css
            assert ".header-settings" in css and ".header-settings-btn" in css, \
                "стили кнопки/панели настроек в шапке слепка (settings-toggle-in-header)"
            assert "tr.is-favorite .edit-link" in css, \
                "зеркало: нет жирного имени избранной модели"
            assert re.search(
                r"tr\.is-favorite td[^{]*\{[^}]*color-mix\(in srgb, var\(--accent\)",
                css), "зеркало: нет акцентной заливки строки избранного"
            assert "tr.frozen-row.is-favorite td.personal-cell" in css, \
                "зеркало: замороженная избранная строка теряет заливку personal-cell"
            assert "tr.is-favorite:hover td" in css \
                and "tr.is-favorite:focus-within td" in css \
                and "tr.is-favorite.is-strip-active td" in css, \
                "зеркало: hover/focus перекрывает заливку избранной строки"
            assert ".rating-card tbody tr.is-favorite { background:" in css, \
                "зеркало: нет заливки мобильной карточки избранного"
            assert ".rating-card tbody tr.is-favorite td," in css \
                and "tr.frozen-row.is-favorite td.personal-cell { background: transparent; }" in css, \
                "зеркало: ячейки мобильной карточки избранного двоят заливку"
            assert ".row-action-btn" in css and "attr(data-tip)" in css, \
                "зеркало: нет призрачных действий строки и подсказок"
            assert ".hide-toast" in css and ".hide-toast[hidden]" in css, \
                "зеркало: нет стилей тоста скрытия"
            assert '[data-show-price-task="0"] [data-col="pricetask"]' in css, \
                "зеркало: нет правила скрытия колонки цены за задачу"
            assert 'td.num-cell:nth-child(8)' in css, \
                "зеркало: нет мобильного размещения второй цены"
    print("client settings mirror: OK")


def test_new_model_badge():
    # Хелпер новизны: окно 7 дней от даты снимка (delta 0..6 — новое).
    fetched = "2026-12-11T05:42:00+00:00"
    assert server.NEW_MODEL_DAYS == 7, "окно новизны — неделя"
    assert server._is_new_model("2026-12-11", fetched), "день снимка — новое"
    assert server._is_new_model("2026-12-10", fetched), "день до снимка — новое"
    assert server._is_new_model("2026-12-05", fetched), "шесть дней до снимка — новое (граница окна)"
    assert not server._is_new_model("2026-12-04", fetched), "семь дней до снимка — вне окна 7"
    assert not server._is_new_model("2026-12-12", fetched), "added в будущем — не новое"
    assert not server._is_new_model("", fetched), "пустой added — не новое"
    assert not server._is_new_model("мусор", fetched), "невалидный added — не новое"
    assert not server._is_new_model("2026-12-11", None), "нет снимка — не новое"
    assert not server._is_new_model("2026-12-11", ""), "пустой fetched_at — не новое"

    # Интеграция: alpha добавлена в день снимка фикстуры (2026-12-11), beta — нет.
    with _temp_storage() as paths:
        _write(paths["models"], MODELS_YAML.replace(
            "added: 2026-01-01", "added: 2026-12-11", 1))
        data_cache.clear()
        idx = server.ensure_index()
        sel = server.rating_selection(idx, "")
        flags = {m["id"]: m["is_new"] for m in sel["models_pool"]}
        assert flags == {"alpha": True, "beta": False}, \
            f"флаги новизны строк: {flags}"

        server.app.config["TESTING"] = True
        client = server.app.test_client()
        home = client.get("/").get_data(as_text=True)
        assert home.count('class="new-model-badge"') == 1, \
            "живая консоль: бейдж «новое» ровно у alpha"
        assert ">новое</span>" in home
        assert 'class="new-model-badge-icon"' in home, \
            "живая консоль: в бейдже иконка-звезда"

        with tempfile.TemporaryDirectory(prefix="bench_new_badge_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            mirror = (Path(out) / "index.html").read_text(encoding="utf-8")
            assert mirror.count('class="new-model-badge"') == 1, \
                "зеркало: бейдж «новое» совпадает с консолью"
            assert 'class="new-model-badge-icon"' in mirror, \
                "зеркало: в бейдже иконка-звезда"
            css = (Path(out) / "static" / "css" / "console.css").read_text(
                encoding="utf-8")
            assert ".new-model-badge" in css and "var(--accent-strong)" in css, \
                "зеркало: стиль яркой плашки экспортирован"
    print("new model badge: OK")


def _mirror_offer_keys(page_html, mode, sort_key, sort_dir, fee_on=False,
                       providers=()):
    """Симуляция offers.js на экспортированных строках: пул режима,
    объединение выбранных шлюзов и сортировка по data-атрибутам
    (парный контракт с сервером, D5)."""
    rows = []
    for attrs in re.findall(r'<tr class="offer-row"([^>]*)>', page_html):
        rows.append(dict(re.findall(r'(data-[\w-]+)="([^"]*)"', attrs)))

    def in_pool(d):
        if mode == "all":
            return True
        if mode == "free":
            return d.get("data-free") == "1"
        return bool(d.get("data-board")) and d.get("data-personal", "") != ""

    def price(d):
        return float(d.get("data-price-fee") or 0) if fee_on \
            else float(d.get("data-price") or 0)

    def num(d, key):
        v = d.get(key, "")
        return float(v) if v != "" else None

    pool = [d for d in rows if in_pool(d)]
    if providers:
        pool = [d for d in pool
                if any(p in d.get("data-providers", "").split(" ") for p in providers)]

    def title(d):
        return d.get("data-title", "")

    rev = sort_dir == "desc"
    if sort_key == "personal":
        pool.sort(key=lambda d: (title(d), price(d)))
        present = [d for d in pool if num(d, "data-personal") is not None]
        missing = [d for d in pool if num(d, "data-personal") is None]
        present.sort(key=lambda d: num(d, "data-personal"), reverse=rev)
        pool = present + missing
    elif sort_key == "paid":
        pool.sort(key=lambda d: (title(d), price(d)))
        present = [d for d in pool if num(d, "data-paid") is not None]
        missing = [d for d in pool if num(d, "data-paid") is None]
        present.sort(key=lambda d: num(d, "data-paid"), reverse=True)
        pool = present + missing
    elif sort_key == "discount":
        pool.sort(key=lambda d: (price(d), title(d)))
        pool.sort(key=lambda d: float(d.get("data-discount") or 0), reverse=rev)
    elif sort_key == "name":
        pool.sort(key=lambda d: (price(d), title(d)))
        pool.sort(key=title, reverse=rev)
    else:  # price
        pool.sort(key=lambda d: (title(d), price(d)))
        pool.sort(key=price, reverse=rev)
    return [d["data-group-key"] for d in pool]


def _server_visible_offer_keys(page_html):
    """Видимые строки ответа сервера: скрытые фильтром (`hidden`) пропускаются."""
    keys = []
    for attrs in re.findall(r'<tr class="offer-row"([^>]*)>', page_html):
        if re.search(r'\bhidden\b', attrs):
            continue
        keys.append(re.search(r'data-group-key="([^"]+)"', attrs).group(1))
    return keys


def test_offers_modes_mirror():
    """Режимы предложений в слепке (change offers-board-modes-gateways):
    экспорт отдаёт все строки mode=all, offers.js воспроизводит те же
    видимые ключи, что и сервер, при том же состоянии формы."""
    with _temp_storage():
        server.app.config["TESTING"] = True
        client = server.app.test_client()
        with tempfile.TemporaryDirectory(prefix="bench_offers_modes_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            page = (root / "offers" / "index.html").read_text(encoding="utf-8")
            keys_all = re.findall(r'data-group-key="([^"]+)"', page)
            assert keys_all == ["freebie", "cheap", "alpha", "beta"], keys_all
            assert 'data-group-key="free"' not in page, \
                "псевдо-роутер не порождает группу в слепке"

            offers_js = (root / "static" / "js" / "offers.js").read_text(
                encoding="utf-8")
            for marker in ("modeOf", "compareRows", "syncFeeCells",
                           "SORT_DEFAULTS", "inPool", "syncFavoriteRows",
                           "syncSortHeaders", "getProviders", "syncCounts",
                           "renderActiveChips", "syncUrl"):
                assert marker in offers_js, f"offers.js: нет маркера {marker}"
            # Док фильтров и режимные счётчики есть и в слепке.
            assert 'data-offers-facets="' in page
            assert 'data-mode-count="all">4<' in page
            assert 'data-provider-count="openrouter">4<' in page
            assert "<select name=\"provider\"" not in page

            states = [
                ("my", "personal", "desc", False, ()),
                ("my", "price", "asc", False, ()),
                ("my", "personal", "desc", True, ()),
                ("free", "paid", "desc", False, ()),
                ("all", "price", "asc", False, ()),
                ("all", "price", "desc", False, ()),
                ("all", "discount", "desc", False, ()),
                ("all", "name", "asc", False, ()),
                ("all", "name", "desc", False, ()),
                # Мультивыбор шлюзов: объединение, один шлюз, разных режимов.
                ("my", "personal", "desc", False, ("vercel",)),
                ("my", "personal", "desc", False, ("openrouter", "vercel")),
                ("free", "paid", "desc", False, ("vercel",)),
                ("all", "price", "asc", False, ("openrouter", "vercel")),
                ("all", "price", "asc", True, ("openrouter", "vercel")),
            ]
            for mode, sort_key, sort_dir, fee_on, providers in states:
                params = (f"mode={mode}&sort={sort_key}&dir={sort_dir}"
                          + ("&fee=1" if fee_on else "")
                          + "".join(f"&provider={p}" for p in providers))
                server_html = client.get(f"/offers?{params}").get_data(
                    as_text=True)
                server_keys = _server_visible_offer_keys(server_html)
                mirror_keys = _mirror_offer_keys(
                    page, mode, sort_key, sort_dir, fee_on, providers)
                assert mirror_keys == server_keys, (
                    f"состояние {params}: зеркало {mirror_keys} != сервер {server_keys}")
    print("offers modes mirror: OK")


def test_routers_mirror_page():
    """Страница шлюзов в слепке (change offers-board-modes-gateways):
    routers/index.html в составе, карточки и метрики из фикстуры,
    навигация «Шлюзы» с подсветкой только на своей странице."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_routers_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            root = Path(out)
            page = (root / "routers" / "index.html").read_text(encoding="utf-8")
            assert page.count("gateway-card") == 3, page.count("gateway-card")
            assert "Подключённые к ежедневному синку цен" in page
            assert "Self-hosted: свои ключи провайдеров" in page
            assert "Моделей доски с маршрутом: 2 из 2" in page
            assert ">Провайдеры</a>" in page
            assert re.search(r'class="is-active"[^>]*>Провайдеры<', page), \
                "в слепке подсвечен раздел «Провайдеры» на странице списка"
            offers_page = (root / "offers" / "index.html").read_text(
                encoding="utf-8")
            assert ">Провайдеры</a>" in offers_page
            assert re.search(r'class="is-active"[^>]*>Провайдеры<', offers_page), \
                "подстраница цен в слепке подсвечивает раздел «Провайдеры»"
            for host in ("openrouter.ai", "vercel.com", "www.litellm.ai"):
                assert host in export_web._EXTERNAL_LINK_HOSTS, host
    print("routers mirror page: OK")


def test_providers_hub_mirror():
    """Хаб раздела «Провайдеры» в слепке: providers/index.html с обеими
    карточками и статистикой (change offers-board-modes-gateways, ревью)."""
    with _temp_storage():
        with tempfile.TemporaryDirectory(prefix="bench_providers_hub_") as out:
            with _read_only():
                assert export_web.main(["--out", out]) == 0
            page = (Path(out) / "providers" / "index.html").read_text(
                encoding="utf-8")
            assert ">Цены и предложения</a>" in page
            assert ">Список провайдеров</a>" in page
            assert "Моделей доски с маршрутом: 2 из 2" in page
            assert re.search(r'class="is-active"[^>]*>Провайдеры<', page)
    print("providers hub mirror: OK")


if __name__ == "__main__":
    test_read_only_two_modes()
    test_read_only_inert_controls()
    test_read_only_no_cache_write()
    test_export_output_and_determinism()
    test_export_links_and_markers()
    test_export_mirror_layer()
    test_export_profile()
    test_check_output_violations()
    test_export_frozen_fresh_snapshot()
    test_export_compare_icon()
    test_export_compare_page()
    test_export_price_column_and_island()
    test_export_aa_charts_mirror()
    test_board_pagination_mirror()
    test_export_mobile_rating_card_grid()
    test_client_settings_mirror()
    test_new_model_badge()
    test_offers_modes_mirror()
    test_routers_mirror_page()
    test_providers_hub_mirror()
    print("\nALL EXPORT TESTS PASSED")
