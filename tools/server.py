#!/usr/bin/env python3
"""
server.py — локальный веб-сервер для бенчмарка LLM-моделей.

Предоставляет:
  - Главную доску внешнего рейтинга AA (итоговый балл и категории, сортировка)
  - Страницу модели с разбивкой внешнего рейтинга
  - Страницу настроек /settings (модели, таски, справочники)
  - Отдельные страницы добавления и редактирования моделей и тасков
  - Экспорт выборки рейтинга (CSV/JSON)

Запуск:
    python tools/server.py
    → http://localhost:5000

Зависимости: Flask, PyYAML (опц., для models.yaml).
"""

from __future__ import annotations

import csv
import heapq
import io
import json
import math
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Добавляем tools/ в path для импорта elo.py
sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_cache

from elo import (
    generate_index, save_index, load_models_yaml,
    is_index_stale,
    INDEX_PATH, MODELS_PATH,
)

from render_helpers import (
    format_external_score,
    get_model_detail,
)



from external_rating import (  # noqa: E402
    BENCHMARK_META,
    CATEGORY_KEYS,
    CATEGORY_LABELS,
    EXTERNAL_SORT_KEYS,
    PERSONAL_WEIGHTS,
    build_external_section,
    load_snapshot,
    official_weights,
    rated_model_ids,
    record_aa_version,
    section_meta,
    snapshot_entry_for,
)

from flask import Flask, request, redirect, url_for, Response, abort

app = Flask(__name__)

# Режим «только просмотр»: включён в статическом слепке витрины (export_web).
# Роуты читают флаг из app.config, шаблоны — через функцию read_only(),
# поэтому экспорт переключает режим одной строкой до рендера страниц.
app.config["READ_ONLY"] = False


def read_only() -> bool:
    """Включён ли режим «только просмотр» (в шаблонах: `{% if read_only() %}`)."""
    return bool(app.config.get("READ_ONLY"))


app.jinja_env.globals["read_only"] = read_only


# ─── Версия и сборка консоли ────────────────────────────────────────
# Показываются в подвале (shell.html) на каждой странице. Версия — тег
# последнего релиза: релиз фиксируется тегом `vX.Y.Z` (docs/versioning.md),
# промежуточных версий не существует, поэтому на коммитах после релиза UI
# честно показывает последний выпущенный релиз. Сборка — время коммита, из
# которого запущен код (у запуска из архива без git — время файла версии
# проекта); в UI оно показывается по минскому времени с меткой `МСК`.

APP_ROOT = Path(__file__).resolve().parent.parent  # корень репозитория

_RELEASE_TAG = re.compile(r"^v?(\d+\.\d+\.\d+)$")
_BUILD_TIME_FMT = "%d.%m.%Y %H:%M МСК"

# Беларусь живёт в UTC+3 круглый год (без перехода на летнее время
# с 2011 года), поэтому достаточно фиксированного смещения: zoneinfo
# на Windows без пакета tzdata недоступен.
MINSK_TZ = timezone(timedelta(hours=3), "MSK")

