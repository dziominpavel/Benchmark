#!/usr/bin/env python3
"""
server.py — локальный веб-сервер для бенчмарка LLM-моделей.

Предоставляет:
  - Главную доску внешнего рейтинга AA (итоговый балл и категории, сортировка)
  - Страницу модели с разбивкой внешнего рейтинга
  - Экспорт выборки рейтинга (CSV/JSON)

Запуск:
    python tools/server.py
    → http://localhost:5000

Зависимости: Flask, PyYAML (опц., для models.yaml).
"""

from __future__ import annotations

import csv
import html
import io
import json
import math
import threading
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
import provider_offers

from elo import (
    generate_index, save_index,
    is_index_stale,
    INDEX_PATH,
)

from render_helpers import (
    format_external_score,
    format_price,
    format_progress,
    format_score_pct,
    format_token_count,
    get_model_detail,
    island_script,
)



from external_rating import (  # noqa: E402
    BENCHMARK_DETAILS,
    BENCHMARK_LINK_LABELS,
    BENCHMARK_META,
    CATEGORY_DESCRIPTIONS,
    CATEGORY_GROUPS,
    CATEGORY_KEYS,
    CATEGORY_LABELS,
    EXCLUDED_EVALUATIONS,
    EXCLUDED_RESIDUAL_NOTE,
    EXCLUDED_SHORT,
    EXPECTED_AA_INDEX_VERSION,
    EXTERNAL_SORT_KEYS,
    FIXED_SCORE_DESCRIPTION,
    INDEX_NAME,
    INDEX_NAME_DESCRIPTION,
    PERSONAL_WEIGHTS,
    PRICE_CAVEATS,
    PRICE_TASK_CAVEATS,
    PRICE_DESCRIPTION,
    PRICE_SHORT,
    STACK_DESCRIPTION,
    STACK_DIRECTIONS,
    STACK_SHORT,
    build_external_section,
    load_snapshot,
    official_weights,
    personal_and_categories,
    price_example_rows,
    rated_model_ids,
    board_model_ids,
    record_aa_version,
    section_meta,
    snapshot_entry_for,
)

from flask import Flask, request, redirect, url_for, Response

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


app.jinja_env.globals["index_name"] = INDEX_NAME
app.jinja_env.globals["app_version"] = app_version
app.jinja_env.globals["app_build_time"] = app_build_time


# ─── Список изменений (страница /changelog) ───────────────────────────
# Источник — пользовательский блок CHANGELOG.md корня репозитория:
# пункты выше первого `###` отдельной секции `## [версия] ...`.
# Инженерные детали под `###` на страницу не попадают. Файл читается
# по запросу: страница одна, объём — десятки КБ.

CHANGELOG_PATH = APP_ROOT / "CHANGELOG.md"

_RELEASE_HEADING_RE = re.compile(
    r"^## \[(?P<version>[^\]]+)\]"
    r"(?: — (?P<date>\d{4}-\d{2}-\d{2}))?"
    r"(?: \((?P<level>[^)]+)\))?\s*$"
)
_CHANGELOG_CATEGORY_RE = re.compile(r"^\*\*(?P<label>.+)\*\*$")


def parse_changelog(text: str) -> list[dict]:
    """Разобрать пользовательский блок changelog в секции версий.

    Возвращает список `{"version", "date", "level", "blocks"}` в порядке
    файла (новые сверху); блоки — `{"label", "entries"}` с перенесёнными
    строками пунктов, склеенными в одну строку. Секции и блоки без
    пунктов отбрасываются, текст под `###` не читается.
    """
    releases: list[dict] = []
    current: dict | None = None
    block: dict | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            match = _RELEASE_HEADING_RE.match(line)
            current = None
            block = None
            if match is None:
                continue
            current = {
                "version": match.group("version"),
                "date": match.group("date") or "",
                "level": match.group("level") or "",
                "blocks": [],
            }
            releases.append(current)
            continue
        if current is None:
            continue
        if line.startswith("### "):
            # Дальше в секции — инженерные детали: пользовательский
            # блок закончен, пункты не собираем до следующего `## `.
            current = None
            continue
        category = _CHANGELOG_CATEGORY_RE.match(line)
        if category:
            block = {"label": category.group("label"), "entries": []}
            current["blocks"].append(block)
            continue
        if line.startswith("- "):
            if block is None:
                block = {"label": "", "entries": []}
                current["blocks"].append(block)
            block["entries"].append(line[2:].strip())
            continue
        if line and block is not None and block["entries"]:
            block["entries"][-1] = f"{block['entries'][-1]} {line}"
    result = []
    for release in releases:
        release["blocks"] = [b for b in release["blocks"] if b["entries"]]
        if release["blocks"]:
            result.append(release)
    return result


def load_changelog(path: Path = CHANGELOG_PATH) -> list[dict]:
    """Прочитать и разобрать CHANGELOG.md; нет файла — пустой список."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return parse_changelog(text)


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
    "price": "asc",
    "taskprice": "asc",
}

BOARD_PAGE_SIZE = 50


def parse_board_page(args) -> int:
    """Номер страницы главной доски из `page`; невалидное — первая."""
    try:
        page = int(str(args.get("page") or "1").strip())
    except (ValueError, AttributeError):
        return 1
    return max(1, page)


def board_page_items(current: int, total: int) -> list:
    """Элементы виджета пагинации: номера страниц; None — провал одним
    пропущенным диапазоном. Разрыв ровно в одну страницу закрывается
    её номером, не маркером."""
    if total <= 10:
        return list(range(1, total + 1))
    shown = sorted(
        {1, total}
        | {n for n in range(current - 2, current + 3) if 1 <= n <= total}
    )
    items: list = []
    prev = None
    for n in shown:
        if prev is not None:
            if n - prev == 2:
                items.append(prev + 1)
            elif n - prev > 2:
                items.append(None)
        items.append(n)
        prev = n
    return items


def board_page_url(page: int) -> str:
    """Ссылка страницы доски с сохранением остальных параметров;
    страница 1 параметр не несёт."""
    sort_invalid = _raw_sort_invalid()
    base = {
        key: value for key, value in request.args.items()
        if key != "page" and value
        and not (key in ("sort", "dir") and sort_invalid)
    }
    if page > 1:
        base["page"] = page
    return url_for("leaderboard", **base)


def _normalized_sort_key(args) -> str:
    """Нормализованный сырой ключ сортировки из аргументов запроса."""
    return (args.get("sort") or "").strip().lower()


def _raw_sort_invalid() -> bool:
    """Сырой ?sort= из адреса не входит в RATING_SORT_KEYS (в т.ч. снят)."""
    return _normalized_sort_key(request.args) not in RATING_SORT_KEYS


def parse_rating_sort(args) -> tuple[str, str]:
    """Разбирает `sort`/`dir` рейтинга; невалидные — как без сортировки."""
    sort = _normalized_sort_key(args)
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
        # Экспорт выборки страницу игнорирует: поле читается только доской.
        "page": parse_board_page(request.args),
    }


def model_matches_query(info: dict, query: str) -> bool:
    """Поиск `q` рейтинга: регистронезависимая подстрока имени или id."""
    if not query:
        return True
    haystack = info.get("search_text")
    if haystack is None:
        haystack = f"{info.get('name', '')} {info.get('id', '')}".casefold()
    return query.casefold() in haystack


def _rating_sort_value(m: dict, sort: str):
    """Ключ сортировки строки рейтинга; None — «нет значения» (в конец)."""
    if sort == "rank":
        return m.get("rank")
    if sort == "name":
        return str(m.get("name", "")).casefold()
    if sort in EXTERNAL_SORT_KEYS:
        ext = m.get("external") or {}
        field = {
            "personal": "personal",
            "price": "price",
            "taskprice": "task_price",
        }.get(sort)
        if field is not None:
            return ext.get(field)
        return (ext.get("categories") or {}).get(sort)
    return None


def sort_rating_rows(rows: list[dict], sort: str, direction: str) -> list[dict]:
    """Порядок строк для вывода: выбранный ключ, вторичный — место.

    «Нет значения» (нет Personal/категории или нет места) — в конце при
    любом направлении. `sort` всегда задан: parse_rating_sort дефолтит
    в personal/desc.
    """
    if sort == "personal" and direction == "desc":
        return list(rows)
    ordered = sorted(rows, key=lambda m: (m.get("rank") is None, m.get("rank") or 0))
    with_value = [m for m in ordered if _rating_sort_value(m, sort) is not None]
    without = [m for m in ordered if _rating_sort_value(m, sort) is None]
    with_value.sort(
        key=lambda m: _rating_sort_value(m, sort), reverse=(direction == "desc")
    )
    return with_value + without


_SNAP_CACHE: dict = {}
_SNAP_CACHE_LOCK = threading.Lock()


def _load_snapshot_cached(path=None):
    """Снапшот из мемо по stat ключа (путь читается через атрибут модуля —
    шов для тестовых патчей external_rating.SNAPSHOT_PATH)."""
    import external_rating

    path = path or external_rating.SNAPSHOT_PATH
    try:
        st = path.stat()
        key = (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return load_snapshot(path)
    with _SNAP_CACHE_LOCK:
        hit = _SNAP_CACHE.get(str(path))
        if hit is not None and hit[0] == key:
            return hit[1]
    value = load_snapshot(path)
    with _SNAP_CACHE_LOCK:
        _SNAP_CACHE[str(path)] = (key, value)
    return value


def _arena_snapshot_cached():
    import external_rating

    return _load_snapshot_cached(external_rating.ARENA_SNAPSHOT_PATH)


def _external_section(index_data: dict, ids: list[str], snapshot=None) -> dict:
    """Секция внешнего рейтинга из мемо-индекса или свежий билд (фикстуры)."""
    ext = index_data.get("external")
    if ext and ext.get("models"):
        return ext
    return build_external_section(
        ids,
        snapshot if snapshot is not None else _load_snapshot_cached(),
        _arena_snapshot_cached(),
    )


def _fresh_snapshot_meta(index_data: dict) -> dict:
    """Метаданные снимка для шаблонов — из СВЕЖЕГО снимка (stat-кэш по
    mtime), а не из секции индекса: неизменённый sync обновляет только
    checked_at и индекс не пересобирает (checked_at вне external_digest),
    поэтому в секции индекса дата проверки может отставать. Числа
    продолжают браться из секции — они из дайджеста и не меняются."""
    section = _external_section(
        index_data, list((index_data.get("models") or {}).keys())
    )
    meta = section_meta(section)
    try:
        snap = _load_snapshot_cached()
    except Exception:  # noqa: BLE001 - метаданные не должны ломать доску
        return meta
    if snap:
        fresh = section_meta({
            "fetched_at": snap.get("fetched_at"),
            "checked_at": snap.get("checked_at"),
            "arena_fetched_at": meta.get("arena_fetched_at"),
            "aa_index_version": snap.get("aa_index_version") or meta.get("aa_index_version"),
        })
        # Только если это тот же снимок по данным (дайджест совпадает с
        # секцией косвенно: fetched_at/версия те же) — берём свежий checked_at.
        if fresh.get("fetched_at") == meta.get("fetched_at"):
            return fresh
    return meta


def rating_selection(index_data: dict, query: str) -> dict:
    """Пул рейтинга — общий конвейер страницы и экспорта.

    Доска показывает оценённые модели по Personal, а после них —
    Progress-only модели (Personal null при числовом Progress);
    остальные записи реестра на доску не попадают. Места — по
    «Итоговый балл» среди оценённых; сортировка по клику — вызывающей
    стороной.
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
    ext_section = _external_section(index_data, [r["id"] for r in rows])
    rated = []
    progress_only = []
    board_ids = board_model_ids(ext_section["models"])
    for r in rows:
        ext = ext_section["models"].get(r["id"]) or {}
        if r["id"] not in board_ids:
            continue
        r["external"] = ext
        ext_cats = ext.get("categories") or {}
        r["ext_personal"] = ext.get("personal")
        r["ext_price"] = ext.get("price")
        r["ext_task_price"] = ext.get("task_price")
        r["ext_task_input_tokens"] = ext.get("task_input_tokens")
        r["ext_task_output_tokens"] = ext.get("task_output_tokens")
        r["ext_task_cost_effort"] = ext.get("task_cost_effort")
        r["ext_effort_used"] = ext.get("effort_used")
        r["ext_frozen"] = bool(ext.get("frozen"))
        # Нормализованный флаг «≈»: единственная точка OR для строк пула.
        r["ext_display_fixed"] = bool(
            ext.get("display_fixed") or ext.get("personal_fixed")
        )
        r["ext_briefcase_out_of_range"] = bool(ext.get("briefcase_out_of_range"))
        r["is_new"] = _is_new_model(
            r.get("added", ""), ext_section.get("fetched_at")
        )
        r["rank"] = None
        for key in CATEGORY_KEYS:
            r[f"ext_{key}"] = ext_cats.get(key)
        if ext.get("personal") is None:
            progress_only.append(r)
        else:
            rated.append(r)

    rated.sort(key=lambda m: (-m["ext_personal"], m.get("id", "")))
    for rank, m in enumerate(rated, start=1):
        m["rank"] = rank
    # Медали — только среди записей текущей эры AA (design D1/D6 change):
    # замороженная чужая эра и Progress-only медалей не получают.
    section_version = ext_section.get("aa_index_version")
    eligible = [
        m for m in rated
        if (m.get("external") or {}).get("aa_index_version") == section_version
    ]
    medals = {m["id"]: place for place, m in enumerate(eligible[:3], start=1)}
    progress_only.sort(key=lambda m: (_rating_sort_value(m, "name"), m.get("id", "")))
    pool = rated + progress_only

    # Живой поиск главной: сервер отдаёт весь пул, клиент
    # переключает hidden по data-search и возвращает строки при очистке.
    for m in pool:
        m["search_text"] = (
            f"{m.get('name', '')} {m.get('id', '')}".casefold()
        )
        m["matches_query"] = model_matches_query(m, query)

    models_visible = [m for m in pool if m["matches_query"]]

    return {
        "models_pool": pool,
        "models_visible": models_visible,
        "external_meta": _fresh_snapshot_meta(index_data),
        "medals": medals,
    }


# ─── Страница сравнения моделей ─────────────────────────────────────
# Бенчмарки итогового балла в порядке BENCHMARK_META; остров страницы
# собирает их значения (AA-Briefcase — briefcase_norm, не сырой Elo)
# из снимка cached-путём страницы модели. Порядок e-массива модели —
# порядок COMPARE_BENCH_KEYS, метаданные бенчмарков лежат в самом острове.

COMPARE_BENCH_KEYS = tuple(
    key for cat in CATEGORY_KEYS for key in CATEGORY_GROUPS[cat]
)
# Метаданные бенчмарков/категорий острова — константы реестра, считаются
# один раз при импорте. bench.br=1 — бенчмарк с реконструированной
# нормировкой (AA-Briefcase): клиент помечает его знаком † при вне-шкальности.
COMPARE_BENCH_PAYLOAD = tuple(
    {
        "k": key,
        "label": BENCHMARK_META[key][0],
        "cat": BENCHMARK_META[key][3],
        "w": PERSONAL_WEIGHTS[key],
        **({"br": 1} if key == "aa_briefcase" else {}),
    }
    for key in COMPARE_BENCH_KEYS
)
COMPARE_CATS_PAYLOAD = tuple(
    {
        "k": cat,
        "label": CATEGORY_LABELS[cat],
        "w": sum(PERSONAL_WEIGHTS[key] for key in CATEGORY_GROUPS[cat]),
    }
    for cat in CATEGORY_KEYS
)