# git вызывается один раз при импорте модуля (резолв версии и сборки
# ниже); на Windows без консоли (launch.vbs) запуск не мигает окном.
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _run_git(root: Path, *args: str) -> str | None:
    """Вывод git-команды или None, если git/команда недоступны."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def _git_version(root: Path) -> str | None:
    """Тег ближайшего релиза (`git describe`) или None, если git/тега нет."""
    return _run_git(root, "describe", "--tags", "--abbrev=0")


def _file_version(root: Path) -> str | None:
    """Версия из файла версии проекта (pyproject.toml) или None."""
    try:
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'^\s*version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else None


def resolve_app_version(root: Path = APP_ROOT) -> str:
    """Версия консоли для UI в форме релизного тега `vX.Y.Z`.

    Приоритет у тега ближайшего релиза (`git describe`); фолбэк — файл
    версии проекта (git недоступен: архив, клон без тегов — блок не
    должен пустовать). Оба источника нормализуются к `vX.Y.Z`; если
    версии нет вовсе, возвращается пустая строка (блок скрывается).
    """
    for raw in (_git_version(root), _file_version(root)):
        if raw and (tag := _RELEASE_TAG.match(raw.strip())):
            return f"v{tag.group(1)}"
    return ""


def _format_build_time(moment: datetime) -> str:
    """Момент в минской зоне как `ДД.ММ.ГГГГ ЧЧ:ММ МСК`."""
    return moment.astimezone(MINSK_TZ).strftime(_BUILD_TIME_FMT)


def _git_build_time(root: Path) -> str | None:
    """Время последнего коммита по Минску или None без git."""
    raw = _run_git(root, "show", "-s", "--format=%cI", "HEAD")
    if not raw:
        return None
    try:
        moment = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return _format_build_time(moment)


def _file_build_time(root: Path) -> str | None:
    """Время файла версии проекта — фолбэк без git (архив, распаковка)."""
    try:
        mtime = (root / "pyproject.toml").stat().st_mtime
    except OSError:
        return None
    return _format_build_time(datetime.fromtimestamp(mtime, tz=MINSK_TZ))


def resolve_build_time(root: Path = APP_ROOT) -> str:
    """Дата и время сборки для UI (по Минску) или пустая строка.

    Приоритет у времени последнего коммита (`git show`); фолбэк — время
    файла версии проекта (git недоступен). Если нет и его, UI покажет
    только версию.
    """
    return _git_build_time(root) or _file_build_time(root) or ""


# Версия и сборка — константы процесса: git-вызовы происходят при
# импорте, а не в первом запросе (бюджеты холодной главной,
# tools/test_perf.py).
_APP_VERSION = resolve_app_version()
_APP_BUILD_TIME = resolve_build_time()


def app_version() -> str:
    """Версия консоли (в шаблонах: `{{ app_version() }}`)."""
    return _APP_VERSION


def app_build_time() -> str:
    """Дата и время сборки (в шаблонах: `{{ app_build_time() }}`)."""
    return _APP_BUILD_TIME


app.jinja_env.globals["app_version"] = app_version
app.jinja_env.globals["app_build_time"] = app_build_time


def _self_url(*, exclude: tuple[str, ...] = ()) -> str:
    """Путь текущей страницы с query, без указанных параметров (для `next`).

    Используется как цель возврата после аннулирования: сквозные сообщения
    (`success`/`error`) и уже применённые действия исключаются, чтобы
    пользователь вернулся к тому же состоянию страницы.
    """
    args = [
        (key, value)
        for key, value in request.args.items(multi=True)
        if key not in exclude
    ]
    query = urlencode(args)
    return request.path + (f"?{query}" if query else "")


def _is_local_path(path: str) -> bool:
    """Разрешён ли `next` как локальный путь (защита от open redirect)."""
    return (
        path.startswith("/")
        and not path.startswith("//")
        and not path.startswith("/\\")
    )


def _redirect_with_message(target: str, *, error: str = "", success: str = ""):
    """Redirect на локальный target с одним сообщением (error или success)."""
    message, key = (error, "error") if error else (success, "success")
    if not message:
        return redirect(target)
    sep = "&" if "?" in target else "?"
    return redirect(f"{target}{sep}{urlencode({key: message})}")


# ─── Helpers ────────────────────────────────────────────────────────


def _load_index() -> dict:
    """Читает index.json один раз; устаревший или битый — пересобирает.

    В режиме «только просмотр» устаревший кэш пересчитывается в памяти
    и не перезаписывается (слепок витрины не меняет данные репозитория).
    """
    idx = None
    if INDEX_PATH.exists():
        try:
            idx = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            idx = None
    if idx is None or is_index_stale(idx):
        idx = generate_index()
        if not read_only():
            save_index(idx)
    return idx


def ensure_index() -> dict:
    """Возвращает index.json (memo по управляющим файлам и внешнему контуру)."""
    return data_cache.cached("index", _load_index)


RATING_SORT_KEYS = ("rank", "name") + EXTERNAL_SORT_KEYS
RATING_SORT_DEFAULTS = {
    "rank": "asc", "name": "asc",
    **{key: "desc" for key in EXTERNAL_SORT_KEYS},
}


def parse_rating_sort(args) -> tuple[str, str]:
    """Разбирает `sort`/`dir` рейтинга; невалидные — как без сортировки."""
    sort = (args.get("sort") or "").strip().lower()
    if sort not in RATING_SORT_KEYS:
        # По умолчанию активна сортировка по итоговому баллу (U9 ревью).
        return "personal", RATING_SORT_DEFAULTS["personal"]
    direction = (args.get("dir") or "").strip().lower()
    if direction not in ("asc", "desc"):
        direction = RATING_SORT_DEFAULTS[sort]
    return sort, direction


def rating_request_state() -> dict:
    """Параметры главной из query: поиск и сортировка.

    Один разбор для страницы и экспорта, чтобы выборки не расходились.
    """
    sort, direction = parse_rating_sort(request.args)
    return {
        "query": (request.args.get("q") or "").strip(),
        "sort": sort,
        "direction": direction,
    }


def model_matches_query(info: dict, query: str) -> bool:
    """Поиск `q` рейтинга: регистронезависимая подстрока имени или id."""
    if not query:
        return True
    q = query.casefold()
    return (
        q in str(info.get("name", "")).casefold()
        or q in str(info.get("id", "")).casefold()
    )


def _rating_sort_value(m: dict, sort: str):
    """Ключ сортировки строки рейтинга; None — «нет значения» (в конец)."""
    if sort == "rank":
        return m.get("rank")
    if sort == "name":
        return str(m.get("name", "")).casefold()
    if sort in EXTERNAL_SORT_KEYS:
        ext = m.get("external") or {}
        if sort == "personal":
            return ext.get("personal")
        return (ext.get("categories") or {}).get(sort)
    return None


def sort_rating_rows(rows: list[dict], sort: str, direction: str) -> list[dict]:
    """Порядок строк для вывода: выбранный ключ, вторичный — место.

    «Нет значения» (нет Personal/категории или нет места) — в конце при
    любом направлении; без `sort` сохраняется исходный порядок
    (место по «Итоговый балл»).
    """
    if not sort:
        return list(rows)
    ordered = sorted(rows, key=lambda m: (m.get("rank") is None, m.get("rank") or 0))
    with_value = [m for m in ordered if _rating_sort_value(m, sort) is not None]
    without = [m for m in ordered if _rating_sort_value(m, sort) is None]
    with_value.sort(
        key=lambda m: _rating_sort_value(m, sort), reverse=(direction == "desc")
    )
    return with_value + without


def rating_selection(index_data: dict, query: str) -> dict:
    """Оценённый пул рейтинга — общий конвейер страницы и экспорта.

    Доска показывает только модели с Personal (не null): реестр уже
    совпадает с моделями AA, но замороженные/неполные записи снапшота
    могут давать null — они на доску не попадают. Места по «Итоговый
    балл»; сортировка по клику — вызывающей стороной.
    """
    models = index_data.get("models", {})
    rows = []
    for mid, info in models.items():
        row = dict(info)
        row["id"] = mid
        rows.append(row)

    # Секция external берётся из мемо-индекса: его свежесть гарантирует
    # data_cache-ключ с external_digest (ensure_index пересобирает при
    # смене снапшота). Фолбэк — свежий билд (фикстуры без индекса).
    ext_section = index_data.get("external")
    if not ext_section or not ext_section.get("models"):
        ext_section = build_external_section(
            [r["id"] for r in rows], load_snapshot()
        )
    rated = []
    for r in rows:
        ext = ext_section["models"].get(r["id"]) or {}
        if ext.get("personal") is None:
            continue
        r["external"] = ext
        ext_cats = ext.get("categories") or {}
        r["ext_personal"] = ext.get("personal")
        r["ext_frozen"] = bool(ext.get("frozen"))
        for key in CATEGORY_KEYS:
            r[f"ext_{key}"] = ext_cats.get(key)
        rated.append(r)

    rated.sort(key=lambda m: (-m["ext_personal"], m.get("id", "")))
    for rank, m in enumerate(rated, start=1):
        m["rank"] = rank
    medals = {m["id"]: place for place, m in enumerate(rated[:3], start=1)}

    # Живой поиск главной: сервер отдаёт весь оценённый пул, клиент
    # переключает hidden по data-search и возвращает строки при очистке.
    for m in rated:
        m["search_text"] = (
            f"{m.get('name', '')} {m.get('id', '')}".casefold()
        )
        m["matches_query"] = model_matches_query(m, query)

    models_visible = [m for m in rated if m["matches_query"]]

    return {
        "models_pool": rated,
        "models_visible": models_visible,
        "external_meta": section_meta(ext_section),
        "medals": medals,
    }


def rating_sort_context() -> dict:
    """Контекст сортировки рейтинга: активный ключ и `sort_url(col)`.

    `sort_url` сохраняет прочие параметры страницы (фильтр, чипы, поиск) и
    переворачивает направление при повторном клике по активной колонке.
    """
    sort, direction = parse_rating_sort(request.args)
    base = {
        key: value for key, value in request.args.items()
        if key not in ("sort", "dir") and value
    }

    def sort_url(col: str) -> str:
        if sort == col:
            next_dir = "asc" if direction == "desc" else "desc"
        else:
            next_dir = RATING_SORT_DEFAULTS.get(col, "asc")
        return url_for("leaderboard", **base, sort=col, dir=next_dir)

    return {"sort": sort, "sort_dir": direction, "sort_url": sort_url}


def rating_export_urls() -> dict:
    """Ссылки экспорта рейтинга с текущими параметрами страницы."""
    base = {key: value for key, value in request.args.items() if value}
    return {
        "csv": url_for("export_rating_csv", **base),
        "json": url_for("export_rating_json", **base),
    }


def _valid_iso_date(value: str | None) -> str:
    """Валидная дата `YYYY-MM-DD`; иначе пусто (фильтр игнорируется)."""
    value = (value or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return ""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return ""
    return value


def _attachment(filename: str, content_type: str, body: str) -> Response:
    """Ответ-файл с Content-Disposition: attachment."""
    response = Response(body, content_type=content_type)
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _csv_text(header: list[str], rows: list[list]) -> str:
    """CSV выборки: UTF-8 с BOM, разделитель `;`, переводы строк CRLF."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(header)
    writer.writerows(rows)
    return "\ufeff" + buffer.getvalue()