# Бенчмарки, чьё значение в острове — производное поле секции external,
# а не сырая подоценка evaluations: ключ -> поле external.
_EXT_VALUE_FIELDS = {
    "aa_briefcase": "briefcase_norm",
    "arena_webdev": "arena_comp",
}


def _compare_ranked(index_data: dict, snapshot=None):
    """(id, имя, external) оценённых моделей по месту — порядок
    rated_model_ids реестра external_rating (тот же, что места доски)."""
    models_info = index_data.get("models", {}) or {}
    section = _external_section(
        index_data, list(models_info.keys()), snapshot
    )
    ext_models = section.get("models", {}) or {}
    rated = [
        (mid, str(models_info[mid].get("name", mid)), ext_models[mid])
        for mid in rated_model_ids(ext_models)
        if mid in models_info
    ]
    return rated, section


def _compare_options_from_rated(rated) -> list[dict]:
    """Опции списков выбора из готового ранжированного списка."""
    return [
        {"id": mid, "name": name, "rank": rank}
        for rank, (mid, name, _ext) in enumerate(rated, start=1)
    ]


def compare_options(index_data: dict, snapshot=None) -> list[dict]:
    """Опции списков выбора страницы сравнения: id, имя, место."""
    rated, _section = _compare_ranked(index_data, snapshot)
    return _compare_options_from_rated(rated)


def build_compare_island(index_data: dict, snapshot=None, ranked=None, section=None) -> str:
    """JSON-остров страницы сравнения: все оценённые модели с подоценками.

    Компактные ключи модели: n имя, r место, p personal, cats[3] категории
    в порядке CATEGORY_KEYS, ai официальный AA Index, ef effort, v версия
    записи AA, f/fx/b — frozen/display_fixed/briefcase вне шкалы (1/0),
    pr blended-цена $/1M, tp цена задачи AA, e[8] подоценки в порядке
    COMPARE_BENCH_KEYS (aa_briefcase — briefcase_norm). Метаданные
    бенчмарков — COMPARE_BENCH_PAYLOAD (bench.br=1 у реконструированной
    нормировки). ranked/section — готовый результат _compare_ranked,
    чтобы маршрут и страница модели не считали рейтинг дважды.
    """
    snap = snapshot if snapshot is not None else _load_snapshot_cached()
    if ranked is None:
        ranked, section = _compare_ranked(index_data, snap)
    models = {}
    for rank, (mid, name, ext) in enumerate(ranked, start=1):
        evals = snapshot_entry_for(mid, snap).get("evaluations", {}) or {}
        values = [
            ext.get(_EXT_VALUE_FIELDS[key])
            if key in _EXT_VALUE_FIELDS
            else evals.get(key)
            for key in COMPARE_BENCH_KEYS
        ]
        ext_cats = ext.get("categories") or {}
        models[mid] = {
            "n": name,
            "r": rank,
            "p": ext.get("personal"),
            "cats": [ext_cats.get(cat) for cat in CATEGORY_KEYS],
            "ai": ext.get("aa_index"),
            "ef": ext.get("effort_used"),
            "v": ext.get("aa_index_version"),
            "f": 1 if ext.get("frozen") else 0,
            "fx": 1 if ext.get("display_fixed") else 0,
            "b": 1 if ext.get("briefcase_out_of_range") else 0,
            "pr": ext.get("price"),
            "tp": ext.get("task_price"),
            "e": values,
        }
    payload = {
        "v": (section or {}).get("aa_index_version"),
        "bench": list(COMPARE_BENCH_PAYLOAD),
        "cats": list(COMPARE_CATS_PAYLOAD),
        "order": [mid for mid, _name, _ext in ranked],
        "models": models,
    }
    return island_script("compare-models", payload)


_RU_MONTHS_SHORT = [
    "янв", "фев", "мар", "апр", "мая", "июн",
    "июл", "авг", "сен", "окт", "ноя", "дек",
]


def _snapshot_date_label(fetched_at: str | None) -> str:
    """«12 дек 2026» из ISO fetched_at; пусто при отсутствии/невалидной дате."""
    date10 = _valid_iso_date((fetched_at or "")[:10])
    if not date10:
        return ""
    year, month, day = date10.split("-")
    return f"{int(day)} {_RU_MONTHS_SHORT[int(month) - 1]} {year}"


SNAPSHOT_STALE_DAYS = 8
SNAPSHOT_AGING_DAYS = 4


def _snapshot_age_seconds(fetched_at: str | None, now: datetime | None = None) -> float | None:
    """Возраст снимка в секундах от `fetched_at`; None при отсутствии/битой дате."""
    if not fetched_at:
        return None
    try:
        fetched = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return (current - fetched).total_seconds()


def _check_is_stale(checked_at: str | None, now: datetime | None = None) -> bool:
    """Последней проверки AA не было дольше окна: синхронизация мёртва
    (смена версии индекса/формата, падение workflow) — на доске нужен
    явный сигнал администратору, а не молчаливая дата. Считается от
    checked_at (последний успешный sync, даже без изменений данных),
    НЕ от fetched_at: AA может днями не публиковать новые цифры при
    живой синхронизации."""
    age = _snapshot_age_seconds(checked_at, now=now)
    return age is None or age > SNAPSHOT_STALE_DAYS * 86400


# Совместимость: старое имя живёт как алиас (вызывается из тестов/шаблонов).
_snapshot_is_stale = _check_is_stale


def _snapshot_aging_label(fetched_at: str | None, now: datetime | None = None) -> str:
    """Янтарная приписка возраста ДАННЫХ (от fetched_at): пусто до 4 дней."""
    age = _snapshot_age_seconds(fetched_at, now=now)
    if age is None:
        return ""
    days = int(age // 86400)
    if days < SNAPSHOT_AGING_DAYS:
        return ""
    return f"{days} дн. без обновления"


NEW_MODEL_DAYS = 7


def _is_new_model(added: str | None, fetched_at: str | None) -> bool:
    """Модель добавлена в окне новизны от даты снимка AA.

    Окно — `NEW_MODEL_DAYS` календарных дней: бейдж при разнице
    снимок − added от 0 до окна (не включая само окно); при окне
    7 дней подсвечиваются добавленные в день снимка и в течение
    шести предыдущих дней. Пустые/невалидные даты — не новая. Даты сравниваются срезами
    `[:10]` (обе UTC: sync пишет `added` UTC-датой, `fetched_at` —
    UTC ISO), как в `_snapshot_date_label`.
    """
    added10 = _valid_iso_date((added or "")[:10])
    fetched10 = _valid_iso_date((fetched_at or "")[:10])
    if not added10 or not fetched10:
        return False
    delta = (
        date.fromisoformat(fetched10) - date.fromisoformat(added10)
    ).days
    return 0 <= delta < NEW_MODEL_DAYS


def finish_context(pool: list[dict]) -> dict | None:
    """Герой лидера и диаграммы из полного пула (до сортировки).

    `pool` — строки rating_selection по месту (rank по возрастанию).
    """
    if not pool:
        return None
    rated_pool = [m for m in pool if m.get("ext_personal") is not None]
    if not rated_pool:
        return None
    leader = rated_pool[0]
    # Ничья — равенство балла (места rating_selection уникальны всегда).
    leaders = [m for m in rated_pool if m["ext_personal"] == leader["ext_personal"]]
    second = next(
        (m for m in rated_pool if m["ext_personal"] != leader["ext_personal"]),
        None,
    )
    if len(leaders) > 1:
        label = "01 / Лидеры общего рейтинга"
        gap_text = "Одинаковый итоговый балл: " + ", ".join(
            m.get("name") or m["id"] for m in leaders
        )
    else:
        label = "01 / Лидер общего рейтинга"
        if second is None:
            gap_text = None
        else:
            diff = leader["ext_personal"] - second["ext_personal"]
            second_name = second.get("name") or second["id"]
            if diff < 0.1:
                gap_text = f"Отрыв менее 0.1 балла от {second_name}"
            else:
                gap_text = (
                    f"На {diff:.1f} балла впереди {second_name}"
                )
    return {
        "label": label,
        "leaders": leaders,
        "leader": leader,
        "gap_text": gap_text,
        "charts": charts_context(pool),
    }


# ─── Диаграммы главной доски в стиле AA ─────────────────────────────────────
# Цвет = лаборатория: поля лаборатории в данных нет (models.yaml — только
# id/name/added), поэтому ключ выводится эвристикой по префиксу имени модели,
# неизвестные имена уходят в нейтральный fallback «other». Точные hex AA и
# правила палитры — в design.md change aa-style-home-charts.

LAB_PREFIXES = (
    ("claude", "anthropic", "Anthropic"),
    ("gpt", "openai", "OpenAI"),
    ("gemini", "google", "Google"),
    ("kimi", "kimi", "Kimi"),
    ("muse", "meta", "Meta"),
    ("qwen", "alibaba", "Alibaba"),
    ("grok", "spacexai", "SpaceXAI"),
    ("deepseek", "deepseek", "DeepSeek"),
    ("minimax", "minimax", "MiniMax"),
    ("mistral", "mistral", "Mistral"),
    ("glm", "zai", "Z AI"),
    ("solar", "upstage", "Upstage"),
)

LAB_LABELS = {key: label for _prefix, key, label in LAB_PREFIXES}
LAB_LABELS["other"] = "Прочие"

CHART_METRICS = (
    ("personal", "Итоговый балл", "ext_personal"),
    ("coding", "Программирование", "ext_coding"),
    ("knowledge", "Деловые задачи", "ext_knowledge"),
    ("general", "Знания и точность", "ext_general"),
)

CHART_TOP_N = 12


def lab_key_for_name(name: str | None) -> str:
    """Ключ лаборатории по префиксу имени модели; неизвестные — «other»."""
    lowered = (name or "").strip().lower()
    for prefix, key, _label in LAB_PREFIXES:
        if lowered.startswith(prefix):
            return key
    return "other"


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def charts_context(pool: list[dict]) -> dict | None:
    """Столбцы top-12 по каждой метрике + scatter (None — пул пуст)."""
    if not pool:
        return None
    metrics = []
    for key, label, field in CHART_METRICS:
        candidates = [m for m in pool if m.get(field) is not None]
        ordered = sorted(
            candidates,
            key=lambda m: (-float(m[field]), m.get("rank") or 0, m["id"]),
        )[:CHART_TOP_N]
        # Динамическая шкала набора: отступ 15% диапазона от экстремумов,
        # границы притянуты наружу к кратным 5 — различия в 1–2 балла видны.
        if ordered:
            values = [float(m[field]) for m in ordered]
            vmin, vmax = min(values), max(values)
            pad = 0.15 * (vmax - vmin)
            scale_lo = math.floor((vmin - pad) / 5) * 5
            scale_hi = math.ceil((vmax + pad) / 5) * 5
            if scale_hi <= scale_lo:
                scale_lo -= 5
                scale_hi += 5
        bars = []
        for m in ordered:
            value = float(m[field])
            clipped = min(100.0, max(0.0, value))
            height = min(
                100.0,
                max(0.0, 100.0 * (value - scale_lo) / (scale_hi - scale_lo)),
            )
            display_fixed = bool(
                m.get("ext_display_fixed") or m.get("ext_personal_fixed")
            )
            bars.append(
                {
                    "id": m["id"],
                    "name": m.get("name") or m["id"],
                    "value": value,
                    "value_int": int(round(clipped)),
                    "height": round(height, 2),
                    "score_text": format_external_score(
                        value,
                        fixed=(key == "personal" and display_fixed),
                    ),
                    "lab": lab_key_for_name(m.get("name") or m["id"]),
                    "frozen": bool(m.get("ext_frozen")),
                    "display_fixed": display_fixed,
                }
            )
        metrics.append({"key": key, "label": label, "bars": bars})
    return {"metrics": metrics, "scatter": scatter_context(pool)}


def scatter_context(pool: list[dict]) -> dict | None:
    """Scatter «балл vs цена» (SVG-строка) или None без единой blended-цены.

    Две оси — две независимые выборки моделей с положительной ценой:
    blended $/1M (серверная картинка по умолчанию) и цена задачи AA
    (клиентское перепроецирование в finish.js). Модель попадает в
    выборку только по своему значению > 0: наличие blended-цены не
    требуется для task-оси, наличие цены задачи — для blended-оси.
    В SVG эмитятся точки объединения выборок; task-only точки в
    серверной blended-картинке скрыты inline и показывает их только
    JS при переключении оси."""
    records: list[dict] = []
    for m in pool:
        personal = m.get("ext_personal")
        if personal is None:
            continue
        raw_price = m.get("ext_price")
        raw_task = m.get("ext_task_price")
        price = float(raw_price) if raw_price is not None else None
        task_price = float(raw_task) if raw_task is not None else None
        in_per1m = price is not None and price > 0
        in_task = task_price is not None and task_price > 0
        if not in_per1m and not in_task:
            continue
        records.append({
            "id": m["id"],
            "name": m.get("name") or m["id"],
            "price": price,
            "personal": float(personal),
            "lab": lab_key_for_name(m.get("name") or m["id"]),
            "frozen": bool(m.get("ext_frozen")),
            "display_fixed": bool(
                m.get("ext_display_fixed") or m.get("ext_personal_fixed")
            ),
            "task_price": task_price,
            "in_per1m": in_per1m,
            "in_task": in_task,
            "task_input_tokens": m.get("ext_task_input_tokens"),
            "task_output_tokens": m.get("ext_task_output_tokens"),
            "task_cost_effort": m.get("ext_task_cost_effort"),
            "effort_used": m.get("ext_effort_used"),
        })
    points = [r for r in records if r["in_per1m"]]
    if not points:
        return None

    # Pareto-фронтир: по возрастанию цены running-max балла (строго);
    # внутри одной цены фронтом может быть только лучшая точка группы.
    by_price = sorted(points, key=lambda p: (p["price"], -p["personal"], p["id"]))
    frontier_ids = set()
    run_max = None
    idx = 0
    while idx < len(by_price):
        j = idx
        while j < len(by_price) and by_price[j]["price"] == by_price[idx]["price"]:
            j += 1
        group = by_price[idx:j]
        best = max(p["personal"] for p in group)
        if run_max is None or best > run_max:
            frontier_ids.update(p["id"] for p in group if p["personal"] == best)
            run_max = best
        idx = j

    med_price = _median([p["price"] for p in points])
    med_personal = _median([p["personal"] for p in points])

    def _metric_domain(values, lim_cap):
        vmin = min(values)
        vmax = max(values)
        lo = math.floor(math.log10(vmin))
        hi = math.ceil(math.log10(vmax))
        if hi <= lo:
            hi = lo + 1
        lim_lo_m = min(lo, -2)
        lim_hi_m = math.log10(lim_cap) if vmax <= lim_cap else hi
        return lo, hi, lim_lo_m, lim_hi_m

    lo_log, hi_log, lim_lo, lim_hi = _metric_domain(
        [p["price"] for p in points], 20)
    y_max = max(10, math.ceil(max(p["personal"] for p in points) / 10) * 10)
    # Исходный вид — под данные, как раньше. Пределы отдаления шире него:
    # цена $0.01–$20 (лог. шкала не начинается с нуля), балл 0–100;
    # расширяются лишь когда данные сами выходят за эти границы.
    lim_y = max(100, y_max)
    task_points = [r for r in records if r["in_task"]]
    task_stats = None
    if task_points:
        t_lo, t_hi, t_lim_lo, t_lim_hi = _metric_domain(
            [p["task_price"] for p in task_points], 100)
        task_stats = {
            "lo": t_lo, "hi": t_hi, "lim_lo": t_lim_lo, "lim_hi": t_lim_hi,
            "med_price": _median([p["task_price"] for p in task_points]),
            "med_personal": _median([p["personal"] for p in task_points]),
        }

    width, height = 1000, 600
    left, right, top, bottom = 64, 20, 18, 52
    plot_w = width - left - right
    plot_h = height - top - bottom

    def x_of(price: float) -> float:
        return left + plot_w * (math.log10(price) - lo_log) / (hi_log - lo_log)

    def y_of(personal: float) -> float:
        return top + plot_h * (1 - personal / y_max)

    qx1, qy1 = x_of(med_price), y_of(med_personal)
    task_attrs = (
        f'data-task-count="{len(task_points)}" '
        f'data-pool-count="{len(points)}" '
        f'data-axis-title-per1m="Цена за 1M токенов (USD, логарифмическая шкала)" '
        f'data-axis-title-task="Стоимость задачи AA (USD, Intelligence Index, лог. шкала)" '
    )
    if task_stats:
        task_attrs += (
            f'data-task-x-lo="{task_stats["lo"]}" data-task-x-hi="{task_stats["hi"]}" '
            f'data-task-lim-x-lo="{task_stats["lim_lo"]}" '
            f'data-task-lim-x-hi="{task_stats["lim_hi"]!r}" '
            f'data-task-med-price="{task_stats["med_price"]!r}" '
            f'data-task-med-score="{task_stats["med_personal"]!r}" '
        )
    parts = [
        f'<svg class="aa-scatter-svg" viewBox="0 0 {width} {height}" '
        f'data-x-lo="{lo_log}" data-x-hi="{hi_log}" data-y-max="{y_max}" '
        f'data-lim-x-lo="{lim_lo}" data-lim-x-hi="{lim_hi!r}" data-lim-y-max="{lim_y}" '
        f'data-w="{width}" data-h="{height}" data-left="{left}" data-right="{right}" '
        f'data-top="{top}" data-bottom="{bottom}" '
        f'data-med-price="{med_price!r}" data-med-score="{med_personal!r}" '
        f'{task_attrs}'
        f'role="img" aria-label="Scatter итогового балла к цене: '
        f'{len(points)} моделей с известной ценой">'
    ]
    parts.append(
        f'<defs><clipPath id="scatter-clip">'
        f'<rect x="{left}" y="{top}" width="{plot_w}" height="{plot_h}"/>'
        f'</clipPath></defs><g clip-path="url(#scatter-clip)">'
    )
    parts.append(
        f'<g class="scatter-bg">'
        f'<rect class="scatter-quadrant" x="{left:.1f}" y="{top:.1f}" '
        f'width="{qx1 - left:.1f}" height="{qy1 - top:.1f}"/>'
        f'<line class="scatter-median scatter-median-v" x1="{qx1:.1f}" y1="{top:.1f}" '
        f'x2="{qx1:.1f}" y2="{top + plot_h:.1f}"/>'
        f'<line class="scatter-median scatter-median-h" x1="{left:.1f}" y1="{qy1:.1f}" '
        f'x2="{left + plot_w:.1f}" y2="{qy1:.1f}"/>'
        f'</g>'
    )
    parts.append('<g class="scatter-grid-layer">')
    tick_parts: list[str] = []
    # Шаг тиков Y — та же политика, что niceStep в finish.js: серверная
    # картинка и первый JS-рендер обязаны совпадать.
    _raw = y_max / 6
    _mag = 10 ** math.floor(math.log10(_raw))
    _norm = _raw / _mag
    y_step = next((m * _mag for m in (1, 2, 5, 10) if m >= _norm), 10 * _mag)
    _tick_val = 0.0
    while _tick_val <= y_max + 1e-9:
        y = y_of(_tick_val)
        parts.append(
            f'<line class="scatter-grid" x1="{left}" y1="{y:.1f}" '
            f'x2="{width - right}" y2="{y:.1f}"/>'
        )
        _label = f"{_tick_val:.0f}" if y_step >= 1 else str(round(_tick_val * 10) / 10)
        tick_parts.append(
            f'<text class="scatter-tick" x="{left - 10:.1f}" y="{y + 4:.1f}" '
            f'text-anchor="end">{_label}</text>'
        )
        _tick_val += y_step
    for k in range(int(lo_log), int(hi_log) + 1):
        x = x_of(10**k) if k != 0 else x_of(1.0)
        label_x = min(max(x, left + 24), width - 24)
        label = format_price(10**k)
        tick_parts.append(
            f'<text class="scatter-tick" x="{label_x:.1f}" y="{height - bottom + 24:.1f}" '
            f'text-anchor="middle">{html.escape(label)}</text>'
        )
    parts.append("</g>")
    frontier_points = [p for p in by_price if p["id"] in frontier_ids]
    if len(frontier_points) >= 2:
        line = " ".join(
            f"{x_of(p['price']):.1f},{y_of(p['personal']):.1f}"
            for p in frontier_points
        )
        parts.append(f'<polyline class="scatter-pareto" points="{line}"/>')
    for p in records:
        anchor_price = p["price"] if p["in_per1m"] else p["task_price"]
        cx, cy = x_of(anchor_price), y_of(p["personal"])
        price_text = (
            f"цена {format_price(p['price'])} за 1M токенов"
            if p["price"] is not None
            else "без цены за 1M токенов"
        )
        caption = (
            f"{p['name']} — балл {format_external_score(p['personal'], fixed=bool(p.get('display_fixed')))}, "
            f"{price_text}"
            + (" · больше не оценивается" if p["frozen"] else "")
        )
        frozen_attr = ' data-frozen="1"' if p["frozen"] else ""
        frontier_attr = ' data-frontier="1"' if p["id"] in frontier_ids else ""
        hidden_attr = "" if p["in_per1m"] else ' style="display:none"'
        price_value_attr = (
            f'data-price-value="{p["price"]!r}" ' if p["price"] is not None else ""
        )
        task_attr = ""
        if p["task_price"] is not None:
            task_attr += (
                f' data-task-cost-value="{p["task_price"]!r}"'
                f' data-task-cost="{format_price(p["task_price"])}"'
            )
            if p["task_input_tokens"] is not None or p["task_output_tokens"] is not None:
                task_attr += (
                    f' data-task-tokens="вход {format_token_count(p["task_input_tokens"])}'
                    f' · выход {format_token_count(p["task_output_tokens"])}"'
                )
            if p["task_cost_effort"]:
                task_attr += (
                    f' data-task-effort="{html.escape(p["task_cost_effort"], quote=True)}"'
                )
                if p["effort_used"] and p["task_cost_effort"] != str(p["effort_used"]).lower():
                    task_attr += (
                        ' data-task-effort-mismatch="1"'
                        f' data-task-effort-used="{html.escape(str(p["effort_used"]), quote=True)}"'
                    )
        parts.append(
            f'<a href="/model/{html.escape(p["id"], quote=True)}" '
            f'data-finish-id="{html.escape(p["id"], quote=True)}" '
            f'data-name="{html.escape(p["name"], quote=True)}" '
            f'data-score="{format_external_score(p["personal"], fixed=bool(p.get("display_fixed")))}" '
            f'data-score-value="{p["personal"]!r}" '
            f'data-price="{format_price(p["price"])}" '
            f'{price_value_attr}'
            f'data-lab="{p["lab"]}" data-lab-label="{html.escape(LAB_LABELS.get(p["lab"], p["lab"]), quote=True)}"'
            f'{task_attr}{frozen_attr}{frontier_attr}{hidden_attr} aria-label="{html.escape(caption, quote=True)}">'
            f'<title>{html.escape(caption)}</title>'
            f'<circle class="scatter-dot" cx="{cx:.1f}" cy="{cy:.1f}" r="7" '
            f'style="--lab:var(--lab-{p["lab"]})"/></a>'
        )
    parts.append("</g>")
    parts.append('<g class="scatter-ticks-layer">' + "".join(tick_parts) + "</g>")
    parts.append(
        f'<text class="scatter-axis-title" x="{left + plot_w / 2:.1f}" '
        f'y="{height - 8:.1f}" text-anchor="middle">'
        f'Цена за 1M токенов (USD, логарифмическая шкала)</text>'
    )
    parts.append(
        f'<text class="scatter-axis-title" transform="rotate(-90 20 {height / 2:.1f})" '
        f'x="20" y="{height / 2:.1f}" text-anchor="middle">Итоговый балл</text>'
    )
    parts.append("</svg>")

    labs_seen = []
    for p in sorted(records, key=lambda p: (-p["personal"], p["id"])):
        if p["lab"] not in labs_seen:
            labs_seen.append(p["lab"])
    return {
        "svg": "".join(parts),
        "count": len(points),
        "task_count": len(task_points),
        "frontier_count": len(frontier_ids),
        "labs": [
            {"key": key, "label": LAB_LABELS.get(key, key)} for key in labs_seen
        ],
        "sr_text": (
            f"Scatter: {len(points)} моделей с ценой от "
            f"{format_price(min(p['price'] for p in points))} до "
            f"{format_price(max(p['price'] for p in points))} за 1M токенов; "
            f"балл от {format_external_score(min(p['personal'] for p in points))} "
            f"до {format_external_score(max(p['personal'] for p in points))}"
        ),
    }


def rating_sort_context(state: dict | None = None) -> dict:
    """Контекст сортировки рейтинга: активный ключ и `sort_url(col)`.

    `sort_url` сохраняет прочие параметры страницы (фильтр, чипы, поиск) и
    переворачивает направление при повторном клике по активной колонке.
    """
    if state is None:
        state = rating_request_state()
    sort, direction = state["sort"], state["direction"]
    base = {
        key: value for key, value in request.args.items()
        # Смена сортировки возвращает на первую страницу (пагинация доски).
        if key not in ("sort", "dir", "page") and value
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
    sort_invalid = _raw_sort_invalid()
    base = {
        key: value for key, value in request.args.items()
        if value and not (key in ("sort", "dir") and sort_invalid)
    }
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
    """Блок «Как считается» строится из реестра бенчмарков и весов."""
    rows = []
    for key, (label, desc, _url, cat) in BENCHMARK_META.items():
        rows.append(
            f'<tr><td><a href="/methodology#bench-{key}">{label}</a></td>'
            f"<td>{desc}</td><td>{PERSONAL_WEIGHTS[key]}</td>"
            f"<td>{CATEGORY_LABELS[cat]}</td></tr>"
        )
    body = "\n".join(rows)
    return f"""<details class="about-block">
  <summary>Как считается итоговый балл?</summary>
  <div class="about-body">
    <p>{INDEX_NAME} — взвешенный результат публичных оценок
    Artificial Analysis по шкале 0–100. Каждая модель оценивается на её
    основной (headline) конфигурации.</p>
    <p>{STACK_SHORT}</p>
    <table class="about-table">
      <thead><tr><th scope="col">Бенчмарк</th><th scope="col">Что измеряет</th><th scope="col">Вес</th><th scope="col">Категория</th></tr></thead>
      <tbody>
        {body}
      </tbody>
    </table>
    <p>Вес Briefcase ({PERSONAL_WEIGHTS["aa_briefcase"]}) — фиксированный вес нашей формулы.
    AA публикует для Briefcase только Elo, поэтому его оценку 0–100 мы приближённо
    восстанавливаем из официального индекса AA и остальных оценок модели
    (residual-нормировка), чтобы шкалы были совместимы.
    Категории считаются взвешенно по своим бенчмаркам. Подробно:
    <a href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" target="_blank" rel="noopener">методология AA</a>.</p>
    <p>{EXCLUDED_SHORT}</p>
    <p>{PRICE_SHORT}
    Это list price за токены у провайдера по умолчанию со страницы AA;
    у open-weights моделей цена другого провайдера может отличаться.</p>
    <p>Балл со знаком «≈» измерен в другой версии AA —
    сравнивать его с текущими моделями можно лишь приблизительно.</p>
    <p><a href="/methodology">Подробная методика итогового балла</a> — категории простым языком и каждый бенчмарк подробно.</p>
  </div>
</details>"""


ABOUT_BLOCK = _about_block_html()


INDEX_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Benchmark{% endblock %}
{% block body_attrs %}{% if not read_only() %} data-live-search="local" data-live-param="q"{% endif %}{% endblock %}
{% block content %}
{% macro score_bar(value, color) %}
<span class="score-bar" style="--bar-color: {{ color }}" aria-hidden="true"><span class="score-fill" style="--score: {{ score_pct(value) }}%"></span></span>
{% endmacro %}
  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}
  <div class="alert alert-success" role="status"><span class="alert-text">{{ success }}</span></div>
  {% endif %}

  {% if finish %}
  <div class="finish-headrow">
    <h1>Рейтинг моделей</h1>
    {% if snapshot_date_label %}<span class="finish-date">Данные AA · <time datetime="{{ external_meta.fetched_at[:10] }}">{{ snapshot_date_label }}</time>{% if snapshot_dates_differ %} · проверка <time datetime="{{ external_meta.checked_at[:10] }}">{{ snapshot_check_label }}</time>{% endif %}{% if snapshot_aging_label %} <span class="snapshot-aging">{{ snapshot_aging_label }}</span>{% endif %}{% if aa_index_version %} · {{ index_name }} v{{ aa_index_version }}{% endif %}</span>{% endif %}
  </div>
  {% if snapshot_stale %}<div class="alert alert-error" role="alert">Синхронизация AA не проверяла данные с <time datetime="{{ external_meta.checked_at[:10] }}">{{ snapshot_check_label }}</time> — Требуется ручное вмешательство.</div>{% endif %}
  <section class="finish-hero" aria-label="Лидер рейтинга">
    <div class="finish-hero-top">
      <div class="finish-hero-id">
        <div class="finish-hero-label">{{ finish.label }}</div>
        <div class="finish-hero-name">{% for ld in finish.leaders %}<a href="/model/{{ ld.id }}">{{ ld.name }}</a>{% if ld.ext_frozen %} <span class="hint">Больше не оценивается{% if ld.external and ld.external.last_seen_at %} · последнее значение от {{ ld.external.last_seen_at[:10] }}{% endif %}</span>{% endif %}{% if not loop.last %}, {% endif %}{% endfor %}</div>
      </div>
      {% if finish.gap_text %}<div class="finish-hero-gap">{{ finish.gap_text }}</div>{% endif %}
      <div class="finish-score-wrap">
        <span class="finish-score">{{ format_external_score(finish.leader.ext_personal, fixed=finish.leader.ext_display_fixed) }}</span><span class="finish-score-den">/ 100</span>
        <div class="finish-score-label">Итоговый балл</div>
        {% if finish.leader.ext_briefcase_out_of_range %}<div class="hint">Briefcase вне шкалы, оценка ненадёжна</div>{% endif %}
      </div>
    </div>
  </section>
  {% if finish.charts %}
  <figure class="aa-chart-figure" data-charts-figure>
    <div class="aa-chart-head">
      <figcaption>Итоговые баллы · top-12</figcaption>
      <div class="aa-chart-switch" role="group" aria-label="Метрика диаграммы">
        {% for metric in finish.charts.metrics %}<button type="button" class="aa-chart-metric-btn{% if loop.first %} is-active{% endif %}" data-chart-metric="{{ metric.key }}" aria-pressed="{{ 'true' if loop.first else 'false' }}">{{ metric.label }}</button>{% endfor %}
      </div>
    </div>
    {% for metric in finish.charts.metrics %}
    <div class="aa-bars" data-chart-set="{{ metric.key }}"{% if not loop.first %} hidden{% endif %}>
      {% for b in metric.bars %}<div class="aa-col"><div class="aa-barwrap"><a class="aa-bar{% if b.frozen %} is-frozen{% endif %}" href="/model/{{ b.id }}" data-finish-id="{{ b.id }}" data-name="{{ b.name }}" data-score="{{ b.score_text }}" data-frozen="{{ '1' if b.frozen else '0' }}" style="--h: {{ b.height }}%; --lab: var(--lab-{{ b.lab }}); --lab-ink: var(--lab-{{ b.lab }}-ink)" aria-label="{{ b.name }} — {{ metric.label | lower }}: {{ b.score_text }} из 100{% if b.frozen %} · больше не оценивается{% endif %}" title="{{ b.name }} — {{ b.score_text }} из 100{% if b.frozen %} · больше не оценивается{% endif %}"><span class="aa-bar-value">{{ b.value_int }}</span></a></div><span class="aa-bar-name"><span>{{ b.name }}</span></span></div>{% endfor %}
    </div>
    {% endfor %}
    <p class="aa-chart-caption">Столбец — модель: число внутри — балл выбранной метрики, цвет — лаборатория. Нажмите, чтобы открыть страницу модели.</p>
  </figure>
  {% if finish.charts.scatter %}
  <figure class="aa-chart-figure" data-scatter-figure>
    <div class="aa-chart-head">
      <figcaption><span data-scatter-caption>Итоговый балл vs цена · {{ finish.charts.scatter.count }} моделей с ценой</span></figcaption>
      <div class="aa-scatter-controls" data-scatter-controls hidden>
        <button type="button" class="aa-scatter-ctl" data-scatter-zoom-in aria-label="Приблизить диаграмму" title="Приблизить">+</button>
        <button type="button" class="aa-scatter-ctl" data-scatter-zoom-out aria-label="Отдалить диаграмму" title="Отдалить">−</button>
        <button type="button" class="aa-scatter-ctl aa-scatter-reset" data-scatter-reset aria-label="Показать весь график" title="Весь график" hidden>Весь график</button>
      </div>
    </div>
    <div class="aa-scatter-legend">
      <span class="aa-scatter-legend-item"><i class="swatch-quadrant" aria-hidden="true"></i>Лучшее соотношение (выше медианного балла и дешевле медианной цены)</span>
      <span class="aa-scatter-legend-item"><i class="swatch-pareto" aria-hidden="true"></i>Pareto-фронтир</span>
      <span class="aa-scatter-legend-item" data-scatter-favorite-legend hidden><i class="dot swatch-favorite" aria-hidden="true"></i>В избранном</span>
      {% for lab in finish.charts.scatter.labs %}<span class="aa-scatter-legend-item"><i class="dot" style="--lab: var(--lab-{{ lab.key }})" aria-hidden="true"></i>{{ lab.label }}</span>{% endfor %}
    </div>
    {{ finish.charts.scatter.svg | safe }}
    <div class="aa-tooltip" data-scatter-tip hidden role="presentation"></div>
    <span class="visually-hidden">{{ finish.charts.scatter.sr_text }}</span>
    <p class="aa-chart-caption" data-scatter-hint hidden>Ctrl/Cmd + колесо или щипок — масштаб, перетаскивание — сдвиг, двойной клик — ближе.</p>
  </figure>
  {% endif %}
  {% endif %}
  {% endif %}

  <div class="controls">
    <div class="stats stats-summary"{% if not read_only() %} data-live-count{% endif %}>
      Моделей: <span{% if not read_only() %} data-live-count-value{% endif %}>{{ filtered_count }}</span>
    </div>
    {% if not read_only() %}
    <span class="visually-hidden" data-live-status role="status" aria-live="polite"></span>
    {% endif %}
    <div class="legend">0–100 · выше — лучше</div>
    {{ about_block | safe }}
    <form method="GET" action="/" class="search-form">
      <label class="filter-label" for="board-search">Поиск</label>
      <input id="board-search" type="search" name="q" value="{{ search_query }}" class="filter-search" placeholder="имя или id"{% if not read_only() %} data-live-input onchange="this.form.submit()"{% endif %}>
      <button type="button" class="btn btn-secondary" data-live-clear>Очистить поиск</button>
      {% if not read_only() %}<input type="hidden" name="sort" value="{{ sort }}"><input type="hidden" name="dir" value="{{ sort_dir }}">{% endif %}
    </form>
    {% if read_only() %}
    <div class="hide-toast" data-hide-toast role="status" hidden>
      <span data-hide-toast-text>Модель скрыта</span>
      <button type="button" class="btn btn-secondary btn-sm" data-hide-toast-undo>Вернуть</button>
    </div>
    {% endif %}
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
        <div class="compare-bar" data-compare-bar hidden>
          <span>Эталон: <span data-compare-name></span></span>
          <span class="compare-bar-note">Разница в баллах: модель в строке минус эталон. Плюс — выше, минус — ниже.</span>
          <span class="compare-bar-detail" data-compare-detail hidden>
            <label>Подробно с <select data-compare-second aria-label="Модель для подробного сравнения с эталоном"></select></label>
            <a class="btn btn-secondary" data-compare-open href="/compare">Подробное сравнение</a>
          </span>
          <button type="button" class="btn btn-secondary" data-compare-clear>Убрать сравнение</button>
        </div>
        <span class="visually-hidden" role="status" aria-live="polite" data-compare-status></span>
        <div class="scale-legend">Каждая шкала — от 0 до 100</div>
        <div class="sort-compact">
          <label>Сортировать по
            <select data-sort-select aria-label="Сортировать по">
              <option value="rank:asc"{% if sort == 'rank' %} selected{% endif %}>Место</option>
              <option value="name:asc"{% if sort == 'name' %} selected{% endif %}>Модель</option>
              <option value="personal:desc"{% if sort == 'personal' %} selected{% endif %}>Итоговый балл</option>
              <option value="coding:desc"{% if sort == 'coding' %} selected{% endif %}>Программирование</option>
              <option value="knowledge:desc"{% if sort == 'knowledge' %} selected{% endif %}>Деловые задачи</option>
              <option value="general:desc"{% if sort == 'general' %} selected{% endif %}>Знания и точность</option>
              <option value="price:asc"{% if sort == 'price' %} selected{% endif %}>$/1M</option>
              <option value="taskprice:asc"{% if sort == 'taskprice' %} selected{% endif %}>Цена за задачу</option>
            </select>
          </label>
          <button type="button" data-sort-dir aria-label="Направление сортировки">{% if sort_dir == 'asc' %}▲{% else %}▼{% endif %}</button>
        </div>
        <div class="table-wrap"{% if not read_only() %} data-live-table{% if not filtered_count %} hidden{% endif %}{% endif %}>
          <table>
            <thead>
              <tr>
                <th scope="col" data-sort-col="rank"{% if sort == 'rank' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('rank') }}" title="Сортировать по месту">#{% if sort == 'rank' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="name"{% if sort == 'name' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('name') }}" title="Сортировать по имени">Модель{% if sort == 'name' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="personal" class="personal-col num-col"{% if sort == 'personal' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('personal') }}" title="Сортировать по итоговому баллу">Итоговый балл{% if sort == 'personal' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="coding" class="num-col"{% if sort == 'coding' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('coding') }}" title="Сортировать по категории «Программирование»">Программирование{% if sort == 'coding' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="knowledge" class="num-col"{% if sort == 'knowledge' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('knowledge') }}" title="Сортировать по категории «Деловые задачи»">Деловые задачи{% if sort == 'knowledge' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="general" class="num-col"{% if sort == 'general' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('general') }}" title="Сортировать по категории «Знания и точность»">Знания и точность{% if sort == 'general' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="price"{% if sort == 'price' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %} class="num-col" data-col="price1m"><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('price') }}" title="Сортировать по blended-цене за 1M токенов (кэш/вход/выход 7:2:1)">$/1M{% if sort == 'price' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" data-sort-col="taskprice"{% if sort == 'taskprice' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %} class="num-col" data-col="pricetask"><a class="sort-link"{% if not read_only() %} data-live-link{% endif %} href="{{ sort_url('taskprice') }}" title="Сортировать по стоимости задачи Intelligence Index">$/task{% if sort == 'taskprice' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
                <th scope="col" class="row-actions-col"><span class="visually-hidden">Действия строки</span></th>
              </tr>
            </thead>
            <tbody>
              {% for m in models_pool %}
              <tr class="{{ ('top-%d' % medals[m.id]) if m.id in medals else '' }}{% if m.ext_frozen %} frozen-row{% endif %}" data-model-id="{{ m.id }}" data-search="{{ m.search_text }}" data-rank="{{ m.rank if m.rank is not none else '' }}" data-personal="{{ m.ext_personal if m.ext_personal is not none else '' }}" data-coding="{{ m.ext_coding if m.ext_coding is not none else '' }}" data-knowledge="{{ m.ext_knowledge if m.ext_knowledge is not none else '' }}" data-general="{{ m.ext_general if m.ext_general is not none else '' }}" data-price="{{ m.ext_price if m.ext_price is not none else '' }}" data-task-price="{{ m.ext_task_price if m.ext_task_price is not none else '' }}" data-frozen="{{ '1' if m.ext_frozen else '0' }}"{% if not read_only() %}{% if not m.matches_query or not m.in_page %} hidden{% endif %}{% endif %}>
                <td class="rank"><span class="rank-num">{{ ('%02d' % m.rank) if m.rank is not none else '—' }}</span></td>
                <td class="model-cell">
                  <div class="model-head">
                    <div class="model-name">
                      <a href="/model/{{ m.id }}" class="edit-link">{{ m.name }}</a>
                      {% if m.is_new %}<span class="new-model-badge"><svg class="new-model-badge-icon" viewBox="0 0 24 24" width="12" height="12" fill="currentColor" aria-hidden="true"><path d="M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z"/></svg>новое</span>{% endif %}
                      {% if m.ext_display_fixed %}<div class="hint">Больше не оценивается · версия {{ m.external.aa_index_version }}</div>{% elif m.ext_frozen %}<div class="hint">Больше не оценивается</div>{% endif %}
                    </div>
                  </div>
                </td>
                <td class="personal-cell"><span data-score-text>{{ format_external_score(m.ext_personal, fixed=m.ext_display_fixed) }}</span><span class="compare-gap" data-gap="personal"></span>{{ score_bar(m.ext_personal, 'var(--accent)') }}{% if m.ext_briefcase_out_of_range %}<span class="hint">Briefcase вне шкалы</span>{% endif %}</td>
                <td class="num-cell"><span class="num-label" aria-hidden="true">Код</span>{{ format_external_score(m.ext_coding) }}<span class="compare-gap" data-gap="coding"></span>{{ score_bar(m.ext_coding, 'var(--coding)') }}</td>
                <td class="num-cell"><span class="num-label" aria-hidden="true">Дела</span>{{ format_external_score(m.ext_knowledge) }}<span class="compare-gap" data-gap="knowledge"></span>{{ score_bar(m.ext_knowledge, 'var(--knowledge)') }}</td>
                <td class="num-cell"><span class="num-label" aria-hidden="true">Знания</span>{{ format_external_score(m.ext_general) }}<span class="compare-gap" data-gap="general"></span>{{ score_bar(m.ext_general, 'var(--general)') }}</td>
                <td class="num-cell" data-col="price1m"><span class="num-label" aria-hidden="true">$/1M</span>{{ format_price(m.ext_price) }}</td>
                <td class="num-cell" data-col="pricetask"><span class="num-label" aria-hidden="true">$/task</span>{{ format_price(m.ext_task_price) }}</td>
                <td class="row-actions">
                  {% if read_only() %}<button type="button" class="row-action-btn favorite-btn" data-favorite="{{ m.id }}" aria-pressed="false" aria-label="В избранное: {{ m.name }}" data-tip="В избранное" data-tip-off="В избранное" data-tip-on="Убрать из избранного" data-label-off="В избранное: {{ m.name }}" data-label-on="Убрать из избранного: {{ m.name }}"><svg class="favorite-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" aria-hidden="true"><path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z"/></svg><span class="row-action-label">Избранное</span></button>{% endif %}
                  <button type="button" class="row-action-btn compare-btn" data-compare="{{ m.id }}" aria-pressed="false" aria-label="Сравнивать остальные модели с {{ m.name }}" data-tip="Сравнивать остальные модели с {{ m.name }}"><svg class="compare-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"/><path d="M12 3v18"/><path d="M7 21h10"/><path d="m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/><path d="m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z"/></svg><span class="row-action-label">Эталон</span></button>
                  {% if read_only() %}<button type="button" class="row-action-btn hide-model-btn" data-hide-model="{{ m.id }}" aria-label="Скрыть модель {{ m.name }}" data-tip="Скрыть модель"><svg class="hide-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg><span class="row-action-label">Скрыть</span></button>{% endif %}
                </td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
        {% if board_pages > 1 %}
        <nav class="pagination board-pagination" data-board-pagination aria-label="Страницы рейтинга">
          {% if board_page > 1 %}<a href="{{ board_page_url(board_page - 1) }}" data-board-page-link data-board-page="{{ board_page - 1 }}" aria-label="Предыдущая страница">←</a>{% else %}<span class="pagination-arrow disabled" aria-disabled="true">←</span>{% endif %}
          {% for _n in board_page_items %}{% if _n is none %}<span class="pagination-ellipsis" aria-hidden="true">...</span>{% elif _n == board_page %}<span class="current" aria-current="page">{{ _n }}</span>{% else %}<a href="{{ board_page_url(_n) }}" data-board-page-link data-board-page="{{ _n }}">{{ _n }}</a>{% endif %}{% endfor %}
          {% if board_page < board_pages %}<a href="{{ board_page_url(board_page + 1) }}" data-board-page-link data-board-page="{{ board_page + 1 }}" aria-label="Следующая страница">→</a>{% else %}<span class="pagination-arrow disabled" aria-disabled="true">→</span>{% endif %}
        </nav>
        {% endif %}
        {% if not read_only() %}
        <div class="empty-state" data-live-empty="search"{% if filtered_count %} hidden{% endif %}>
          <span data-live-empty-text>{% if search_query %}Ничего не найдено по запросу «{{ search_query }}».{% else %}Ничего не найдено.{% endif %}</span>
          Сбросьте поиск, чтобы увидеть список.
          <button type="button" class="btn btn-secondary btn-sm" data-live-clear>Сбросить поиск</button>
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

METHODOLOGY_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Методика итогового балла — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block content %}
<div class="method-page">
  <h1>Как считается итоговый балл</h1>
  <p class="method-lead">Итоговый балл — взвешенный результат публичных оценок
  Artificial Analysis по шкале 0–100. Это рейтинг языковых моделей для
  программиста: балл перевзвешен под повседневную разработку — мобильную
  (Android, Kotlin, Java), веб и backend (Java, Spring, PostgreSQL),
  сервисы на Go, настольные приложения под Windows и служебные скрипты, —
  где кодинг важнее науки и общих знаний. Каждая модель оценивается на одной
  конфигурации усилия (effort): все подоценки берутся из одного снимка
  страницы AA. Подробно о методологии AA —
  <a href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" target="_blank" rel="noopener">методология AA</a>.</p>

  <h2 id="method-stack">Почему {{ index_name }}, а не официальный AA Index</h2>
  <p>{{ stack_description }}</p>
  <table class="about-table">
    <thead><tr><th scope="col">Направление разработки</th><th scope="col">Что внутри</th><th scope="col">Категории балла</th></tr></thead>
    <tbody>
      {% for d in stack_directions %}<tr><td>{{ d.label }}</td><td>{{ d.detail }}</td><td>{{ d.cat_labels }}</td></tr>{% endfor %}
    </tbody>
  </table>

  <h2 id="method-index-name">Имя индекса и его версия</h2>
  <p>{{ index_name_description }}</p>
  <p>{{ fixed_score_description }}</p>

  <h2>Формула и веса</h2>
  <p>Балл — взвешенная сумма оценок бенчмарков с ненулевым весом. Категории —
  те же оценки, перенормированные внутри своей группы весов.</p>
  <table class="about-table">
    <thead><tr><th scope="col">Бенчмарк</th><th scope="col">Что измеряет</th><th scope="col">Вес</th><th scope="col">Категория</th></tr></thead>
    <tbody>
      {% for b in benchmarks %}<tr><td><a href="#bench-{{ b.key }}">{{ b.label }}</a></td><td>{{ b.desc }}</td><td>{{ b.weight }}</td><td>{{ b.cat_label }}</td></tr>{% endfor %}
    </tbody>
  </table>

  <h2>Категории</h2>
  {% for cat in categories %}
  <section class="card method-cat">
    <h3>{{ cat.label }} · {{ cat.weight }} из 100</h3>
    <p>{{ cat.desc }}</p>
    <p class="hint">Включает: {% for b in cat.benchmarks %}{{ b.label }} ({{ b.weight }}){% if not loop.last %}, {% endif %}{% endfor %}</p>
  </section>
  {% endfor %}

  <h2>Бенчмарки подробно</h2>
  {% for b in benchmarks %}
  <section class="card method-bench" id="bench-{{ b.key }}">
    <h3>{{ b.label }} <span class="hint">вес {{ b.weight }} · {{ b.cat_label }}</span></h3>
    <p><strong>Что измеряет.</strong> {{ b.what }}</p>
    <p><strong>Как устроен.</strong> {{ b.how }}</p>
    <p><a href="{{ b.url }}" target="_blank" rel="noopener">{{ b.link_label }}</a></p>
  </section>
  {% endfor %}

  <h2 id="method-excluded">Что сознательно не вошло в балл</h2>
  <table class="about-table">
    <thead><tr><th scope="col">Исключено</th><th scope="col">Вес у AA</th><th scope="col">Состав</th><th scope="col">Почему исключено</th></tr></thead>
    <tbody>
      {% for e in excluded_evaluations %}<tr><td>{{ e.label }}</td><td>{{ e.aa_weight }}%</td><td>{{ e.composition }}</td><td>{{ e.reason }}</td></tr>{% endfor %}
    </tbody>
  </table>
  <p>{{ excluded_residual_note }}</p>

  <h2 id="method-price">Цена: blended за 1M токенов</h2>
  <p>{{ price_description }}</p>
  {% for ex in price_examples %}<p>{{ ex.text }}</p>{% endfor %}
  {% for caveat in price_caveats %}<p>{{ caveat }}</p>{% endfor %}
  <h3 id="method-task-price">Цена за задачу AA</h3>
  {% for caveat in price_task_caveats %}<p>{{ caveat }}</p>{% endfor %}

  <h2>Нюансы формулы</h2>
  <h3>AA-Briefcase: восстановление оценки</h3>
  <p>AA публикует для Briefcase только Elo, а не оценку 0–100. Поэтому мы
  восстанавливаем её из официального индекса AA и остальных оценок модели
  (остаточная нормировка): известный вклад остальных бенчмарков вычитается
  из индекса, остаток делится на вес Briefcase. Если восстановленное значение
  выходит за шкалу 0–100, модель на доске помечается «Briefcase вне шкалы» —
  такая деловая категория менее надёжна.</p>
  <h3>Effort: одна конфигурация на модель</h3>
  <p>Все подоценки берутся из одного старшего доступного effort на странице AA.
  Смешивать оценки разных усилий нельзя: это разные режимы работы модели.
  На странице каждой модели effort указан явно.</p>
  <h3>Версии запинены</h3>
  <p>Версия индекса AA (v{{ aa_index_version }}) и версии счётных метрик
  закреплены в синхронизации. Если AA меняет индекс, веса или версии метрик,
  синхронизация останавливается, а сайт продолжает показывать последний
  успешный снимок — до ручного обновления. После принятия новой версии AA
  модели, не попавшие в новый набор бенчмарков, остаются в рейтинге
  с зафиксированной оценкой своей версии. Дата снимка в шапке доски
  показывает свежесть данных; при остановленной синхронизации на доске
  появляется красное предупреждение.</p>
  <h3>Почему в рейтинге не все модели AA</h3>
  <p>В итоговый балл попадают только модели с полным набором подоценок текущего
  набора бенчмарков: без какой-либо оценки итоговый балл посчитать нельзя.
  Сейчас таких моделей {{ rated_count }}. Остальные подтянутся автоматически,
  когда AA добавит недостающие оценки.</p>

  <p class="hint">Данные AA{% if snapshot_date_label %} от <time datetime="{{ external_meta.fetched_at[:10] }}">{{ snapshot_date_label }}</time>{% endif %}{% if snapshot_dates_differ %} · последняя проверка <time datetime="{{ external_meta.checked_at[:10] }}">{{ snapshot_check_label }}</time>{% endif %} · {{ index_name }} v{{ aa_index_version }}</p>