# ─── HTML: Leaderboard page ─────────────────────────────────────────

def _about_block_html() -> str:
    """Блок «Как считается» строится из реестра бенчмарков и весов p1."""
    rows = []
    for key, (label, desc, url, cat) in BENCHMARK_META.items():
        rows.append(
            f'<tr><td><a href="{url}" target="_blank" rel="noopener">{label}</a></td>'
            f"<td>{desc}</td><td>{PERSONAL_WEIGHTS[key]}</td>"
            f"<td>{CATEGORY_LABELS[cat]}</td></tr>"
        )
    body = "\n".join(rows)
    return f"""<details class="about-block">
  <summary>Как считается итоговый балл?</summary>
  <div class="about-body">
    <p>Итоговый балл — взвешенный результат публичных оценок
    <a href="https://artificialanalysis.ai" target="_blank" rel="noopener">Artificial Analysis</a>
    по шкале 0–100. Каждая модель оценивается на её основной (headline) конфигурации.</p>
    <table class="about-table">
      <thead><tr><th scope="col">Бенчмарк</th><th scope="col">Что измеряет</th><th scope="col">Вес</th><th scope="col">Категория</th></tr></thead>
      <tbody>
        {body}
      </tbody>
    </table>
    <p>Вес Briefcase ({PERSONAL_WEIGHTS["aa_briefcase"]}) — фиксированный вес нашей формулы.
    AA публикует для Briefcase только Elo, поэтому его оценку 0–100 мы приближённо
    восстанавливаем из официального индекса AA и остальных оценок модели
    (residual-нормировка), чтобы шкалы были совместимы. HLE-Diamond,
    Terminal-Bench-Science и CritPt в итоговый балл не входят (вес 0).
    Категории считаются взвешенно по своим бенчмаркам. Подробно:
    <a href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" target="_blank" rel="noopener">методология AA</a> и
    <a href="https://artificialanalysis.ai/evaluations/artificial-analysis-intelligence-index" target="_blank" rel="noopener">состав Intelligence Index</a>.</p>
  </div>
</details>"""