</div>
{% endblock %}
"""


CHANGELOG_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Изменения версий — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block content %}
<div class="method-page">
  <h1>Изменения версий</h1>
  <p class="method-lead">Текущая версия — {{ app_version() }}. Ниже — что менялось в каждой версии, начиная с последней: этой и предыдущих. Показаны только изменения, видимые пользователю. Тот же список опубликован релизами на <a href="https://github.com/dziominpavel/Benchmark/releases" target="_blank" rel="noopener">GitHub</a>.</p>
  {% for rel in releases %}
  <section class="card changelog-release" id="{{ rel.anchor }}">
    <h2>{{ rel.heading }}{% if rel.date_label %} <span class="hint">{{ rel.date_label }}</span>{% endif %}{% if rel.is_current %} <span class="hint">(текущая версия)</span>{% endif %}</h2>
    {% for block in rel.blocks %}
    <h3>{{ block.label }}</h3>
    <ul>
      {% for item in block.entries %}<li>{{ item }}</li>{% endfor %}
    </ul>
    {% endfor %}
  </section>
  {% else %}
  <p class="empty-state">Список изменений пока недоступен.</p>
  {% endfor %}
</div>
{% endblock %}
"""


OFFERS_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Предложения — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block nav_providers_attrs %} class="is-active" aria-current="page"{% endblock %}
{% block content %}
<div class="offers-page" id="offers-root">
  <h1>Предложения</h1>
  <p class="section-tabs"><a href="/offers" class="is-active" aria-current="page">Цены</a><a href="/routers">Список провайдеров</a></p>
  <p class="method-lead">Модели главной доски с лучшими маршрутами у шлюзов-агрегаторов, бесплатные доступы и полный каталог цен — на текущий момент. Цены обновляются ежедневно по каталогам провайдеров; строка показывает лучший доступ, остальные шлюзы раскрываются в строке.</p>
  {% if fetched_label %}<p class="hint">Данные на {{ fetched_label }} · обновляются ежедневно</p>{% endif %}
  <form class="controls offers-controls" method="get" action="/offers" id="offers-form" data-offers-mode="{{ mode }}" data-offers-full="{{ '1' if mode == 'all' else '0' }}" data-offers-facets="{{ facets_json }}">
    <div class="offers-dock-main">
      <div class="offers-modes" role="radiogroup" aria-label="Режим каталога">
        {% for m in modes %}<label class="offers-mode-seg"><input type="radio" name="mode" value="{{ m.key }}"{{ ' checked' if mode == m.key }}><span>{{ m.label }}</span><span class="offers-seg-count" data-mode-count="{{ m.key }}">{{ facets[m.key].total }}</span></label>{% endfor %}
      </div>
      <label class="offers-search"><span class="visually-hidden">Поиск по имени модели</span><input type="search" name="q" value="{{ q }}" placeholder="Поиск модели" autocomplete="off"></label>
      <p class="offers-count" id="offers-count" aria-live="polite">Показано {{ shown }} из {{ total }}</p>
    </div>
    <div class="offers-dock-refine">
      <div class="offers-gateways" role="group" aria-labelledby="offers-gateways-label">
        <span class="offers-refine-label" id="offers-gateways-label">Шлюзы</span>
        <div class="offers-chip-row">
          {% for p in providers %}<label class="offers-chip"><input type="checkbox" name="provider" value="{{ p.key }}"{{ ' checked' if p.key in provider_list }}><span class="offers-chip-label">{{ p.label }}</span><span class="offers-chip-count" data-provider-count="{{ p.key }}">{{ facets[mode].providers[p.key] }}</span></label>{% endfor %}
        </div>
      </div>
      <div class="offers-switches">
        <label class="offers-switch"><input type="checkbox" name="offers" value="1"{{ ' checked' if offers_only }}><span class="offers-switch-track" aria-hidden="true"><span class="offers-switch-thumb"></span></span><span>Только предложения</span></label>
        <label class="offers-switch"><input type="checkbox" name="fee" value="1"{{ ' checked' if fee_on }}><span class="offers-switch-track" aria-hidden="true"><span class="offers-switch-thumb"></span></span><span>Цена с комиссией</span></label>
      </div>
    </div>
    <input type="hidden" name="sort" value="{{ sort }}">
    <input type="hidden" name="dir" value="{{ sort_dir }}">
    <noscript><style>.offers-apply { display: inline-flex; }</style></noscript>
    <button class="btn btn-sm offers-apply" type="submit">Применить</button>
    <div class="offers-active" id="offers-active" data-offers-active{{ ' hidden' if not active_filters }}>
      <span class="offers-refine-label">Выбрано</span>
      {% for f in active_filters %}<a class="offers-active-chip" href="{{ f.url }}" data-offers-remove="{{ f.key }}"{% if f.value %} data-offers-value="{{ f.value }}"{% endif %}><span class="offers-active-chip-text">{{ f.label }}</span><span class="offers-chip-x" aria-hidden="true">×</span></a>{% endfor %}
      <a class="offers-reset" href="{{ reset_url }}" data-offers-reset>Сбросить фильтры</a>
    </div>
  </form>
  {% if mode == 'my' and has_data %}<p class="hint offers-note">Моделей доски без доступного маршрута: {{ board_without }} из {{ board_total }}</p>{% endif %}
  <p class="hint" id="offers-hidden-line" hidden>Скрыто моделей: <span id="offers-hidden-count">0</span> · <label><input type="checkbox" id="offers-show-hidden"> Показать скрытые</label></p>
  {% if rows %}
  <div class="table-wrap" id="offers-table-wrap"{% if not shown %} hidden{% endif %}>
  <table class="about-table offers-table" id="offers-table">
    <thead><tr>
      <th scope="col" data-sort-col="name"{% if sort == 'name' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link" href="{{ sort_url('name') }}" title="Сортировать по имени">Модель{% if sort == 'name' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a> <span class="offer-ext offer-ext-legend" title="↗ — у модели есть страница на шлюзе с лучшей ценой" aria-hidden="true">↗</span></th>
      <th scope="col" data-sort-col="personal" class="num-col"{% if sort == 'personal' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link" href="{{ sort_url('personal') }}" title="Сортировать по итоговому баллу">Итоговый балл{% if sort == 'personal' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
      <th scope="col">Лучший доступ</th>
      <th scope="col" data-sort-col="price" class="num-col"{% if sort == 'price' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link" href="{{ sort_url('price') }}" title="Сортировать по blended-цене">Blended $/1M{% if sort == 'price' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
      <th scope="col">Вход / выход / кэш</th>
      <th scope="col" data-sort-col="discount"{% if sort == 'discount' %} aria-sort="{{ 'ascending' if sort_dir == 'asc' else 'descending' }}"{% endif %}><a class="sort-link" href="{{ sort_url('discount') }}" title="Сортировать по размеру скидки">Предложение{% if sort == 'discount' %}<span class="sort-arrow" aria-hidden="true">{{ '▲' if sort_dir == 'asc' else '▼' }}</span>{% endif %}</a></th>
    </tr></thead>
    <tbody>
    {% for r in rows %}
      <tr class="offer-row"{% if not r.matches %} hidden{% endif %} data-group-key="{{ r.key }}" data-name="{{ r.search_text }}" data-title="{{ r.title_lower }}" data-free="{{ '1' if r.is_free else '0' }}" data-offer="{{ '1' if r.is_offer else '0' }}" data-providers="{{ r.provider_keys }}" data-price="{{ r.best_blended }}" data-price-fee="{{ r.effective_blended }}" data-best="{{ r.best_provider }}" data-best-fee="{{ r.effective_provider }}" data-best-label="{{ r.catalog_best_label }}" data-best-label-fee="{{ r.effective_best_label }}" data-price-label="{{ r.catalog_price_label }}" data-price-label-fee="{{ r.effective_price_label }}" data-breakdown="{{ r.catalog_breakdown }}" data-breakdown-fee="{{ r.effective_breakdown }}" data-discount="{{ r.discount_pct_raw }}" data-board="{{ r.board_slug or '' }}" data-personal="{{ r.board_personal if r.board_personal is not none else '' }}" data-rank="{{ r.board_rank if r.board_rank is not none else '' }}" data-paid="{{ r.paid_blended if r.paid_blended is not none else '' }}" data-board-price="{{ r.board_price if r.board_price is not none else '' }}">
        <td>{% if r.url %}<a class="offer-model-link" href="{{ r.url }}" target="_blank" rel="noopener" title="Страница модели на {{ r.url_provider }}">{{ r.name }}<span class="offer-ext" aria-hidden="true">↗</span></a>{% else %}<span class="offer-model-name">{{ r.name }}</span>{% endif %}<button type="button" class="row-action-btn hide-model-btn offer-hide-btn" data-hide-offer="{{ r.key }}" aria-label="Скрыть модель {{ r.name }}" data-tip="Скрыть модель"><svg class="hide-icon" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg></button>{% if r.other_providers %}
          <details class="offer-more"><summary>{{ r.other_providers_label }}</summary><ul>{% if r.effective_provider != r.best_provider %}<li class="offer-catalog-best-li" data-provider="{{ r.best_provider }}" hidden>{{ r.catalog_best_label }} — {{ r.catalog_price_label }} <span class="hint">(каталоговая цена)</span></li>{% endif %}{% for p in r.other_providers %}<li data-provider="{{ p.key }}">{% if p.url %}<a class="offer-more-link" href="{{ p.url }}" target="_blank" rel="noopener" title="Страница модели на {{ p.label }}">{{ p.label }} — {{ p.blended_label }} <span class="hint">({{ p.id }})</span><span class="offer-ext" aria-hidden="true">↗</span></a>{% else %}{{ p.label }} — {{ p.blended_label }} <span class="hint">({{ p.id }})</span>{% endif %}</li>{% endfor %}</ul></details>{% endif %}
        </td>
        <td class="offer-score-cell">{% if r.board_personal is not none %}<span class="offer-score">{{ r.score_label }}</span>{% if r.rank_label %} <span class="offer-rank" title="Место на главной доске">{{ r.rank_label }}</span>{% endif %}{% else %}<span class="hint">—</span>{% endif %}</td>
        <td class="offer-best">{{ r.best_label_display }}</td>
        <td><span class="offer-price-value">{{ r.price_label_display }}</span>{% if r.saving_label %} <span class="hint offer-saving">({{ r.saving_label }})</span>{% endif %}</td>
        <td class="offer-breakdown">{{ r.breakdown_display }}</td>
        <td>{% if r.is_free %}<span class="offer-badge offer-badge-free">FREE</span>{% endif %}{% if r.discount_pct %}<span class="offer-badge">скидка {{ r.discount_pct }}%</span>{% endif %}{% if r.drop_pct %}<span class="offer-badge">подешевело на {{ r.drop_pct }}% за неделю</span>{% endif %}{% if r.is_new %}<span class="offer-badge offer-badge-new">новое</span>{% endif %}</td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
  </div>
  {% endif %}
  {% if has_data %}
  <p class="empty-state" data-offers-empty{% if shown %} hidden{% endif %}>Ничего не нашлось по выбранным фильтрам.</p>
  {% else %}
  <p class="empty-state">Данные предложений ещё не синхронизированы. Загляните позже — каталоги шлюзов обновляются ежедневно.</p>
  {% endif %}
  <p class="hint">Blended — средневзвешенная цена за 1M токенов (кэш : вход : выход = 7:2:1), как в колонке «$/1M» главной доски. Бесплатные модели могут иметь рейт-лимиты источника. Batch- и fast-тарифы, региональные цены и не-текстовые модели в список не попадают. Переключатель «Цена с комиссией» пересчитывает лучшего шлюза с комиссией пополнения из реестра шлюзов.</p>
  <h2>Подписки и промо</h2>
  {% if subscriptions %}
  {% for s in subscriptions %}
  <section class="card"><h3>{{ s.provider }} — {{ s.title }}</h3><p>{{ s.condition }}</p>{% if s.valid_until_label %}<p class="hint">до {{ s.valid_until_label }}</p>{% endif %}{% if s.note %}<p class="hint">{{ s.note }}</p>{% endif %}{% if s.url %}<p><a href="{{ s.url }}" target="_blank" rel="noopener">Источник</a></p>{% endif %}</section>
  {% endfor %}
  {% else %}
  <p class="hint">Активных подписочных промо сейчас нет.</p>
  {% endif %}
</div>
{% endblock %}
"""


PROVIDERS_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Провайдеры — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block nav_providers_attrs %} class="is-active" aria-current="page"{% endblock %}
{% block content %}
<div class="providers-page" id="providers-root">
  <h1>Провайдеры</h1>
  <p class="method-lead">Цены моделей и список шлюзов, через которые их можно купить: подключённые к ежедневному синку цен, пополняемые без синка, self-hosted и умные роутеры.</p>
  <section class="card">
    <h2><a href="/offers">Цены и предложения</a></h2>
    <p>Лучшие маршруты к моделям главной доски у шлюзов-агрегаторов: Personal, лучший шлюз и цена по нему, бесплатные доступы и полный каталог. Цены обновляются ежедневно по каталогам провайдеров.</p>
    {% if stats %}<p class="hint">{{ stats.prices_line }}</p>{% endif %}
  </section>
  <section class="card">
    <h2><a href="/routers">Список провайдеров</a></h2>
    <p>Реестр шлюзов по классам биллинга: подключённые к синку с метриками покрытия доски и комиссией пополнения, пополняемые без синка, self-hosted на свои ключи и умные роутеры.</p>
    {% if stats %}<p class="hint">{{ stats.providers_line }}</p>{% endif %}
  </section>
</div>
{% endblock %}
"""


ROUTERS_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Шлюзы — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block nav_providers_attrs %} class="is-active" aria-current="page"{% endblock %}
{% block content %}
<div class="routers-page" id="routers-root">
  <h1>Список провайдеров</h1>
  <p class="section-tabs"><a href="/offers">Цены</a><a href="/routers" class="is-active" aria-current="page">Список провайдеров</a></p>
  <p class="method-lead">Куда можно пополнить счёт и пользоваться моделями: шлюзы, подключённые к ежедневному синку цен, пополняемые без синка, self-hosted прокси на свои ключи и умные роутеры, выбирающие модель на запрос. Цены подключённых шлюзов — на странице «Предложения».</p>
  {% if not has_data %}<p class="hint">Снапшот предложений ещё не синхронизирован — метрики подключённых шлюзов появятся после первой синхронизации.</p>{% endif %}
  {% for section in sections %}
  <h2>{{ section.heading }}</h2>
  {% for e in section.entries %}
  <section class="card gateway-card" data-gateway-key="{{ e.key }}" data-gateway-class="{{ e.class }}">
    <h3>{% if e.url %}<a href="{{ e.url }}" target="_blank" rel="noopener">{{ e.label }}</a>{% else %}{{ e.label }}{% endif %}</h3>
    {% if e.class_badge %}<p class="hint">{{ e.class_badge }}</p>{% endif %}
    {% if e.metrics %}<p>{{ e.metrics }}</p>{% endif %}
    {% if e.fee_line %}<p class="hint">{{ e.fee_line }}</p>{% endif %}
    {% if e.free_note %}<p class="hint">Бесплатно: {{ e.free_note }}</p>{% endif %}
    {% if e.note %}<p>{{ e.note }}</p>{% endif %}
  </section>
  {% endfor %}
  {% endfor %}
</div>
{% endblock %}
"""


COMPARE_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Сравнение моделей — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
{% block body_attrs %} data-compare-page{% endblock %}
{% block compare_script %}<script src="/static/js/compare.js" defer></script>{% endblock %}
{% block content %}
<div class="compare-page">
  <h1>Сравнение моделей</h1>
  <form class="compare-controls" data-compare-form method="get" action="/compare">
    <div class="compare-control">
      <label for="compare-a">Первая модель</label>
      <select id="compare-a" name="a" data-compare-select-a>
        {% for o in compare_options %}<option value="{{ o.id }}">{{ '%02d' % o.rank }} · {{ o.name }}</option>{% endfor %}
      </select>
    </div>
    <button type="button" class="compare-swap" data-compare-swap aria-label="Поменять модели местами">↔</button>
    <div class="compare-control">
      <label for="compare-b">Вторая модель</label>
      <select id="compare-b" name="b" data-compare-select-b>
        {% for o in compare_options %}<option value="{{ o.id }}">{{ '%02d' % o.rank }} · {{ o.name }}</option>{% endfor %}
      </select>
    </div>
  </form>
  <div class="compare-state card" data-compare-state hidden>
    <p>Выберите две разные модели в списках выше — здесь появится разбор по бенчмаркам.</p>
  </div>
  <div data-compare-result></div>
  <noscript>
    <div class="card compare-noscript">
      <h2>Сравнение требует JavaScript</h2>
      <p>Детальный разбор пары моделей по бенчмаркам строится прямо в браузере. Включите JavaScript или откройте страницу модели из списка ниже.</p>
      <details>
        <summary>Все оценённые модели</summary>
        <ul class="compare-noscript-list">
          {% for o in compare_options %}<li><a href="/model/{{ o.id }}">{{ '%02d' % o.rank }} · {{ o.name }}</a></li>{% endfor %}
        </ul>
      </details>
    </div>
  </noscript>
  {{ compare_island | safe }}
</div>
{% endblock %}
"""


MODEL_TEMPLATE = """{% extends "shell.html" %}
{% block title %}{{ detail.name }} — Benchmark{% endblock %}
{% block nav_attrs %}{% endblock %}
{% block brand_back %}<a class="brand-back" href="/" data-brand-back aria-label="Назад" title="Назад"><svg class="brand-back-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg><span class="brand-back-label">Назад</span></a>{% endblock %}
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
    {% if detail.external.frozen %}<div class="hint">Больше не оценивается · последнее значение от {{ last_seen_label if last_seen_label else 'дата неизвестна' }} · версия индекса {{ detail.external.aa_index_version }}</div>{% endif %}
    {% if detail.external.display_fixed %}<div class="hint">Балл измерен по версии {{ detail.external.aa_index_version }}: сравнение с текущими моделями приблизительное.</div>{% endif %}
    <div class="profile-hero">
      <div class="profile-hero-score">
        {% if personal_rank %}<div class="finish-hero-label">Место {{ '%02d' % personal_rank }} из {{ personal_pool_size }} оценённых</div>{% endif %}
        <div><span class="finish-score">{{ format_external_score(detail.external.personal, fixed=detail.external.display_fixed) }}</span><span class="finish-score-den">/ 100</span></div>
        <div class="finish-score-label">Итоговый балл</div>
        {% if detail.external.briefcase_out_of_range %}<div class="hint">Briefcase вне шкалы, оценка ненадёжна</div>{% endif %}
        <span class="score-bar tall" style="--bar-color: var(--accent)" aria-hidden="true"><span class="score-fill" style="--score: {{ score_pct(detail.external.personal) }}%"></span></span>
      </div>
      <div class="profile-hero-cats">
        {% for cat in category_rows %}
        <div class="profile-cat-row">
          <span class="profile-cat-name">{{ cat.label }}{% if cat.contrib is not none %} <span class="profile-cat-contrib">+{{ format_external_score(cat.contrib) }} к итогу</span>{% endif %}</span>
          <span class="profile-cat-value">{{ format_external_score(detail.external.categories[cat.key]) }}</span>
          <span class="score-bar tall" style="--bar-color: {{ cat.var }}" aria-hidden="true"><span class="score-fill" style="--score: {{ score_pct(detail.external.categories[cat.key]) }}%"></span></span>
          {% if cat.key == 'knowledge' and detail.external.briefcase_out_of_range %}<span class="hint">Briefcase вне шкалы, оценка ненадёжна</span>{% endif %}
        </div>
        {% endfor %}
      </div>
    </div>
    <div class="hint">Официальный AA Index: {{ detail.external.aa_index }}{% if detail.external.effort_used and detail.external.effort_used != 'headline' %} · effort: {{ detail.external.effort_used }}{% endif %} · {{ index_name }} v{{ detail.external.aa_index_version or external_meta.aa_index_version }} · снимок {{ external_meta.fetched_at[:10] if external_meta.fetched_at else '—' }}</div>
    {% if detail.external.progress_index is not none %}<div class="hint">Progress Index v{{ detail.external.progress_index_version }} (сквозная шкала AA для сравнения моделей разных лет): {{ format_progress(detail.external.progress_index) }}</div>{% endif %}
    {% if detail.external.task_price is not none %}<div class="hint">Цена за задачу: {{ format_price(detail.external.task_price) }} · токены на задачу: вход {{ format_token_count(detail.external.task_input_tokens) }} · выход {{ format_token_count(detail.external.task_output_tokens) }}{% if detail.external.task_cost_effort and detail.external.task_cost_effort != detail.external.effort_used and detail.external.effort_used != 'headline' %} · effort оценки задачи у AA: {{ detail.external.task_cost_effort }} (у балла: {{ detail.external.effort_used }}){% endif %}</div>{% endif %}
    {% if compare_options %}
    <form class="compare-entry" method="get" action="/compare">
      <span class="compare-entry-title">Сравнить с другой моделью</span>
      <input type="hidden" name="a" value="{{ detail.id }}">
      <label class="visually-hidden" for="compare-with">Модель для сравнения с {{ detail.name }}</label>
      <select id="compare-with" name="b">
        {% for o in compare_options %}<option value="{{ o.id }}">{{ '%02d' % o.rank }} · {{ o.name }}</option>{% endfor %}
      </select>
      <button type="submit" class="btn btn-secondary">Сравнить</button>
    </form>
    {% endif %}
    <h3>Из чего сложился балл</h3>
    <div class="weights-caption">Вес тестов в итоговом балле</div>
    <p class="weights-hint">Шире фрагмент — больше вес. Полосы у названий ниже показывают оценки из 100.</p>
    <div class="weights-ruler" aria-hidden="true">
      {% for _gk, _gl, _items in benchmark_groups %}{% for b in _items %}<i data-bench-key="{{ b.key }}" data-num="{{ b.num }}" data-name="{{ b.label }}" data-weight="{{ b.weight }}" class="cat-{{ b.category }}" style="--weight: {{ b.weight }}" title="{{ b.label }}"></i>{% endfor %}{% endfor %}
    </div>
    <div class="weights-legend">
      {% for cat in category_rows %}<span><i class="cat-{{ cat.key }}"></i>{{ cat.label }}</span>{% endfor %}
    </div>
    <div class="weights-active" data-weights-active aria-live="polite"></div>
    {% for cat_key, cat_label, cat_items in benchmark_groups %}
    <h4 class="bench-group-title">{{ cat_label }}{% if group_contribs[cat_key] is not none %} <span class="bench-group-contrib" style="color: var(--{{ cat_key }})"><span class="contrib-num">+{{ format_external_score(group_contribs[cat_key]) }}</span><span class="bench-contrib-label"> к итогу</span></span>{% endif %}</h4>
    <ul class="bench-list">
      {% for b in cat_items %}
      <li class="cat-{{ b.category }}" data-bench-key="{{ b.key }}" data-num="{{ b.num }}" data-name="{{ b.label }}" data-weight="{{ b.weight }}">
        <span class="bench-name"><span class="bench-num" aria-hidden="true">{{ '%02d' % b.num }}</span> <a href="/methodology#bench-{{ b.key }}">{{ b.label }}</a></span>
        <span class="bench-weight">Вес {{ b.weight }}{% if b.note %} · {{ b.note }}{% endif %}</span>
        <span class="bench-value">{{ format_external_score(b.value) if b.value is not none else b.missing_label }}{% if b.contrib is not none %}<span class="bench-contrib"><span class="contrib-num">+{{ format_external_score(b.contrib) }}</span><span class="bench-contrib-label"> к итогу</span></span>{% endif %}</span>
        {% if b.value is not none %}<span class="score-bar" style="--bar-color: var(--{{ b.category }})" aria-hidden="true"><span class="score-fill" style="--score: {{ score_pct(b.value) }}%"></span></span>{% endif %}
      </li>
      {% endfor %}
    </ul>
    {% endfor %}
    <div class="hint">Подробнее: <a href="https://artificialanalysis.ai/methodology/intelligence-benchmarking" target="_blank" rel="noopener">методология AA</a></div>
  </div>
  {% elif detail.external and detail.external.progress_index is not none %}
  <div class="card" id="external-rating">
    <h2>Внешний рейтинг AA</h2>
    <div><span class="finish-score">{{ format_progress(detail.external.progress_index) }}</span></div>
    <div class="finish-score-label">Progress Index v{{ detail.external.progress_index_version }}</div>
    <p class="hint">Итогового балла по текущей корзине у этой модели нет: AA не отдаёт полный набор подоценок. Progress Index v1 — сквозная шкала AA для сравнения моделей разных лет.</p>
  </div>
  {% elif external_missing_note %}
  <div class="card" id="external-missing">
    <h2>Нет данных</h2>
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
COMPARE_TEMPLATE = app.jinja_env.from_string(COMPARE_TEMPLATE)
METHODOLOGY_TEMPLATE = app.jinja_env.from_string(METHODOLOGY_TEMPLATE)
CHANGELOG_TEMPLATE = app.jinja_env.from_string(CHANGELOG_TEMPLATE)
OFFERS_TEMPLATE = app.jinja_env.from_string(OFFERS_TEMPLATE)
ROUTERS_TEMPLATE = app.jinja_env.from_string(ROUTERS_TEMPLATE)
PROVIDERS_TEMPLATE = app.jinja_env.from_string(PROVIDERS_TEMPLATE)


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
    _snapshot = _load_snapshot_cached()
    models = index_data.get("models", {})
    all_ids = list(models.keys())
    full_section = _external_section(index_data, all_ids, _snapshot)
    detail["external"] = full_section["models"].get(model_id)
    external_meta = _fresh_snapshot_meta(index_data)
    external_evals = snapshot_entry_for(model_id, _snapshot).get(
        "evaluations", {}
    )
    rated_ids = rated_model_ids(full_section["models"])

    benchmarks = []
    for key, (label, _desc, _url, _cat) in BENCHMARK_META.items():
        if key == "aa_briefcase":
            value = (detail["external"] or {}).get("briefcase_norm")
            note = "нормировка реконструирована"
        elif key == "arena_webdev":
            _extd = detail["external"] or {}
            value = _extd.get("arena_comp")
            if _extd.get("arena_rating") is not None:
                note = f"Elo Arena {int(round(_extd['arena_rating']))}"
                if _extd.get("arena_effort"):
                    note += f" · effort Arena: {_extd['arena_effort']}"
                    if _extd.get("effort_used") and _extd.get("effort_used") != "headline":
                        note += f" (у балла AA: {_extd['effort_used']})"
            else:
                note = "нет записи Arena — балл без компоненты"
        else:
            value = external_evals.get(key)
            note = ""
        benchmarks.append({
            "key": key, "label": label, "category": _cat,
            "weight": PERSONAL_WEIGHTS[key],
            "note": note, "value": value, "contrib": None,
            "missing_label": "N/A" if key == "arena_webdev" else "Нет оценки",
        })
    # Вклад бенчмарка в итоговый балл (пункты): значение x вес / сумма весов
    # присутствующих бенчмарков — тот же знаменатель, что у расчёта Personal.
    # Показываем, только когда сумма вкладов сходится с баллом (замороженная
    # зафиксированная оценка разложению не поддаётся — там вклады скрыты).
    _ext_full = detail["external"] or {}
    _contrib_denom = sum(
        b["weight"] for b in benchmarks if b["value"] is not None
    )
    _show_contrib = (
        _ext_full.get("personal") is not None
        and not _ext_full.get("personal_fixed")
        and _contrib_denom > 0
    )
    if _show_contrib:
        for _b in benchmarks:
            if _b["value"] is not None:
                _b["contrib"] = _b["value"] * _b["weight"] / _contrib_denom
        if abs(
            sum(_b["contrib"] or 0.0 for _b in benchmarks)
            - _ext_full["personal"]
        ) > 0.05:
            for _b in benchmarks:
                _b["contrib"] = None
            _show_contrib = False
    benchmark_groups = [
        (cat, CATEGORY_LABELS[cat],
         [b for b in benchmarks if b["category"] == cat])
        for cat in CATEGORY_KEYS
    ]
    _bench_num = 0
    for _cat_key, _cat_label, _bench_items in benchmark_groups:
        for _bench in _bench_items:
            _bench_num += 1
            _bench["num"] = _bench_num
    category_rows = [
        {
            "key": cat, "label": CATEGORY_LABELS[cat], "var": f"var(--{cat})",
            "contrib": (
                round(
                    sum(
                        b["contrib"] or 0.0
                        for b in benchmarks
                        if b["category"] == cat
                    ),
                    4,
                )
                if _show_contrib
                else None
            ),
        }
        for cat in CATEGORY_KEYS
    ]
    group_contribs = {row["key"]: row["contrib"] for row in category_rows}
    last_seen_label = ""
    if detail["external"]:
        last_seen_label = _snapshot_date_label(
            detail["external"].get("last_seen_at")
        )
    # Один ранжированный список — и для места в профиле, и для соперников
    # в форме сравнения (change add-model-compare-page, simplify: без
    # повторной сортировки на каждой странице модели и на экспорте).
    _compare_rated, _compare_section = _compare_ranked(index_data, _snapshot)
    personal_rank = next(
        (
            rank
            for rank, (mid, _name, _ext) in enumerate(_compare_rated, start=1)
            if mid == model_id
        ),
        None,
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

    # Вход в детальное сравнение: соперники — все остальные оценённые
    # модели по месту (блок на странице модели, change add-model-compare-page).
    compare_opts = [
        opt for opt in _compare_options_from_rated(_compare_rated)
        if opt["id"] != model_id
    ]

    return MODEL_TEMPLATE.render(
        detail=detail,
        compare_options=compare_opts,
        benchmarks=benchmarks,
        benchmark_groups=benchmark_groups,
        group_contribs=group_contribs,
        category_rows=category_rows,
        last_seen_label=last_seen_label,
        personal_rank=personal_rank,
        personal_pool_size=len(rated_ids),
        external_meta=external_meta,
        external_missing_note=external_missing_note,
        format_external_score=format_external_score,
        format_progress=format_progress,
        format_price=format_price,
        format_token_count=format_token_count,
        score_pct=format_score_pct,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Главная", "href": "/"},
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
    finish = finish_context(selection["models_pool"])
    models_pool = sort_rating_rows(
        selection["models_pool"], state["sort"], state["direction"],
    )
    models_visible = [m for m in models_pool if m["matches_query"]]
    external_meta = selection.get("external_meta", {})
    medals = selection.get("medals", {})

    # Пагинация доски: срез после выборки и сортировки; места, медали
    # и счётчики остаются по полной выборке, строки вне страницы
    # рендерятся скрытыми (клиентские слои пересчитают срез сами).
    board_pages = max(
        1, (len(models_visible) + BOARD_PAGE_SIZE - 1) // BOARD_PAGE_SIZE
    )
    board_page = min(state["page"], board_pages)
    _page_start = (board_page - 1) * BOARD_PAGE_SIZE
    _page_ids = {
        m["id"]
        for m in models_visible[_page_start:_page_start + BOARD_PAGE_SIZE]
    }
    for _m in models_pool:
        _m["in_page"] = _m["id"] in _page_ids

    return INDEX_TEMPLATE.render(
        settings_panel=True,
        models_pool=models_pool,
        filtered_count=len(models_visible),
        medals=medals,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        search_query=query,
        about_block=ABOUT_BLOCK,
        finish=finish,
        snapshot_date_label=_snapshot_date_label(external_meta.get("fetched_at")),
        snapshot_check_label=_snapshot_date_label(external_meta.get("checked_at")),
        snapshot_dates_differ=bool(
            _snapshot_date_label(external_meta.get("checked_at"))
            and _snapshot_date_label(external_meta.get("checked_at"))
            != _snapshot_date_label(external_meta.get("fetched_at"))
        ),
        snapshot_stale=_check_is_stale(external_meta.get("checked_at")),
        snapshot_aging_label=_snapshot_aging_label(external_meta.get("fetched_at")),
        aa_index_version=(
            external_meta.get("aa_index_version") or EXPECTED_AA_INDEX_VERSION
        ),
        **rating_sort_context(state),
        board_page=board_page,
        board_pages=board_pages,
        board_page_items=board_page_items(board_page, board_pages),
        board_page_url=board_page_url,
        export_rating_urls=rating_export_urls(),
        format_external_score=format_external_score,
        format_progress=format_progress,
        format_price=format_price,
        score_pct=format_score_pct,
        external_meta=external_meta,
    )


@app.route("/methodology")
def methodology_page():
    index_data = ensure_index()
    full_section = _external_section(
        index_data, list(index_data.get("models", {}).keys())
    )
    external_meta = _fresh_snapshot_meta(index_data)
    benchmarks = []
    for key, (label, desc, url, cat) in BENCHMARK_META.items():
        weight = PERSONAL_WEIGHTS[key]
        if weight <= 0:
            continue
        what, how = BENCHMARK_DETAILS[key]
        benchmarks.append({
            "key": key, "label": label, "desc": desc, "url": url,
            "category": cat, "cat_label": CATEGORY_LABELS[cat],
            "weight": weight, "what": what, "how": how,
            "link_label": BENCHMARK_LINK_LABELS.get(key, "Оригинал на AA ↗"),
        })
    categories = []
    for cat in CATEGORY_KEYS:
        items = [b for b in benchmarks if b["category"] == cat]
        categories.append({
            "key": cat,
            "label": CATEGORY_LABELS[cat],
            "weight": sum(b["weight"] for b in items),
            "desc": CATEGORY_DESCRIPTIONS[cat],
            "benchmarks": items,
        })
    return METHODOLOGY_TEMPLATE.render(
        benchmarks=benchmarks,
        categories=categories,
        external_meta=external_meta,
        snapshot_date_label=_snapshot_date_label(external_meta.get("fetched_at")),
        snapshot_check_label=_snapshot_date_label(external_meta.get("checked_at")),
        snapshot_dates_differ=bool(
            _snapshot_date_label(external_meta.get("checked_at"))
            and _snapshot_date_label(external_meta.get("checked_at"))
            != _snapshot_date_label(external_meta.get("fetched_at"))
        ),
        rated_count=len(rated_model_ids(full_section.get("models", {}))),
        aa_index_version=(
            external_meta.get("aa_index_version") or EXPECTED_AA_INDEX_VERSION
        ),
        index_name_description=INDEX_NAME_DESCRIPTION,
        fixed_score_description=FIXED_SCORE_DESCRIPTION,
        stack_description=STACK_DESCRIPTION,
        stack_directions=[
            {
                "label": label,
                "detail": detail,
                "cat_labels": " + ".join(CATEGORY_LABELS[c] for c in cats),
            }
            for label, detail, cats in STACK_DIRECTIONS
        ],
        excluded_evaluations=[
            {
                "label": label,
                "aa_weight": weight,
                "composition": composition,
                "reason": reason,
            }
            for label, weight, composition, reason in EXCLUDED_EVALUATIONS
        ],
        excluded_residual_note=EXCLUDED_RESIDUAL_NOTE,
        price_description=PRICE_DESCRIPTION,
        price_caveats=PRICE_CAVEATS,
        price_task_caveats=PRICE_TASK_CAVEATS,
        price_examples=price_example_rows(),
    )

@app.route("/compare")
def compare_page():
    index_data = ensure_index()
    snapshot = _load_snapshot_cached()
    rated, section = _compare_ranked(index_data, snapshot)
    return COMPARE_TEMPLATE.render(
        compare_options=_compare_options_from_rated(rated),
        compare_island=build_compare_island(
            index_data, snapshot, ranked=rated, section=section
        ),
    )


@app.route("/changelog")
def changelog_page():
    current_version = app_version()
    releases = []
    for rel in load_changelog():
        version = rel["version"]
        is_unreleased = version == "Unreleased"
        date_label = ""
        if rel["date"]:
            try:
                date_label = datetime.strptime(
                    rel["date"], "%Y-%m-%d"
                ).strftime("%d.%m.%Y")
            except ValueError:
                date_label = rel["date"]
        releases.append({
            "heading": "Не выпущено" if is_unreleased else f"v{version}",
            "anchor": "unreleased" if is_unreleased else f"v{version}",
            "date_label": date_label,
            "is_current": (
                not is_unreleased and f"v{version}" == current_version
            ),
            "blocks": rel["blocks"],
        })
    return CHANGELOG_TEMPLATE.render(releases=releases)


def _offer_price_label(value) -> str:
    if value is None:
        return "—"
    return "$0" if float(value) == 0 else format_price(value)


def _offer_pct_label(value) -> str | None:
    if value is None:
        return None
    return f"{value:.1f}".rstrip("0").rstrip(".")


def _offer_search_text(row: dict) -> str:
    parts = [row["name"], row["id"]]
    parts += [entry["id"] for entry in row["providers"].values()]
    return " ".join(parts).lower()


def _offer_breakdown(entry: dict) -> str:
    cache = entry.get("cache_read")
    if cache is None:
        cache = entry.get("input")
    return " / ".join((
        _offer_price_label(entry.get("input")),
        _offer_price_label(entry.get("output")),
        _offer_price_label(cache),
    ))


def _plural_providers(n: int) -> str:
    """«1 провайдер», «2 провайдера», «7 провайдеров» для свёрнутого списка."""
    n10 = n % 10
    n100 = n % 100
    if n10 == 1 and n100 != 11:
        word = "провайдер"
    elif 2 <= n10 <= 4 and not 12 <= n100 <= 14:
        word = "провайдера"
    else:
        word = "провайдеров"
    return f"ещё {n} {word}"


def _offer_row_view(row: dict, fees=None, fee_on=False) -> dict:
    fees = fees or {}
    catalog_best = row["providers"][row["best_provider"]]
    eff_entry, eff_blended = provider_offers.effective_best(row, fees)
    display_entry = eff_entry if fee_on else catalog_best
    display_price = eff_blended if fee_on else row["best_blended"]

    others = []
    for pkey, entry in sorted(row["providers"].items(), key=lambda kv: kv[1]["blended"]):
        if pkey == row["best_provider"]:
            continue
        others.append({
            "key": pkey,
            "label": provider_offers.PROVIDER_LABELS.get(pkey, pkey),
            "id": entry["id"],
            "url": entry.get("url"),
            "blended_label": _offer_price_label(entry["blended"]),
        })

    saving_label = None
    board_price = row.get("board_price")
    if board_price and float(board_price) > 0:
        pct = (float(board_price) - display_price) / float(board_price) * 100.0
        if pct > 0.05:
            saving_label = f"на {_offer_pct_label(pct)}% дешевле доски"
        elif pct < -0.05:
            saving_label = f"на {_offer_pct_label(-pct)}% дороже доски"

    personal = row.get("board_personal")
    rank = row.get("board_rank")
    personal_label = None
    score_label = None
    rank_label = None
    if personal is not None:
        personal_label = f"{float(personal):.1f}" + (f" · №{rank}" if rank else "")
        score_label = f"{float(personal):.1f}"
        rank_label = f"№{rank}" if rank else None

    return {
        "key": row["key"],
        "name": row["name"],
        "title_lower": str(row["name"]).lower(),
        "url": row["url"],
        "url_provider": (
            provider_offers.PROVIDER_LABELS.get(row["best_provider"], row["best_provider"])
            if row.get("url") else None
        ),
        "other_providers_label": _plural_providers(len(others)),
        "is_free": row["is_free"],
        "is_offer": row["is_offer"],
        "is_new": row["is_new"],
        "discount_pct": _offer_pct_label(row["discount_pct"]),
        "discount_pct_raw": row["discount_pct"] if row["discount_pct"] is not None else "",
        "drop_pct": _offer_pct_label(row["drop_pct"]),
        "search_text": _offer_search_text(row),
        "provider_keys": " ".join(row["providers"].keys()),
        "best_provider": row["best_provider"],
        "effective_provider": eff_entry["provider"],
        "best_blended": row["best_blended"],
        "effective_blended": eff_blended,
        "catalog_best_label": provider_offers.PROVIDER_LABELS.get(
            row["best_provider"], row["best_provider"]),
        "effective_best_label": provider_offers.PROVIDER_LABELS.get(
            eff_entry["provider"], eff_entry["provider"]),
        "catalog_price_label": _offer_price_label(row["best_blended"]),
        "effective_price_label": _offer_price_label(eff_blended),
        "catalog_breakdown": _offer_breakdown(catalog_best),
        "effective_breakdown": _offer_breakdown(eff_entry),
        "best_label_display": provider_offers.PROVIDER_LABELS.get(
            display_entry["provider"], display_entry["provider"]),
        "price_label_display": _offer_price_label(display_price),
        "breakdown_display": _offer_breakdown(display_entry),
        "board_slug": row.get("board_slug"),
        "board_personal": personal,
        "board_rank": rank,
        "board_price": board_price,
        "personal_label": personal_label,
        "score_label": score_label,
        "rank_label": rank_label,
        "saving_label": saving_label,
        "paid_blended": row.get("paid_blended"),
        "other_providers": others,
    }


def _board_projection():
    """slug → {personal, rank, price} по пулу rating_selection + число оценённых.

    Общий конвейер главной доски; битый индекс не должен ронять страницы,
    которым доска нужна лишь для join (возвращается пустая проекция).
    """
    board_by_slug = {}
    rated_total = 0
    try:
        pool = rating_selection(ensure_index(), "")["models_pool"]
    except Exception:
        pool = []
    for m in pool:
        board_by_slug[m["id"]] = {
            "personal": m.get("ext_personal"),
            "rank": m.get("rank"),
            "price": m.get("ext_price"),
        }
        if m.get("ext_personal") is not None:
            rated_total += 1
    return board_by_slug, rated_total


def _offers_sort_state(args, mode: str) -> dict:
    """Сортировка страницы предложений: ключ, направление и `sort_url(col)`.

    Колонки-заголовки работают как на доске: клик по активной колонке
    переворачивает направление, по новой — берёт дефолтное для колонки.
    Старые значения `sort` для совместимости понимаются как ключ+направление.
    """
    legacy = {
        "personal": ("personal", "desc"),
        "price": ("price", "asc"),
        "price-desc": ("price", "desc"),
        "discount": ("discount", "desc"),
        "paid": ("paid", "desc"),
        "name": ("name", "asc"),
    }
    mode_defaults = {"my": ("personal", "desc"),
                     "free": ("paid", "desc"),
                     "all": ("price", "asc")}
    raw_sort = args.get("sort", "")
    key, direction = mode_defaults[mode]
    if raw_sort in legacy:
        key, direction = legacy[raw_sort]
        raw_dir = args.get("dir", "")
        if raw_dir in ("asc", "desc"):
            direction = raw_dir
    # Повторяющийся provider должен сохраняться целиком: args.items()
    # оставил бы только последнее значение.
    base = {}
    for param, values in args.lists():
        if param in ("sort", "dir") or not any(values):
            continue
        base[param] = values if len(values) > 1 else values[0]

    def sort_url(col: str) -> str:
        if col == key:
            next_dir = "asc" if direction == "desc" else "desc"
        else:
            next_dir = "asc" if col in ("name", "price") else "desc"
        return url_for("offers_page", **base, sort=col, dir=next_dir)

    return {"sort": key, "sort_dir": direction, "sort_url": sort_url}


@app.route("/offers")
def offers_page():
    snapshot = provider_offers.load_snapshot()
    rows_all = (
        provider_offers.build_groups(snapshot, provider_offers.load_history())
        if snapshot else []
    )
    fees = provider_offers.gateway_fees(provider_offers.load_gateway_registry())
    fee_on = request.args.get("fee") == "1"

    # Join с доской — общий конвейер rating_selection через _board_projection.
    board_by_slug, rated_total = _board_projection()
    provider_offers.annotate_board(rows_all, board_by_slug)
    matched_rated = {
        r["board_slug"] for r in rows_all
        if r.get("board_slug") and r.get("board_personal") is not None
    }
    board_without = max(rated_total - len(matched_rated), 0)

    mode = request.args.get("mode", "")
    if mode not in ("my", "free", "all"):
        # Легаси: старая ссылка с free=1 ведёт в бесплатный режим.
        mode = "free" if request.args.get("free") == "1" else "my"
    q = request.args.get("q", "").strip().lower()
    provider_list = []
    for raw in request.args.getlist("provider"):
        if raw in provider_offers.PROVIDER_LABELS and raw not in provider_list:
            provider_list.append(raw)
    free_only = request.args.get("free") == "1"
    offers_only = request.args.get("offers") == "1"
    sort_ctx = _offers_sort_state(request.args, mode)
    sort, sort_dir = sort_ctx["sort"], sort_ctx["sort_dir"]

    # Счётчики для всех трёх режимов и всех шлюзов считаются из одного
    # уже загруженного пула групп: они нужны сегментам и чипам dok-а,
    # включая режимы, чьи строки не отрендерены на этой странице.
    mode_pools = {
        "my": [r for r in rows_all
               if r.get("board_slug") and r.get("board_personal") is not None],
        "free": [r for r in rows_all if r["is_free"]],
        "all": rows_all,
    }
    facets = {
        key: {
            "total": len(pool),
            "providers": {
                pkey: sum(1 for r in pool if pkey in r["providers"])
                for pkey in provider_offers.PROVIDERS
            },
        }
        for key, pool in mode_pools.items()
    }
    # В DOM отдаётся весь пул текущего режима: сервер лишь прячет несовпавшие
    # строки атрибутом hidden (так серверная GET-фильтрация работает без JS),
    # а клиентский слой может снять фильтр без перезагрузки. Иначе очистка
    # поиска, пришедшего в URL (?q=...), не вернула бы скрытые сервером строки.
    pool_rows = mode_pools[mode]
    pool_total = len(pool_rows)

    def matches_filters(row: dict) -> bool:
        if provider_list and not any(p in row["providers"] for p in provider_list):
            return False
        if free_only and not row["is_free"]:
            return False
        if offers_only and not row["is_offer"]:
            return False
        if q and q not in _offer_search_text(row):
            return False
        return True

    shown = sum(1 for r in pool_rows if matches_filters(r))
    rows = pool_rows

    # URL применённых фильтров и полного сброса: режим и сортировка
    # сохраняются, снимается только один выбранный фильтр.
    current_params = {"mode": [mode], "sort": [sort], "dir": [sort_dir]}
    if q:
        current_params["q"] = [request.args.get("q", "")]
    if provider_list:
        current_params["provider"] = list(provider_list)
    if offers_only:
        current_params["offers"] = ["1"]
    if fee_on:
        current_params["fee"] = ["1"]

    def offers_url(params: dict) -> str:
        pairs = [(key, value)
                 for key, values in params.items() for value in values]
        return url_for("offers_page") + ("?" + urlencode(pairs) if pairs else "")

    active_filters = []
    if q:
        active_filters.append({
            "key": "q", "value": "",
            "label": "Поиск: «" + request.args.get("q", "") + "»",
            "url": offers_url({k: v for k, v in current_params.items() if k != "q"}),
        })
    for pkey in provider_list:
        active_filters.append({
            "key": "provider", "value": pkey,
            "label": provider_offers.PROVIDER_LABELS[pkey],
            "url": offers_url({
                k: ([x for x in v if x != pkey] if k == "provider" else v)
                for k, v in current_params.items()
            }),
        })
    if offers_only:
        active_filters.append({
            "key": "offers", "value": "",
            "label": "Только предложения",
            "url": offers_url({k: v for k, v in current_params.items() if k != "offers"}),
        })
    if fee_on:
        active_filters.append({
            "key": "fee", "value": "",
            "label": "Цена с комиссией",
            "url": offers_url({k: v for k, v in current_params.items() if k != "fee"}),
        })
    reset_url = offers_url({
        k: v for k, v in current_params.items()
        if k in ("mode", "sort", "dir")
    })

    def _price(r):
        if fee_on:
            return provider_offers.effective_best(r, fees)[1]
        return r["best_blended"]

    reverse = sort_dir == "desc"

    if sort == "personal":
        rows = sorted(rows, key=lambda r: (str(r["name"]).lower(), _price(r)))
        present = [r for r in rows if r.get("board_personal") is not None]
        missing = [r for r in rows if r.get("board_personal") is None]
        present.sort(key=lambda r: r["board_personal"], reverse=reverse)
        rows = present + missing
    elif sort == "paid":
        rows = sorted(rows, key=lambda r: (str(r["name"]).lower(), _price(r)))
        present = [r for r in rows if r.get("paid_blended") is not None]
        missing = [r for r in rows if r.get("paid_blended") is None]
        present.sort(key=lambda r: r["paid_blended"], reverse=True)
        rows = present + missing
    elif sort == "discount":
        rows = sorted(rows, key=lambda r: (_price(r), str(r["name"]).lower()))
        rows.sort(key=lambda r: r.get("discount_pct") or 0.0, reverse=reverse)
    elif sort == "name":
        rows = sorted(rows, key=lambda r: _price(r))
        rows.sort(key=lambda r: str(r["name"]).lower(), reverse=reverse)
    else:  # price
        rows = sorted(rows, key=lambda r: str(r["name"]).lower())
        rows.sort(key=_price, reverse=reverse)

    subscriptions = []
    for entry in provider_offers.active_subscription_offers(
            provider_offers.load_subscription_offers()):
        subscriptions.append({
            **entry,
            "valid_until_label": _snapshot_date_label(entry.get("valid_until")),
        })

    return OFFERS_TEMPLATE.render(
        settings_panel=True,
        rows=[{**_offer_row_view(r, fees, fee_on), "matches": matches_filters(r)}
              for r in rows],
        has_data=bool(snapshot and snapshot.get("providers")),
        fetched_label=_snapshot_date_label((snapshot or {}).get("fetched_at")),
        q=request.args.get("q", ""),
        provider_list=provider_list,
        free_only=free_only,
        offers_only=offers_only,
        mode=mode,
        fee_on=fee_on,
        modes=[{"key": key, "label": label} for key, label in (
            ("my", "Мои модели"), ("free", "Бесплатные"), ("all", "Все каталоги"))],
        facets=facets,
        facets_json=json.dumps(facets, sort_keys=True),
        active_filters=active_filters,
        reset_url=reset_url,
        sort=sort,
        sort_dir=sort_dir,
        sort_url=sort_ctx["sort_url"],
        board_total=rated_total,
        board_without=board_without,
        providers=[{"key": key, "label": provider_offers.PROVIDER_LABELS[key]}
                   for key in provider_offers.PROVIDERS],
        shown=shown,
        total=pool_total,
        subscriptions=subscriptions,
    )


def _gateway_sections(entries, groups, rated_total, has_data):
    """Секции страницы «Шлюзы» по классам биллинга + метрики подключённых.

    Метрики считаются из текущего снапшота и доски при рендере, а не
    хранятся в реестре: покрытие (модели доски с маршрутом у шлюза),
    бесплатные маршруты (группы с нулевой ценой именно у него) и число
    моделей доски, где он даёт каталожно лучшую цену.
    """
    def metrics_for(key):
        if not has_data:
            return None
        covered = {
            r["board_slug"] for r in groups
            if r.get("board_slug") and r.get("board_personal") is not None
            and key in r["providers"]
        }
        free_routes = sum(
            1 for r in groups
            if key in r["providers"] and r["providers"][key]["blended"] == 0)
        cheapest = sum(
            1 for r in groups
            if r.get("board_slug") and r.get("board_personal") is not None
            and r["best_provider"] == key)
        return (f"Моделей доски с маршрутом: {len(covered)} из {rated_total} · "
                f"бесплатных маршрутов: {free_routes} · "
                f"лучшая цена на доске: {cheapest}")

    sections_def = [
        ("Подключённые к ежедневному синку цен", lambda c: c == "synced"),
        ("Можно пополнить счёт (синк цен не подключён)",
         lambda c: c not in ("synced", "self_hosted", "smart_router")),
        ("Self-hosted: свои ключи провайдеров", lambda c: c == "self_hosted"),
        ("Умные роутеры: выбор модели на запрос", lambda c: c == "smart_router"),
    ]
    class_badges = {"topup": "агрегатор", "host": "хостер моделей"}
    out = []
    for heading, pred in sections_def:
        views = []
        for e in entries:
            cls = e.get("class") or ""
            if not pred(cls):
                continue
            fee_pct = e.get("fee_pct")
            if isinstance(fee_pct, bool) or not isinstance(fee_pct, (int, float)):
                fee_pct = None
            if fee_pct is not None:
                fee_line = f"Комиссия пополнения: {'%g' % fee_pct}%"
                if e.get("fee_note"):
                    fee_line += f" — {e['fee_note']}"
            elif e.get("fee_note"):
                fee_line = e["fee_note"]
            elif cls in ("synced", "topup", "host"):
                fee_line = "Комиссия пополнения: не опубликована"
            else:
                fee_line = None
            views.append({
                "key": e.get("key") or "",
                "label": e.get("label") or e.get("key") or "",
                "url": e.get("url"),
                "class": cls,
                "class_badge": class_badges.get(cls),
                "metrics": metrics_for(e.get("key")) if cls == "synced" else None,
                "fee_line": fee_line,
                "free_note": e.get("free_note"),
                "note": e.get("note"),
            })
        if views:
            out.append({"heading": heading, "entries": views})
    return out


@app.route("/providers")
def providers_page():
    """Хаб раздела «Провайдеры»: две карточки-подстраницы (цены и список)
    с живой статистикой из снапшота и реестра."""
    entries = provider_offers.load_gateway_registry()
    snapshot = provider_offers.load_snapshot()
    stats = None
    if snapshot and snapshot.get("providers"):
        groups = provider_offers.build_groups(
            snapshot, provider_offers.load_history())
        board_by_slug, rated_total = _board_projection()
        provider_offers.annotate_board(groups, board_by_slug)
        matched = len({
            r["board_slug"] for r in groups
            if r.get("board_slug") and r.get("board_personal") is not None
        })
        free_count = sum(1 for r in groups if r["is_free"])
        synced = sum(1 for e in entries if e.get("class") == "synced")
        fetched = _snapshot_date_label(snapshot.get("fetched_at"))
        stats = {
            "prices_line": (
                f"Моделей доски с маршрутом: {matched} из {rated_total} · "
                f"бесплатных доступов: {free_count}"
                + (f" · данные на {fetched}" if fetched else "")),
            "providers_line": (
                f"Подключено к синку цен: {synced} · всего в реестре: {len(entries)}"),
        }
    else:
        stats = {
            "prices_line": "Снапшот предложений ещё не синхронизирован — загляните позже.",
            "providers_line": f"Всего в реестре: {len(entries)}.",
        }
    return PROVIDERS_TEMPLATE.render(stats=stats, settings_panel=True)


@app.route("/routers")
def routers_page():
    entries = provider_offers.load_gateway_registry()
    snapshot = provider_offers.load_snapshot()
    has_data = bool(snapshot and snapshot.get("providers"))
    groups = (
        provider_offers.build_groups(snapshot, provider_offers.load_history())
        if snapshot else []
    )
    board_by_slug, rated_total = _board_projection()
    provider_offers.annotate_board(groups, board_by_slug)
    return ROUTERS_TEMPLATE.render(
        settings_panel=True,
        sections=_gateway_sections(entries, groups, rated_total, has_data),
        has_data=has_data,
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
            "briefcase_out_of_range": bool(m.get("ext_briefcase_out_of_range")),
        }
        for m in rows
    ]
    today = date.today().isoformat()
    if fmt == "csv":
        header = ["Место", "id", "Имя",
                  "Итоговый балл", "Программирование", "Деловые задачи",
                  "Знания и точность", "Заморожена", "Briefcase вне шкалы"]
        csv_rows = [
            [
                "" if v is None else ("да" if v else "") if key in ("frozen", "briefcase_out_of_range") else v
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