ABOUT_BLOCK = _about_block_html()


INDEX_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Benchmark{% endblock %}
{% block body_attrs %}{% if not read_only() %} data-live-search="local" data-live-param="q"{% endif %}{% endblock %}
{% block content %}
  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}
  <div class="alert alert-success" role="status"><span class="alert-text">{{ success }}</span></div>
  {% endif %}

  <div class="controls">
    <div class="stats stats-summary"{% if not read_only() %} data-live-count{% endif %}>
      Моделей: <span{% if not read_only() %} data-live-count-value{% endif %}>{{ filtered_count }}</span><span data-stats-tail>{% if external_meta.fetched_at %} · Снимок AA от {{ external_meta.fetched_at[:10] }}{% endif %} · Обновлено: {{ updated }}</span>
    </div>
    {% if not read_only() %}
    <span class="visually-hidden" data-live-status role="status" aria-live="polite"></span>
    {% endif %}
    <div class="legend">Итоговый балл — взвешенный результат по оценкам Artificial Analysis: программирование, деловые задачи, знания и точность. Шкала 0–100, выше — лучше.</div>
    {{ about_block | safe }}
    <form method="GET" action="/" class="search-form">
      <span class="filter-label">Поиск</span>
      <input type="search" name="q" value="{{ search_query }}" class="filter-search" placeholder="имя или id" aria-label="Поиск по имени или id"{% if not read_only() %} data-live-input onchange="this.form.submit()"{% endif %}>
      {% if not read_only() %}<input type="hidden" name="sort" value="{{ sort }}"><input type="hidden" name="dir" value="{{ sort_dir }}">{% endif %}
    </form>
  </div>

  <div class="content-grid">
    <div class="main-column">
      <div class="card rating-card">
        <div class="card-head">
          <h2>Рейтинг</h2>
          {% if export_rating_urls %}
          <span class="export-links" aria-label="Экспорт выборки">
            {% if read_only() %}
            <button type="button" class="btn btn-secondary btn-sm" data-export="rating" data-format="csv">Скачать CSV</button>
            <button type="button" class="btn btn-secondary btn-sm" data-export="rating" data-format="json">Скачать JSON</button>
            {% else %}
            <a class="btn btn-secondary btn-sm" href="{{ export_rating_urls.csv }}" data-live-link>Скачать CSV</a>
            <a class="btn btn-secondary btn-sm" href="{{ export_rating_urls.json }}" data-live-link>Скачать JSON</a>
            {% endif %}
          </span>
          {% endif %}
        </div>
        {% if models_pool %}
        {% if external_meta and external_meta.fetched_at %}<div class="hint">Внешний рейтинг AA: снимок {{ external_meta.fetched_at[:10] }}, Итоговый балл {{ external_meta.personal_index_version }} (AA Index v{{ external_meta.aa_index_version }})</div>{% endif %}
        <div class="table-wrap"{% if not read_only() %} data-live-table{% if not filtered_count %} hidden{% endif %}{% endif %}>
          <table>
            <thead>
              <tr>
                <th scope="col" data-sort-col="rank"{% if sort == 'rank' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('rank') }}" title="Сортировать по месту">#{% if sort == 'rank' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="name"{% if sort == 'name' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('name') }}" title="Сортировать по имени">Модель{% if sort == 'name' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="personal" class="personal-col"{% if sort == 'personal' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('personal') }}" title="Сортировать по итоговому баллу">Итоговый балл{% if sort == 'personal' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="coding"{% if sort == 'coding' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('coding') }}" title="Сортировать по категории «Программирование»">Программирование{% if sort == 'coding' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="knowledge"{% if sort == 'knowledge' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('knowledge') }}" title="Сортировать по категории «Деловые задачи»">Деловые задачи{% if sort == 'knowledge' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="general"{% if sort == 'general' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('general') }}" title="Сортировать по категории «Знания и точность»">Знания и точность{% if sort == 'general' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
              </tr>
            </thead>
            <tbody>
              {% for m in models_pool %}
              <tr class="{{ ('top-%d' % medals[m.id]) if m.id in medals }}" data-model-id="{{ m.id }}" data-search="{{ m.search_text }}" data-rank="{{ m.rank if m.rank is not none else '' }}" data-personal="{{ m.ext_personal if m.ext_personal is not none else '' }}" data-coding="{{ m.ext_coding if m.ext_coding is not none else '' }}" data-knowledge="{{ m.ext_knowledge if m.ext_knowledge is not none else '' }}" data-general="{{ m.ext_general if m.ext_general is not none else '' }}"{% if not read_only() %}{% if not m.matches_query %} hidden{% endif %}{% endif %}>
                <td class="rank">{% if m.id in medals %}<span class="medal">{{ medal_icons[medals[m.id] - 1] }}</span>{% endif %}<span class="rank-num">{{ m.rank if m.rank is not none else '—' }}</span></td>
                <td class="model-cell">
                  <div>
                    <a href="/model/{{ m.id }}" class="edit-link">{{ m.name }}</a>
                  </div>
                </td>
                <td class="personal-cell">{{ format_external_score(m.ext_personal) }}{% if m.ext_frozen %} <span class="hint">ушла из AA</span>{% endif %}</td>
                <td class="num-cell">{{ format_external_score(m.ext_coding) }}</td>
                <td class="num-cell">{{ format_external_score(m.ext_knowledge) }}</td>
                <td class="num-cell">{{ format_external_score(m.ext_general) }}</td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
        {% if not read_only() %}
        <div class="empty-state" data-live-empty="search"{% if filtered_count %} hidden{% endif %}>
          <span data-live-empty-text>{% if search_query %}Ничего не найдено по запросу «{{ search_query }}».{% else %}Ничего не найдено.{% endif %}</span>
          Сбросьте поиск, чтобы увидеть список.
        </div>
        {% endif %}
        {% else %}
        <div class="empty-state">
          {% if search_query %}
          Ничего не найдено по запросу «{{ search_query }}».
          Сбросьте поиск, чтобы увидеть список.
          {% else %}
          Нет оценённых моделей.
          {% endif %}
        </div>
        {% endif %}
      </div>
    </div>
  </div>

{% endblock %}
"""


# ─── HTML: Model page ─────────────────────────────────────────────

MODEL_TEMPLATE = """{% extends "shell.html" %}
{% block title %}{{ detail.name }} — Benchmark{% endblock %}
{% block body_attrs %}{% endblock %}
{% block content %}
  <div class="detail-header">
    <span class="detail-title">
      <h1>{{ detail.name }}</h1>
    </span>
  </div>

  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}<div class="alert alert-success" role="status">{{ success }}</div>{% endif %}

  {% if detail.external and detail.external.personal is not none %}
  <div class="card" id="external-rating">
    <h2>Внешний рейтинг AA</h2>
    <div class="stats-grid">
      <div class="stat-card hero"><div class="stat-value">{{ format_external_score(detail.external.personal) }}</div><div class="stat-label">Итоговый балл</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.coding) }}</div><div class="stat-label">Программирование</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.knowledge) }}</div><div class="stat-label">Деловые задачи</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.general) }}</div><div class="stat-label">Знания и точность</div></div>
    </div>
    <div class="hint">Официальный AA Index: {{ detail.external.aa_index }} · effort: {{ detail.external.effort_used }} · Итоговый балл {{ external_meta.personal_index_version }} (AA v{{ external_meta.aa_index_version }}) · снимок {{ external_meta.fetched_at[:10] if external_meta.fetched_at else '—' }}</div>
    {% if detail.external.frozen %}<div class="hint">ушла из AA · последнее значение от {{ detail.external.last_seen_at[:10] if detail.external.last_seen_at else '—' }} · AA Index v{{ detail.external.aa_index_version }}</div>{% endif %}
    {% if personal_rank %}<div class="hint">Место {{ personal_rank }} из {{ personal_pool_size }} оценённых</div>{% endif %}
    <ul>
      {% for b in benchmarks %}<li>{{ b.label }} (вес {{ b.weight }}{% if b.note %}, {{ b.note }}{% endif %}): {{ format_external_score(b.value) }}</li>
      {% endfor %}
    </ul>
    <div class="hint">Методология AA: <a href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" target="_blank" rel="noopener">artificialanalysis.ai/methodology</a></div>
  </div>
  {% elif external_missing_note %}
  <div class="card" id="external-missing">
    <h2>Нет данных AA</h2>
    <p class="hint">{{ external_missing_note }}</p>
  </div>
  {% endif %}

  {% if detail.meta %}
  <div class="card" id="model-meta">
    <h2>Метаданные</h2>
    <dl class="meta-list">
      {% for field in detail.meta %}
      <div class="meta-row"><dt>{{ field.label }}</dt><dd>{{ field.value }}</dd></div>
      {% endfor %}
    </dl>
  </div>
  {% endif %}
{% endblock %}
"""

















# ─── Прекомпиляция шаблонов ─────────────────────────────────────────
# Jinja парсит и компилирует шаблон один раз при импорте, рендер
# переиспользует скомпилированный код (прежний путь пересобирал
# шаблон на каждый запрос, ~21 мс).

INDEX_TEMPLATE = app.jinja_env.from_string(INDEX_TEMPLATE)
MODEL_TEMPLATE = app.jinja_env.from_string(MODEL_TEMPLATE)


# ─── Routes ─────────────────────────────────────────────────────────


@app.route("/model/<model_id>")
def model_page(model_id: str):
    index_data = ensure_index()
    detail = get_model_detail(index_data, model_id)
    if detail is None:
        return (
            "<h1>404</h1><p>Модель не найдена</p>"
            '<p><a href="/">Назад к рейтингу</a></p>'
        ), 404

    # Внешний рейтинг AA: секция и места — из мемо-индекса (свежесть
    # гарантирует ключ с external_digest); сырые подоценки профиля —
    # из снимка напрямую, один раз (I2 ревью).
    _snapshot = load_snapshot()
    models = index_data.get("models", {})
    all_ids = list(models.keys())
    full_section = index_data.get("external") or build_external_section(
        all_ids, _snapshot
    )
    detail["external"] = full_section["models"].get(model_id)
    external_meta = section_meta(full_section)
    external_evals = snapshot_entry_for(model_id, _snapshot).get(
        "evaluations", {}
    )
    rated_ids = rated_model_ids(full_section["models"])

    benchmarks = []
    for key, (label, _desc, _url, _cat) in BENCHMARK_META.items():
        if key == "aa_briefcase":
            value = (detail["external"] or {}).get("briefcase_norm")
            note = "нормировка реконструирована"
        else:
            value = external_evals.get(key)
            note = ""
        benchmarks.append({
            "label": label, "weight": PERSONAL_WEIGHTS[key],
            "note": note, "value": value,
        })
    personal_rank = (
        rated_ids.index(model_id) + 1 if model_id in rated_ids else None
    )

    # Профиль без Personal объясняет причину, а не молчит (U2 ревью).
    external_missing_note = ""
    if not detail["external"] or detail["external"].get("personal") is None:
        snap_entry = (_snapshot or {}).get("models", {}).get(model_id)
        if not snap_entry:
            external_missing_note = (
                "Эта модель ещё не попала в снимок Artificial Analysis: "
                "sync добавит её, когда AA опубликует полный набор подоценок."
            )
        elif official_weights(record_aa_version(
            snap_entry, (_snapshot or {}).get("aa_index_version")
        )) is None:
            external_missing_note = (
                "Запись AA имеет версию индекса вне поддерживаемой карты весов: "
                "итоговый балл будет посчитан после обновления формулы."
            )
        else:
            external_missing_note = (
                "В снимке AA нет полного набора подоценок для итогового балла "
                "этой модели."
            )

    return MODEL_TEMPLATE.render(
        detail=detail,
        benchmarks=benchmarks,
        personal_rank=personal_rank,
        personal_pool_size=len(rated_ids),
        external_meta=external_meta,
        external_evals=external_evals,
        external_missing_note=external_missing_note,
        format_external_score=format_external_score,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Рейтинг", "href": "/"},
            {"label": detail["name"]},
        ],
    )


@app.route("/")
def leaderboard():
    index_data = ensure_index()

    # Общие параметры страницы и экспорта: поиск и сортировка.
    state = rating_request_state()
    query = state["query"]

    # Пул, места/медали и видимые строки — общий конвейер с экспортом
    # (rating_selection); сортировка по клику только переупорядочивает
    # вывод, места и медали не пересчитываются.
    selection = rating_selection(index_data, query)
    models_pool = sort_rating_rows(
        selection["models_pool"], state["sort"], state["direction"],
    )
    models_visible = [m for m in models_pool if m["matches_query"]]
    external_meta = selection.get("external_meta", {})
    medals = selection.get("medals", {})

    return INDEX_TEMPLATE.render(
        models_pool=models_pool,
        models_visible=models_visible,
        filtered_count=len(models_visible),
        medals=medals,
        medal_icons=["🥇", "🥈", "🥉"],
        updated=index_data.get("updated", ""),
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        search_query=query,
        about_block=ABOUT_BLOCK,
        **rating_sort_context(),
        export_rating_urls=rating_export_urls(),
        format_external_score=format_external_score,
        external_meta=external_meta,
    )


@app.route("/export/rating.csv")
def export_rating_csv():
    return _rating_export("csv")


@app.route("/export/rating.json")
def export_rating_json():
    return _rating_export("json")


def _rating_export(fmt: str):
    """Экспорт текущей выборки рейтинга: поиск и порядок строк —
    как в таблице страницы (общий конвейер rating_selection)."""
    index_data = ensure_index()
    state = rating_request_state()
    selection = rating_selection(index_data, state["query"])
    rows = sort_rating_rows(
        selection["models_visible"], state["sort"], state["direction"],
    )
    data = [
        {
            "place": m.get("rank"),
            "id": m.get("id", ""),
            "name": m.get("name", ""),
            "personal": m.get("ext_personal"),
            "coding": m.get("ext_coding"),
            "knowledge": m.get("ext_knowledge"),
            "general": m.get("ext_general"),
            "frozen": bool(m.get("ext_frozen")),
        }
        for m in rows
    ]
    today = date.today().isoformat()
    if fmt == "csv":
        header = ["Место", "id", "Имя",
                  "Итоговый балл", "Программирование", "Деловые задачи",
                  "Знания и точность", "Заморожена"]
        csv_rows = [
            [
                "" if v is None else ("да" if v else "") if key == "frozen" else v
                for key, v in row.items()
            ]
            for row in data
        ]
        return _attachment(
            f"rating-{today}.csv", "text/csv; charset=utf-8",
            _csv_text(header, csv_rows),
        )
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "filters": {
            "q": state["query"],
        },
        "sort": state["sort"] or "rank",
        "dir": state["direction"] or "asc",
        "external": selection.get("external_meta", {}),
        "count": len(data),
        "rows": data,
    }
    return _attachment(
        f"rating-{today}.json", "application/json; charset=utf-8",
        json.dumps(payload, ensure_ascii=False, indent=2),
    )


def find_free_port(start: int = 5000, max_tries: int = 10) -> int:
    import socket
    for port in range(start, start + max_tries):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", port))
                return port
        except OSError:
            continue
    return start


# ─── Main ───────────────────────────────────────────────────────────


if __name__ == "__main__":
    port = find_free_port()
    print(f"Benchmark сервер: http://localhost:{port}")
    app.run(host="127.0.0.1", port=port, debug=False)
