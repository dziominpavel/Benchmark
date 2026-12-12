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

from register_model import parse_existing, format_model

from lookups import (
    load_lookups, save_lookups, has_value, find_value, add_value,
)

from external_rating import (  # noqa: E402
    CATEGORY_KEYS,
    EXTERNAL_SORT_KEYS,
    build_external_section,
    load_aa_map,
    load_snapshot,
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


def slugify(name: str, existing_ids: list[str]) -> str:
    """Превращает имя модели в slug. Если пусто — model-N. Если занят — суффикс."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
    if not slug:
        slug = f"model-{len(existing_ids) + 1}"
    base = slug
    suffix = 2
    while slug in existing_ids:
        slug = f"{base}-{suffix}"
        suffix += 1
    return slug


def memo_models() -> list[dict]:
    """Реестр моделей из models.yaml (memo, общий для производных)."""
    return data_cache.cached("models", load_models_yaml)


def is_model_active(model: dict) -> bool:
    """Проверяет, что модель не заархивирована."""
    return model.get("status", "active") != "archived"


def valid_answer_filter(value: str | None) -> str:
    """Валидирует фильтр матрицы ответов; невалидное → 'active'."""
    v = (value or "active").strip().lower()
    return v if v in ("active", "all", "inactive") else "active"


def valid_filter_view(value: str | None) -> str:
    """Валидирует режим отображения блока «Фильтр»; невалидное → 'hide'."""
    v = (value or "hide").strip().lower()
    return v if v in ("hide", "highlight") else "hide"


def valid_chips_order(value: str | None) -> str:
    """Порядок чипов блока «Фильтр»: только по алфавиту (опция по ELO удалена в V2)."""
    return "alpha"


def valid_captions_state(value: str | None) -> str:
    """Валидирует состояние подписей «Разработчик · Провайдер · Харнесс».

    Дефолт — подписи видны: отсутствие параметра или невалидное значение
    дают `show`. Скрыть подписи можно только явным `captions=hide`.
    Флажок в форме отправляет `captions=show` + скрытый `captions=hide`
    (первое значение читает `request.args.get()`), поэтому снятый флажок
    даёт `hide`, а включённый — `show`.
    """
    v = (value or "show").strip().lower()
    return "hide" if v == "hide" else "show"


def captions_hidden_now() -> bool:
    """Скрыты ли подписи «Разработчик · Провайдер · Харнесс» текущим запросом.

    Дефолт — видны; скрыты только при `captions=hide`. Читается на страницах
    с блоком «Фильтр»: на `/model/<id>` и `/task/<id>` подписи выводятся
    всегда (см. leaderboard-ui, «Подпись разработчика, провайдера и харнесса»).
    """
    return valid_captions_state(request.args.get("captions")) == "hide"



TAG_NONE = "none"


def _tag_values(models: dict, key: str) -> tuple[list[str], bool]:
    """Значения тега из реестра: (отсортированные непустые, есть ли пустые)."""
    values: set[str] = set()
    has_none = False
    for info in models.values():
        val = str(info.get(key) or "").strip()
        if val:
            values.add(val)
        else:
            has_none = True
    return sorted(values, key=str.lower), has_none


def _parse_tag_tokens(raw: str | None, known: list[str]) -> set[str]:
    """CSV токенов из запроса (собран `_tag_query_csv`) → выбранные теги.

    Токен `none` = пустое значение («без разработчика/провайдера/харнесса»), неизвестные
    и пустые токены отбрасываются; пустой CSV = пустой набор (без сужения).
    """
    known_set = set(known)
    selected: set[str] = set()
    for token in (raw or "").split(","):
        token = token.strip()
        if token == TAG_NONE:
            selected.add("")
        elif token in known_set:
            selected.add(token)
    return selected


def _tags_csv(selected: set[str]) -> str:
    """Выбранные теги → CSV для URL (сортировка case-insensitive)."""
    items = [TAG_NONE if val == "" else val for val in selected]
    return ",".join(sorted(items, key=str.lower))


def _tag_query_csv(source, name: str) -> str:
    """CSV тег-фильтра из запроса.

    Поддерживает оба транспорта: повторяющиеся параметры (чипы-чекбоксы шлют
    `agents=A&agents=B`) и одиночный CSV (ссылки и скрытые поля — `agents=A,B`).
    """
    return ",".join(value for value in source.getlist(name) if value)


def model_passes_tags(
    info: dict,
    developer_sel: set[str],
    provider_sel: set[str],
    harness_sel: set[str],
) -> bool:
    """Проходит ли модель фильтр «Разработчик, провайдер и харнесс».

    ИЛИ внутри группы, И между группами; пустая группа не сужает.
    """
    for key, selected in (
        ("developer", developer_sel),
        ("provider", provider_sel),
        ("harness", harness_sel),
    ):
        if selected and str(info.get(key) or "").strip() not in selected:
            return False
    return True


def _status_value_matches(value: str, info: dict) -> bool:
    """Соответствие модели значению переключателя «Показывать»."""
    if value == "active":
        return is_model_active(info)
    if value == "inactive":
        return not is_model_active(info)
    return True


def filter_panel_context(models: dict, action: str, reset_url: str,
                         hidden_fields: list[dict] | None = None,
                         reset_extra: bool = False,
                         reset_other_active: bool | None = None,
                         live_reset: bool = False,
                         facet_pool: list[dict] | None = None,
                         status_pool: list[dict] | None = None,
                         status_param: str | None = None,
                         status_selected: str | None = None,
                         status_values: list[tuple[str, str]] | None = None) -> dict:
    """Контекст блока «Фильтр» + выборки агента и компании из URL запроса.

    facet_pool — модели, прошедшие статус и страничные фильтры: по ним
    считается доступность чипов. status_pool — модели без статусного
    фильтра: по ним считаются счётчики сегментов «Показывать». По умолчанию
    оба пула — полный реестр. Значение чипа доступно, если есть модель
    пула, прошедшая выбранные значения остальных двух групп; выбранное
    значение остаётся доступным всегда, чтобы его можно было снять.
    hidden_fields — дополнительные параметры страницы для filter_hidden();
    к ним добавляются непустые CSV текущего выбора agents/providers, чтобы
    отдельные формы страницы не теряли фильтры.
    reset_extra — применён ли на странице собственный фильтр («Показывать»,
    модель, «только долги»): ссылка «Сбросить» показывается, только когда
    отфильтровано хоть что-то.
    reset_other_active — активен ли фильтр страницы помимо текстового поиска;
    нужно live-search, чтобы после очистки поиска оставить «Сбросить» видимой
    при активных чипах/режиме. Если не задан, роль other-active играет
    reset_extra (для страниц без живого поиска).
    live_reset — на странице есть живой поиск: ссылка «Сбросить» рендерится
    всегда (скрытой, если фильтров нет), чтобы клиент мог её показать.
    Настройки отображения (`view`, `chips`, `captions`) читаются из query и
    возвращаются как `filter_view`/`filter_chips`/`filter_captions_hidden`;
    в «Сбросить» и hidden-поля они попадают, только когда отличаются от
    значений по умолчанию. Для подписей дефолт — видны, поэтому
    `captions=hide` в адрес попадает только при снятом флажке.
    """
    filter_view = valid_filter_view(request.args.get("view"))
    filter_chips = valid_chips_order(request.args.get("chips"))
    filter_captions_hidden = captions_hidden_now()
    group_defs = (
        ("developer", "developers", "Разработчик", "без разработчика"),
        ("provider", "providers", "Провайдер", "без провайдера"),
        ("harness", "harnesses", "Харнесс", "без харнесса"),
    )
    hidden = list(hidden_fields or [])
    facet_models = facet_pool if facet_pool is not None else models.values()
    status_models = status_pool if status_pool is not None else models.values()
    known_values: dict[str, list[str]] = {}
    selections: dict[str, set[str]] = {}
    for key, param, _label, _none_label in group_defs:
        values, _ = _tag_values(models, key)
        known_values[key] = values
        selections[key] = _parse_tag_tokens(_tag_query_csv(request.args, param), values)
    available: dict[str, set[str]] = {key: set() for key, *_ in group_defs}
    for info in facet_models:
        values = {
            key: str(info.get(key) or "").strip()
            for key, *_ in group_defs
        }
        ok = {
            key: not selections[key] or values[key] in selections[key]
            for key, *_ in group_defs
        }
        if ok["provider"] and ok["harness"]:
            available["developer"].add(values["developer"])
        if ok["developer"] and ok["harness"]:
            available["provider"].add(values["provider"])
        if ok["developer"] and ok["provider"]:
            available["harness"].add(values["harness"])
    groups = []
    for key, param, label, none_label in group_defs:
        values = known_values[key]
        selected = selections[key]
        visible_values = available[key] | selected
        csv = _tags_csv(selected)
        groups.append({
            "key": key,
            "param": param,
            "label": label,
            "none_label": none_label,
            "options": [
                {
                    "value": v, "label": v,
                    "checked": v in selected, "available": v in visible_values,
                } for v in values
            ],
            "has_none": "" in visible_values,
            "none_checked": "" in selected,
            "csv": csv,
            "selected": selected,
        })
        if csv:
            hidden.append({"name": param, "value": csv})
    if filter_view != "hide":
        hidden.append({"name": "view", "value": filter_view})
    if filter_captions_hidden:
        hidden.append({"name": "captions", "value": "hide"})
    reset = reset_url
    reset_extra_params = {}
    if filter_view != "hide":
        reset_extra_params["view"] = filter_view
    if filter_captions_hidden:
        reset_extra_params["captions"] = "hide"
    if reset_extra_params:
        reset = reset + ("&" if "?" in reset else "?") + urlencode(reset_extra_params)
    badge_parts = []
    if filter_view == "highlight":
        badge_parts.append("подсветка")
    if filter_captions_hidden:
        badge_parts.append("подписи скрыты")
    filter_active = any(bool(sel) for sel in selections.values())
    other_active = filter_active or bool(
        reset_extra if reset_other_active is None else reset_other_active
    )
    status_states: list[dict] = []
    if status_param:
        status_options = status_values or [
            ("active", "Активные"), ("all", "Все"), ("inactive", "Неактивные"),
        ]
        counts = {value: 0 for value, _ in status_options}
        for info in status_models:
            if not model_passes_tags(
                info, selections["developer"], selections["provider"],
                selections["harness"],
            ):
                continue
            for value in counts:
                if _status_value_matches(value, info):
                    counts[value] += 1
        for value, label in status_options:
            status_states.append({
                "value": value,
                "label": label,
                "checked": value == status_selected,
                "empty": counts[value] == 0,
            })
    return {
        "filter_action": action,
        "filter_reset_url": reset,
        "filter_hidden_fields": hidden,
        "filter_active": filter_active,
        "filter_reset_other_active": other_active,
        "filter_reset_visible": other_active or bool(reset_extra),
        "filter_live_reset": live_reset,
        "filter_groups": groups,
        "filter_developer_sel": selections["developer"],
        "filter_provider_sel": selections["provider"],
        "filter_harness_sel": selections["harness"],
        "filter_developers_csv": groups[0]["csv"],
        "filter_providers_csv": groups[1]["csv"],
        "filter_harnesses_csv": groups[2]["csv"],
        "filter_view": filter_view,
        "filter_chips": filter_chips,
        "filter_captions_hidden": filter_captions_hidden,
        "filter_status_states": status_states,
        "filter_settings_badge": " · ".join(badge_parts),
    }


def format_model_caption(info: dict) -> str:
    """Серая подпись «Разработчик · Провайдер · Харнесс».

    Пустые части не выводятся; соседние одинаковые значения схлопываются
    (например, Anthropic · Cursor · Cursor → Anthropic · Cursor).
    """
    parts: list[str] = []
    for key in ("developer", "provider", "harness"):
        value = str(info.get(key) or "").strip()
        if value and (not parts or parts[-1].lower() != value.lower()):
            parts.append(value)
    return " · ".join(parts)


def page_caption(info: dict) -> str:
    """Подпись модели с учётом переключателя «Отражать атрибуты модели».

    На страницах с блоком «Фильтр» подпись видна по умолчанию и гасится
    только при `captions=hide` (см. leaderboard-ui, «Подпись разработчика,
    провайдера и харнесса»); на `/model/<id>` и `/task/<id>` подпись
    выводится всегда — там блока «Фильтр» нет.
    """
    if captions_hidden_now():
        return ""
    return format_model_caption(info)


def update_model(model_id: str, name: str, status: str,
                 developer: str = "", provider: str = "",
                 harness: str = "") -> bool:
    """Редактирует name/status/developer/provider/harness и пересчитывает index."""
    models_path = MODELS_PATH
    if not models_path.exists():
        return False

    text = models_path.read_text(encoding="utf-8")
    models, preamble = parse_existing(text)

    found = False
    for m in models:
        if m["id"] == model_id:
            m["name"] = name
            m["status"] = status
            m["developer"] = developer
            m["provider"] = provider
            m["harness"] = harness
            found = True
            break

    if not found:
        return False

    models.sort(key=lambda m: m["id"])

    out = preamble.rstrip() + "\n\nmodels:\n"
    for m in models:
        out += format_model(m) + "\n"

    models_path.write_text(out, encoding="utf-8")

    index_data = generate_index()
    save_index(index_data)
    return True


RATING_SORT_KEYS = ("rank", "name") + EXTERNAL_SORT_KEYS
RATING_SORT_DEFAULTS = {
    "rank": "asc", "name": "asc",
    **{key: "desc" for key in EXTERNAL_SORT_KEYS},
}


def parse_rating_sort(args) -> tuple[str, str]:
    """Разбирает `sort`/`dir` рейтинга; невалидные — как без сортировки."""
    sort = (args.get("sort") or "").strip().lower()
    if sort not in RATING_SORT_KEYS:
        return "", ""
    direction = (args.get("dir") or "").strip().lower()
    if direction not in ("asc", "desc"):
        direction = RATING_SORT_DEFAULTS[sort]
    return sort, direction


def rating_request_state(models: dict) -> dict:
    """Общие параметры главной из query: режим, чипы, поиск, сортировка.

    Один разбор для страницы и экспорта, чтобы выборки не расходились.
    """
    filter_mode = (request.args.get("filter") or "active").strip().lower()
    if filter_mode not in ("active", "all", "inactive"):
        filter_mode = "active"
    developers, _ = _tag_values(models, "developer")
    providers, _ = _tag_values(models, "provider")
    harnesses, _ = _tag_values(models, "harness")
    developer_sel = _parse_tag_tokens(
        _tag_query_csv(request.args, "developers"), developers
    )
    provider_sel = _parse_tag_tokens(
        _tag_query_csv(request.args, "providers"), providers
    )
    harness_sel = _parse_tag_tokens(
        _tag_query_csv(request.args, "harnesses"), harnesses
    )
    sort, direction = parse_rating_sort(request.args)
    return {
        "filter_mode": filter_mode,
        "highlight": valid_filter_view(request.args.get("view")) == "highlight",
        "developer_sel": developer_sel,
        "provider_sel": provider_sel,
        "harness_sel": harness_sel,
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


def rating_selection(index_data: dict, filter_mode: str, developer_sel: set,
                     provider_sel: set, harness_sel: set, highlight: bool,
                     query: str) -> dict:
    """Пул и видимые строки рейтинга — общий конвейер страницы и экспорта.

    Места по «Итоговый балл» считаются по статусному пулу (копии строк,
    мемо-index чистый); блок «Фильтр» и поиск только сужают состав:
    в «Скрывать лишние» — сам список, в «Подсвечивать» — список при
    сохранении разметки hit. Сортировка — вызывающей стороной через
    `sort_rating_rows`.
    """
    models = index_data.get("models", {})
    for mid, info in models.items():
        info.setdefault("id", mid)
        info.setdefault("status", "active")

    if highlight:
        models_sorted = [dict(info) for info in models.values()]
    else:
        models_sorted = [
            dict(info) for info in models.values()
            if _status_value_matches(filter_mode, info)
        ]
    for m in models_sorted:
        m["caption"] = page_caption(m)

    # Внешний рейтинг (Personal Index) строится свежим из снапшота AA,
    # чтобы обновление снапшота не требовало пересборки кэша.
    ext_section = build_external_section(
        [m["id"] for m in models_sorted], load_snapshot(), load_aa_map()
    )
    for m in models_sorted:
        m["external"] = ext_section["models"].get(m["id"])
        ext = m["external"] or {}
        ext_cats = ext.get("categories") or {}
        m["ext_personal"] = ext.get("personal")
        m["ext_frozen"] = bool(ext.get("frozen"))
        for key in CATEGORY_KEYS:
            m[f"ext_{key}"] = ext_cats.get(key)

    # Места — по «Итоговый балл» среди оценённых статусного пула;
    # неоценённые места не получают и идут после них по имени.
    rated = [m for m in models_sorted if m["ext_personal"] is not None]
    unrated = [m for m in models_sorted if m["ext_personal"] is None]
    rated.sort(key=lambda m: (-m["ext_personal"], m.get("id", "")))
    unrated.sort(key=lambda m: (str(m.get("name", "")).casefold(), m.get("id", "")))
    for rank, m in enumerate(rated, start=1):
        m["rank"] = rank
    for m in unrated:
        m["rank"] = None
    models_sorted = rated + unrated
    rated_active = [m for m in rated if is_model_active(m)]
    medals = {m["id"]: place for place, m in enumerate(rated_active[:3], start=1)}

    if highlight:
        # «Подсветка»: пул — весь реестр, статус и чипы — критерии отбора.
        # Текстовый поиск тоже критерий отбора, а не сужение состава: строки
        # остаются на месте, совпадения подсвечиваются, прочие приглушаются.
        models_pool = list(models_sorted)
        for m in models_pool:
            m["hit"] = (
                _status_value_matches(filter_mode, m)
                and model_passes_tags(m, developer_sel, provider_sel, harness_sel)
            )
    else:
        models_pool = [
            m for m in models_sorted
            if model_passes_tags(m, developer_sel, provider_sel, harness_sel)
        ]

    # Живой поиск главной: сервер отдаёт весь пул (после нетекстовых
    # фильтров), а не только совпавшие строки. Клиент переключает hidden по
    # data-search и возвращает строки при очистке поля.
    for m in models_pool:
        m["search_text"] = (
            f"{m.get('name', '')} {m.get('id', '')}".casefold()
        )
        m["matches_query"] = model_matches_query(m, query)

    # Выборка для экспорта: поиск сужает её в обоих режимах — файл не зависит
    # от способа показа. Подсветка считает строки, совпавшие с поиском и
    # прошедшие остальные условия.
    models_visible = [m for m in models_pool if m["matches_query"]]
    highlight_hits = (
        sum(1 for m in models_visible if m["hit"]) if highlight else 0
    )

    return {
        "models_sorted": models_sorted,
        "models_pool": models_pool,
        "models_visible": models_visible,
        "highlight_hits": highlight_hits,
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

INDEX_TEMPLATE = """{% extends "shell.html" %}
{% from "_tag_filter.html" import filter_panel, status_segments with context %}
{% block title %}Benchmark{% endblock %}
{% block body_attrs %}{% if not read_only() %} data-live-search="local" data-live-param="q"{% if filter_view == 'highlight' %} data-live-highlight="1"{% endif %}{% endif %}{% endblock %}
{% block content %}
  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}
  <div class="alert alert-success" role="status"><span class="alert-text">{{ success }}</span></div>
  {% endif %}

  <div class="controls">
    <div class="stats stats-summary"{% if not read_only() %} data-live-count{% endif %}>
      {% if filter_view == 'highlight' %}Моделей: <a href="/settings#models"{% if not read_only() %} data-live-count-value{% endif %}>{{ filtered_count }}</a> · подсвечено <span{% if not read_only() %} data-live-hits-value{% endif %}>{{ highlight_hits }}</span>{% else %}Моделей: <a href="/settings#models"{% if not read_only() %} data-live-count-value{% endif %}>{{ filtered_count }}</a> из {{ models_count }}{% endif %} · Обновлено: {{ updated }}
    </div>
    {% if not read_only() %}
    <span class="visually-hidden" data-live-status role="status" aria-live="polite"></span>
    {% endif %}
    <div class="legend">Итоговый балл — взвешенный результат по оценкам Artificial Analysis: программирование, деловые задачи, знания и точность. Шкала 0–100, выше — лучше.</div>
    {% call filter_panel() %}
      <span class="filter-label">Показывать</span>
      {{ status_segments("filter", filter) }}
      <span class="filter-label">Поиск</span>
      <input type="search" name="q" value="{{ search_query }}" class="filter-search" placeholder="имя или id" aria-label="Поиск по имени или id"{% if not read_only() %} data-live-input onchange="this.form.submit()"{% endif %}>
    {% endcall %}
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
              <tr class="{{ 'archived' if m.status == 'archived' }}{{ (' top-%d' % medals[m.id]) if m.id in medals and show_medals }}{% if filter_view == 'highlight' and highlight_hits %} {{ 'filter-hit' if m.hit and m.matches_query else 'filter-miss' }}{% endif %}" data-search="{{ m.search_text }}" data-rank="{{ m.rank if m.rank is not none else '' }}" data-personal="{{ m.ext_personal if m.ext_personal is not none else '' }}" data-coding="{{ m.ext_coding if m.ext_coding is not none else '' }}" data-knowledge="{{ m.ext_knowledge if m.ext_knowledge is not none else '' }}" data-general="{{ m.ext_general if m.ext_general is not none else '' }}"{% if not read_only() %}{% if filter_view == 'highlight' and m.hit %} data-hit="1"{% endif %}{% if filter_view != 'highlight' and not m.matches_query %} hidden{% endif %}{% endif %}>
                <td class="rank">{% if m.id in medals and show_medals %}<span class="medal">{{ medal_icons[medals[m.id] - 1] }}</span>{% endif %}<span class="rank-num">{{ m.rank if m.rank is not none else '—' }}</span></td>
                <td class="model-cell">
                  <div>
                    <a href="/model/{{ m.id }}" class="edit-link">{{ m.name }}</a>
                    {% if m.status == 'archived' %}<span class="status-pill status-archived">неактивна</span>{% endif %}
                  </div>
                  {% if m.caption %}<div class="model-caption">{{ m.caption }}</div>{% endif %}
                </td>
                <td class="personal-cell">{{ format_external_score(m.ext_personal) }}{% if m.ext_frozen %} <span class="hint">ушла из AA</span>{% endif %}</td>
                <td>{{ format_external_score(m.ext_coding) }}</td>
                <td>{{ format_external_score(m.ext_knowledge) }}</td>
                <td>{{ format_external_score(m.ext_general) }}</td>
              </tr>
              {% endfor %}
            </tbody>
          </table>
        </div>
        {% if filter_view == 'highlight' %}
        <div class="hint" data-live-hit-hint{% if highlight_hits or not filtered_count %} hidden{% endif %}>Ничего не подсвечено — ни одна модель не проходит выбранные условия.</div>
        {% endif %}
        {% if not read_only() %}
        <div class="empty-state" data-live-empty="search"{% if filtered_count %} hidden{% endif %}>
          <span data-live-empty-text>{% if search_query %}Ничего не найдено по запросу «{{ search_query }}».{% else %}Ничего не найдено.{% endif %}</span>
          Сбросьте поиск, чтобы увидеть список.
        </div>
        {% endif %}
        {% elif models_sorted %}
        <div class="empty-state">
          {% if search_query %}
          Ничего не найдено по запросу «{{ search_query }}».
          Сбросьте поиск, чтобы увидеть список.
          {% else %}
          Под выбранный фильтр не попала ни одна модель.
          Сбросьте фильтр, чтобы увидеть список.
          {% endif %}
        </div>
        {% else %}
        <div class="empty-state">
          {% if filter == 'active' %}
          Нет активных моделей. Переключите фильтр или добавьте новую модель.
          {% elif filter == 'inactive' %}
          Нет неактивных (архивных) моделей.
          {% else %}
          Нет моделей. Добавьте модель через «Настройки», чтобы начать.
          {% endif %}
        </div>
        {% endif %}
        {% if filter == 'active' and archived_list and filter_view == 'hide' %}
        <details class="archived-section" data-archived-section{% if not archived_visible %} hidden{% endif %}>
          <summary>Архивные модели (<span data-archived-count>{{ archived_visible }}</span>)</summary>
          <ul>
            {% for a in archived_list %}
            <li data-search="{{ a.search_text }}"{% if not a.matches_query %} hidden{% endif %}>
              <span class="archived-name">
                <a href="{{ url_for('model_page', model_id=a.id, developers=filter_developers_csv or none, providers=filter_providers_csv or none, harnesses=filter_harnesses_csv or none) }}" class="edit-link">{{ a.name }}</a>
                {% if a.caption %}<span class="model-caption">{{ a.caption }}</span>{% endif %}
              </span>
              <span>{{ format_external_score(a.ext_personal) }}{% if a.ext_frozen %} <span class="hint">ушла из AA</span>{% endif %}</span>
            </li>
            {% endfor %}
          </ul>
        </details>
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
      {% if detail_caption %}<span class="model-caption">{{ detail_caption }}</span>{% endif %}
    </span>
    {% if detail.status == 'archived' %}<span class="status-pill status-archived">неактивна</span>{% endif %}
    {% if read_only() %}<span class="btn btn-secondary" title="Запись доступна только администратору." aria-disabled="true">Изменить</span>{% else %}<a href="/edit/{{ detail.id }}" class="btn btn-secondary">Изменить</a>{% endif %}
  </div>

  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}<div class="alert alert-success" role="status">{{ success }}</div>{% endif %}

  {% if detail.external and detail.external.personal is not none %}
  <div class="card" id="external-rating">
    <h2>Внешний рейтинг AA</h2>
    <div class="stats-grid">
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.personal) }}</div><div class="stat-label">Итоговый балл</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.coding) }}</div><div class="stat-label">Программирование</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.knowledge) }}</div><div class="stat-label">Деловые задачи</div></div>
      <div class="stat-card"><div class="stat-value">{{ format_external_score(detail.external.categories.general) }}</div><div class="stat-label">Знания и точность</div></div>
    </div>
    <div class="hint">Официальный AA Index: {{ detail.external.aa_index }} · effort: {{ detail.external.effort_used }} · Итоговый балл {{ external_meta.personal_index_version }} (AA v{{ external_meta.aa_index_version }}) · снимок {{ external_meta.fetched_at[:10] if external_meta.fetched_at else '—' }}</div>
    {% if detail.external.frozen %}<div class="hint">ушла из AA · последнее значение от {{ detail.external.last_seen_at[:10] if detail.external.last_seen_at else '—' }} · AA Index v{{ detail.external.aa_index_version }}</div>{% endif %}
    {% if personal_rank %}<div class="hint">Место {{ personal_rank }} из {{ personal_pool_size }} оценённых</div>{% endif %}
    <ul>
      <li>FrontierCode-AA 2.0 (вес 30): {{ format_external_score(external_evals.get('frontier_code')) }}</li>
      <li>Terminal-Bench 4.1 (вес 20): {{ format_external_score(external_evals.get('terminal_bench')) }}</li>
      <li>AA-Briefcase v1.1 (вес 25, нормировка реконструирована): {{ format_external_score(detail.external.briefcase_norm) }}</li>
      <li>AutomationBench-AA (вес 5): {{ format_external_score(external_evals.get('automation_bench')) }}</li>
      <li>GDP.pdf (вес 5): {{ format_external_score(external_evals.get('gdp_pdf')) }}</li>
      <li>AA-Omniscience Accuracy (вес 5): {{ format_external_score(external_evals.get('omniscience_accuracy')) }}</li>
      <li>AA-Omniscience Non-Hallucination (вес 10): {{ format_external_score(external_evals.get('omniscience_non_hallucination')) }}</li>
    </ul>
    <div class="hint">Как считается: docs/personal-index.md</div>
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


# ─── HTML: Add model page ───────────────────────────────────────────

ADD_TEMPLATE = """{% extends "shell.html" %}
{% from "_tag_filter.html" import filter_panel, status_segments with context %}
{% block title %}Добавить модель — Benchmark{% endblock %}
{% block content %}
<div class="header">
  <h1>Добавить модель</h1>
</div>

{% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
{% if success %}<div class="alert alert-success" role="status">{{ success }}</div>{% endif %}

<div class="card add-form">
  <form method="POST" action="/add_model">
    <div class="form-group">
      <label>Название модели</label>
      <input type="text" name="name" required placeholder="Например: GPT-4o" autofocus>
    </div>
    <div class="form-group">
      <label>Разработчик</label>
      <select name="developer">
        <option value="">— не указано —</option>
        {% for d in developer_options %}<option value="{{ d }}">{{ d }}</option>{% endfor %}
      </select>
    </div>
    <div class="form-group">
      <label>Провайдер</label>
      <select name="provider">
        <option value="">— не указано —</option>
        {% for p in provider_options %}<option value="{{ p }}">{{ p }}</option>{% endfor %}
      </select>
    </div>
    <div class="form-group">
      <label>Харнесс</label>
      <select name="harness">
        <option value="">— не указано —</option>
        {% for h in harness_options %}<option value="{{ h }}">{{ h }}</option>{% endfor %}
      </select>
    </div>
    <div class="hint">
      Значения — из справочника; новое значение можно добавить в разделе
      <a href="/settings#lookups" target="_blank" rel="noopener">Справочники</a> (откроется в новой вкладке).
    </div>
    <div class="form-actions">
      <button type="submit" class="btn btn-primary">Добавить</button>
    </div>
  </form>
</div>

{% call filter_panel() %}{% endcall %}

{% if models_list %}
<div class="card">
  <h2>Уже в списке ({{ models_list|length }})</h2>
  <table>
    <thead><tr><th scope="col">Модель</th><th scope="col">Статус</th><th scope="col"></th></tr></thead>
    <tbody>
      {% for m in models_list %}
      <tr class="{{ 'archived' if m.status == 'archived' }}{% if filter_view == 'highlight' and highlight_hits %} {{ 'filter-hit' if m.hit else 'filter-miss' }}{% endif %}">
        <td>
          <a href="/edit/{{ m.id }}" class="edit-link">{{ m.name }}</a>
          {% if m.caption %}<div class="model-caption">{{ m.caption }}</div>{% endif %}
        </td>
        <td>
          {% if m.status == 'archived' %}<span class="status-pill status-archived">неактивна</span>
          {% else %}<span class="status-pill status-active">активна</span>{% endif %}
        </td>
        <td><a href="/edit/{{ m.id }}" class="btn btn-secondary btn-sm">Изменить</a></td>
      </tr>
      {% endfor %}
    </tbody>
  </table>
  {% if filter_view == 'highlight' and not highlight_hits %}
  <div class="hint">Ничего не подсвечено — ни одна модель не проходит выбранные условия.</div>
  {% endif %}
</div>
{% elif filter_active %}
<div class="card">
  <div class="empty-state">Под выбранный фильтр не попала ни одна модель.</div>
</div>
{% endif %}
{% endblock %}
"""


# ─── HTML: Edit model page ──────────────────────────────────────────

EDIT_TEMPLATE = """{% extends "shell.html" %}
{% block title %}Редактировать модель — Benchmark{% endblock %}
{% block content %}
<div class="header">
  <h1>Редактировать модель</h1>
</div>

{% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
{% if success %}<div class="alert alert-success" role="status">{{ success }}</div>{% endif %}

<div class="card add-form">
  <form method="POST" action="/edit/{{ model.id }}" data-status="{{ model.status }}" data-name="{{ model.name }}" onsubmit="return confirmModelStatus(this)">
    <div class="form-group">
      <label>ID модели</label>
      <input type="text" value="{{ model.id }}" disabled>
      <div class="hint">ID менять нельзя — он стабилен для истории.</div>
    </div>
    <div class="form-group">
      <label>Название модели</label>
      <input type="text" name="name" value="{{ model.name }}" required autofocus>
    </div>
    <div class="form-group">
      <label>Разработчик</label>
      <select name="developer">
        <option value="">— не указано —</option>
        {% for d in developer_options %}
        <option value="{{ d }}" {% if model.developer == d %}selected{% endif %}>{{ d }}</option>
        {% endfor %}
        {% if model.developer and model.developer not in developer_options %}
        <option value="{{ model.developer }}" selected>{{ model.developer }} (вне справочника)</option>
        {% endif %}
      </select>
    </div>
    <div class="form-group">
      <label>Провайдер</label>
      <select name="provider">
        <option value="">— не указано —</option>
        {% for p in provider_options %}
        <option value="{{ p }}" {% if model.provider == p %}selected{% endif %}>{{ p }}</option>
        {% endfor %}
        {% if model.provider and model.provider not in provider_options %}
        <option value="{{ model.provider }}" selected>{{ model.provider }} (вне справочника)</option>
        {% endif %}
      </select>
    </div>
    <div class="form-group">
      <label>Харнесс</label>
      <select name="harness">
        <option value="">— не указано —</option>
        {% for h in harness_options %}
        <option value="{{ h }}" {% if model.harness == h %}selected{% endif %}>{{ h }}</option>
        {% endfor %}
        {% if model.harness and model.harness not in harness_options %}
        <option value="{{ model.harness }}" selected>{{ model.harness }} (вне справочника)</option>
        {% endif %}
      </select>
    </div>
    <div class="hint">
      Значения — из справочника; добавить новые можно в разделе
      <a href="/settings#lookups" target="_blank" rel="noopener">Справочники</a> (откроется в новой вкладке).
      Текущее значение вне справочника сохраняется как есть.
    </div>
    <div class="form-group">
      <label>Статус активности</label>
      <select name="status">
        <option value="active" {% if model.status == 'active' %}selected{% endif %}>Активна</option>
        <option value="archived" {% if model.status == 'archived' %}selected{% endif %}>Неактивна (архив)</option>
      </select>
    </div>
    <div class="form-actions">
      <button type="submit" class="btn btn-primary">Сохранить</button>
      <a href="/model/{{ model.id }}" class="btn btn-secondary ms-2">Отмена</a>
    </div>
  </form>
</div>

<script>
// Подтверждение только для перехода «не архив → архив»: обычное
// сохранение и разархивация диалога не вызывают.
function confirmModelStatus(form) {
  const sel = form.querySelector('select[name="status"]');
  if (form.dataset.status !== 'archived' && sel && sel.value === 'archived') {
    return confirm('Перевести модель «' + form.dataset.name + '» в архив (неактивна)?');
  }
  return true;
}
</script>
{% endblock %}
"""


# ─── HTML: Add task page ────────────────────────────────────────────



# ─── HTML: Edit task page ───────────────────────────────────────────



# ─── HTML: Settings page ────────────────────────────────────────────

SETTINGS_TEMPLATE = """{% extends "shell.html" %}
{% from "_tag_filter.html" import filter_panel, filter_hidden, status_segments with context %}
{% block title %}Настройки — Benchmark{% endblock %}
{% block content %}
  <div class="header">
    <h1>Настройки</h1>
  </div>

  {% if error %}<div class="alert alert-error" role="alert">{{ error }}</div>{% endif %}
  {% if success %}<div class="alert alert-success" role="status">{{ success }}</div>{% endif %}

  <nav class="settings-nav" aria-label="Разделы настроек">
    <a href="#models">Модели</a>
    <a href="#lookups">Справочники</a>
  </nav>

  <div class="stats stats-summary">
    Моделей: <a href="#models">{{ active_models_total }} из {{ models_total }}</a>
  </div>

  <div class="settings-grid">
    <div class="card" id="models">
      <h2>Модели</h2>
      {% call filter_panel() %}
        <span class="filter-label">Показывать</span>
        {{ status_segments("answer_filter", answer_filter) }}
      {% endcall %}
      <div class="model-groups">
        <div class="model-row">
          <span>Всего в реестре</span>
          <span>{{ models_total }}</span>
        </div>
        <details class="model-row">
          <summary>
            <span class="mg-label">Активных</span>
            <span>{{ models_active }}</span>
          </summary>
          <ul class="model-list">
            {% for m in models_active_list %}
            <li>
              <span class="model-list-name">
                <a href="/model/{{ m.id }}" class="edit-link">{{ m.name }}</a>
                {% if m.caption %}<span class="model-caption">{{ m.caption }}</span>{% endif %}
              </span>
            </li>
            {% else %}
            <li class="model-empty">Нет активных моделей</li>
            {% endfor %}
          </ul>
        </details>
        <details class="model-row">
          <summary>
            <span class="mg-label">Неактивных (архив)</span>
            <span>{{ models_archived }}</span>
          </summary>
          <ul class="model-list">
            {% for m in models_archived_list %}
            <li>
              <span class="model-list-name">
                <a href="/model/{{ m.id }}" class="edit-link">{{ m.name }}</a>
                {% if m.caption %}<span class="model-caption">{{ m.caption }}</span>{% endif %}
              </span>
            </li>
            {% else %}
            <li class="model-empty">Нет неактивных моделей</li>
            {% endfor %}
          </ul>
        </details>
      </div>
      <div class="hint">
        Название обязательно; id генерируется автоматически. Разработчик, провайдер и харнесс
        выбираются из справочника (ссылка «Справочники» внизу страницы или
        на странице добавления). Изменить или архивировать — по ссылке
        «Изменить» в списке моделей.
      </div>
      <div class="card-actions">
        {% if read_only() %}<span class="btn btn-primary" title="Запись доступна только администратору." aria-disabled="true">+ Добавить модель</span>{% else %}<a href="/add" class="btn btn-primary">+ Добавить модель</a>{% endif %}
      </div>
    </div>

  </div>

  <div class="card" id="lookups">
    <h2>Справочники</h2>
    <div class="hint">
      Допустимые значения полей «Разработчик», «Провайдер» и «Харнесс» модели — порядок как в
      data/lookups.yaml. Переименование обновляет все модели реестра и
      пересчитывает index; удалить можно только значение, не используемое
      ни одной моделью. Значения реестра вне справочника помечены
      «вне справочника» — их можно внести одной кнопкой.
    </div>
    {% for section in lookup_sections %}
    <div class="lookup-section">
      <h3>{{ section.title }}</h3>
      {% if read_only() %}<fieldset disabled class="lookups-add">{% else %}<form method="POST" action="/lookups/add" class="lookups-add">{% endif %}
        <input type="hidden" name="kind" value="{{ section.kind }}">
        <input type="text" name="value" class="lookup-input" placeholder="Новое значение" aria-label="Новое значение — {{ section.title|lower }}">
        <button type="submit" class="btn btn-primary btn-sm">Добавить</button>
      {% if read_only() %}</fieldset>{% else %}</form>{% endif %}
      <div class="table-wrap">
        <table class="lookups-table">
          <thead>
            <tr><th scope="col">Значение</th><th scope="col">Моделей</th><th scope="col" class="actions-col">Действия</th></tr>
          </thead>
          <tbody>
            {% for row in section.rows %}
            <tr>
              <td>
                {{ row.value }}
                {% if row.external %}<span class="status-pill status-archived">вне справочника</span>{% endif %}
              </td>
              <td>{{ row.count }}</td>
              <td class="actions-col">
                {% if row.external %}
                {% if read_only() %}<fieldset disabled class="form-inline">{% else %}<form method="POST" action="/lookups/promote" class="form-inline">{% endif %}
                  <input type="hidden" name="kind" value="{{ section.kind }}">
                  <input type="hidden" name="value" value="{{ row.value }}">
                  <button type="submit" class="btn btn-secondary btn-sm">внести в справочник</button>
                {% if read_only() %}</fieldset>{% else %}</form>{% endif %}
                {% else %}
                {% if read_only() %}<fieldset disabled class="form-inline">{% else %}<form method="POST" action="/lookups/rename" class="form-inline">{% endif %}
                  <input type="hidden" name="kind" value="{{ section.kind }}">
                  <input type="hidden" name="old" value="{{ row.value }}">
                  <input type="text" name="new" value="{{ row.value }}" class="lookup-input" aria-label="Новое значение для «{{ row.value }}»">
                  <button type="submit" class="btn btn-secondary btn-sm">Переименовать</button>
                {% if read_only() %}</fieldset>{% else %}</form>{% endif %}
                {% if read_only() %}<fieldset disabled class="form-inline ms-1">{% else %}<form method="POST" action="/lookups/delete" class="form-inline ms-1" data-value="{{ row.value }}" onsubmit="return confirmDelete(this)">{% endif %}
                  <input type="hidden" name="kind" value="{{ section.kind }}">
                  <input type="hidden" name="value" value="{{ row.value }}">
                  <button type="submit" class="btn btn-secondary btn-sm"{% if row.count %} disabled title="Значение используют {{ row.count }} моделей"{% endif %}>{% if row.count %}используется у {{ row.count }}{% else %}Удалить{% endif %}</button>
                {% if read_only() %}</fieldset>{% else %}</form>{% endif %}
                {% endif %}
              </td>
            </tr>
            {% endfor %}
          </tbody>
        </table>
      </div>
    </div>
    {% endfor %}
  </div>

<script>
// Значение передаётся через data-value, а не подстановкой в JS-строку.
function confirmDelete(form) {
  return confirm('Удалить значение «' + form.dataset.value + '» из справочника?');
}
</script>
{% endblock %}
"""


# ─── Прекомпиляция шаблонов ─────────────────────────────────────────
# Jinja парсит и компилирует шаблон один раз при импорте, рендер
# переиспользует скомпилированный код (прежний путь пересобирал
# шаблон на каждый запрос, ~21 мс).

INDEX_TEMPLATE = app.jinja_env.from_string(INDEX_TEMPLATE)
MODEL_TEMPLATE = app.jinja_env.from_string(MODEL_TEMPLATE)
ADD_TEMPLATE = app.jinja_env.from_string(ADD_TEMPLATE)
EDIT_TEMPLATE = app.jinja_env.from_string(EDIT_TEMPLATE)
SETTINGS_TEMPLATE = app.jinja_env.from_string(SETTINGS_TEMPLATE)


# ─── Routes ─────────────────────────────────────────────────────────


@app.route("/model/<model_id>")
def model_page(model_id: str):
    index_data = ensure_index()
    registry = {m["id"]: m for m in memo_models() if m.get("id")}
    detail = get_model_detail(index_data, model_id, registry=registry)
    if detail is None:
        return (
            "<h1>404</h1><p>Модель не найдена</p>"
            '<p><a href="/">Назад к рейтингу</a></p>'
        ), 404

    # Внешний рейтинг AA (Personal Index): свежий снапшот, без записи в кэш.
    # Снапшот и карта читаются один раз — секция и подоценки из одного снимка.
    _snapshot = load_snapshot()
    _aa_map = load_aa_map()
    ext_section = build_external_section([model_id], _snapshot, _aa_map)
    detail["external"] = ext_section["models"].get(model_id)
    external_meta = section_meta(ext_section)
    external_evals = snapshot_entry_for(model_id, _snapshot, _aa_map).get(
        "evaluations", {}
    )

    models = index_data.get("models", {})
    for mid, info in models.items():
        info.setdefault("id", mid)
        info.setdefault("status", "active")

    # Место по «Итоговый балл» среди оценённых активных моделей.
    active_ids = [mid for mid, info in models.items() if is_model_active(info)]
    active_section = build_external_section(active_ids, _snapshot, _aa_map)
    rated_active = sorted(
        (
            mid for mid in active_ids
            if (active_section["models"].get(mid) or {}).get("personal") is not None
        ),
        key=lambda mid: (-active_section["models"][mid]["personal"], mid),
    )
    personal_rank = (
        rated_active.index(model_id) + 1 if model_id in rated_active else None
    )

    return MODEL_TEMPLATE.render(
        detail=detail,
        detail_caption=format_model_caption(detail),
        personal_rank=personal_rank,
        personal_pool_size=len(rated_active),
        external_meta=external_meta,
        external_evals=external_evals,
        format_external_score=format_external_score,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Рейтинг", "href": "/"},
            {"label": detail["name"]},
        ],
    )

def parse_page_param(raw: str | None) -> int:
    """Номер страницы из URL: положительное целое, иначе 1.

    Значение выше числа страниц не обрезается здесь — верхняя граница
    накладывается на реальное число страниц блока.
    """
    try:
        value = int(str(raw or "1").strip())
    except (TypeError, ValueError):
        return 1
    return value if value > 0 else 1


@app.route("/")
def leaderboard():
    index_data = ensure_index()

    models = index_data.get("models", {})
    for mid, info in models.items():
        info.setdefault("id", mid)
        info.setdefault("status", "active")

    # Общие параметры страницы и экспорта: режим, чипы, поиск, сортировка
    state = rating_request_state(models)
    filter_mode = state["filter_mode"]
    query = state["query"]

    filter_ctx = filter_panel_context(
        models,
        action="/",
        reset_url=url_for("leaderboard"),
        reset_extra=filter_mode != "active" or bool(query),
        reset_other_active=filter_mode != "active",
        live_reset=True,
        facet_pool=[
            info for info in models.values()
            if _status_value_matches(filter_mode, info)
        ],
        status_pool=list(models.values()),
        status_param="filter",
        status_selected=filter_mode,
    )
    developer_sel = state["developer_sel"]
    provider_sel = state["provider_sel"]
    harness_sel = state["harness_sel"]
    filter_view = filter_ctx["filter_view"]
    highlight = state["highlight"]

    # Пул, места/медали и видимые строки — общий конвейер с экспортом
    # (rating_selection); сортировка по клику только переупорядочивает
    # вывод, места и медали не пересчитываются.
    selection = rating_selection(
        index_data, filter_mode, developer_sel, provider_sel, harness_sel,
        highlight, query,
    )
    models_sorted = selection["models_sorted"]
    models_pool = sort_rating_rows(
        selection["models_pool"], state["sort"], state["direction"],
    )
    # Видимые строки — подмножество отсортированного пула, поэтому порядок
    # тот же, что при отдельной сортировке (сортировка стабильна).
    models_visible = [m for m in models_pool if m["matches_query"]]
    highlight_hits = selection["highlight_hits"]
    external_meta = selection.get("external_meta", {})
    # В подсветке таблица не сужается поиском: счётчик «Моделей» показывает
    # весь пул, а «подсвечено» — отобранные строки (см. rating_selection).
    filtered_count = len(models_pool) if highlight else len(models_visible)

    medals = selection.get("medals", {})
    show_medals = filter_mode != "inactive" or highlight
    archived_list = sorted(
        (info for info in models.values() if not is_model_active(info)),
        key=lambda m: (str(m.get("name", "")).casefold(), m.get("id", "")),
    )
    archived_list = [
        info for info in archived_list
        if model_passes_tags(info, developer_sel, provider_sel, harness_sel)
    ]
    # Копии строк: подпись зависит от запроса (переключатель «Отражать
    # атрибуты модели»), а мемо-индекс общий для всех запросов — правка
    # оригинала залипла бы подписью до следующего перезапуска.
    archived_list = [dict(info) for info in archived_list]
    archived_section = build_external_section(
        [info["id"] for info in archived_list], load_snapshot(), load_aa_map()
    )
    for info in archived_list:
        info["caption"] = page_caption(info)
        ext = archived_section["models"].get(info["id"]) or {}
        info["ext_personal"] = ext.get("personal")
        info["ext_frozen"] = bool(ext.get("frozen"))
        # Живой поиск сужает и секцию архива: сервер отдаёт все архивные
        # строки (после чипов), клиент переключает hidden по data-search, а
        # без скрипта несовпавшие пункты скрыты уже в разметке.
        info["search_text"] = (
            f"{info.get('name', '')} {info.get('id', '')}".casefold()
        )
        info["matches_query"] = model_matches_query(info, query)
    archived_visible = sum(1 for info in archived_list if info["matches_query"])

    return INDEX_TEMPLATE.render(
        models_sorted=models_sorted,
        models_pool=models_pool,
        models_visible=models_visible,
        models_count=len(models),
        filtered_count=filtered_count,
        highlight_hits=highlight_hits,
        show_medals=show_medals,
        medals=medals,
        medal_icons=["🥇", "🥈", "🥉"],
        archived_list=archived_list,
        archived_visible=archived_visible,
        updated=index_data.get("updated", ""),
        filter=filter_mode,
        **filter_ctx,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        search_query=query,
        **rating_sort_context(),
        export_rating_urls=rating_export_urls(),
        format_external_score=format_external_score,
        external_meta=external_meta,
    )


# ─── Экспорт выборок (change console-wave3-data-scale) ──────────────


@app.route("/export/rating.csv")
def export_rating_csv():
    return _rating_export("csv")


@app.route("/export/rating.json")
def export_rating_json():
    return _rating_export("json")


def _rating_export(fmt: str):
    """Экспорт текущей выборки рейтинга: фильтры, поиск и порядок строк —
    как в таблице страницы (общий конвейер rating_selection)."""
    index_data = ensure_index()
    models = index_data.get("models", {})
    state = rating_request_state(models)
    selection = rating_selection(
        index_data, state["filter_mode"], state["developer_sel"],
        state["provider_sel"], state["harness_sel"], state["highlight"],
        state["query"],
    )
    rows = sort_rating_rows(
        selection["models_visible"], state["sort"], state["direction"],
    )
    data = [
        {
            "place": m.get("rank"),
            "id": m.get("id", ""),
            "name": m.get("name", ""),
            "developer": str(m.get("developer") or "").strip(),
            "provider": str(m.get("provider") or "").strip(),
            "harness": str(m.get("harness") or "").strip(),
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
        header = ["Место", "id", "Имя", "Разработчик", "Провайдер", "Харнесс",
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
            "filter": state["filter_mode"],
            "developers": sorted(state["developer_sel"]),
            "providers": sorted(state["provider_sel"]),
            "harnesses": sorted(state["harness_sel"]),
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


@app.route("/add")
def add_page():
    index_data = ensure_index()
    models_data = index_data.get("models", {})

    # Модели «Уже в списке»: актуальный ELO из index.json, с подписями
    models_list = []
    for mid, info in models_data.items():
        models_list.append({
            "id": mid,
            "name": info.get("name", mid),
            "status": info.get("status", "active"),
            "developer": info.get("developer", ""),
            "provider": info.get("provider", ""),
            "harness": info.get("harness", ""),
            "caption": page_caption(info),
        })
    models_list.sort(key=lambda m: m["name"].lower())

    filter_ctx = filter_panel_context(
        models_data,
        action="/add",
        reset_url=url_for("add_page"),
        facet_pool=list(models_data.values()),
    )
    developer_sel = filter_ctx["filter_developer_sel"]
    provider_sel = filter_ctx["filter_provider_sel"]
    harness_sel = filter_ctx["filter_harness_sel"]
    filter_view = filter_ctx["filter_view"]
    highlight = filter_view == "highlight"
    if highlight:
        # «Подсвечивать»: список не сужается, отобранные строки помечаются.
        for m in models_list:
            m["hit"] = model_passes_tags(
                m, developer_sel, provider_sel, harness_sel
            )
        highlight_hits = sum(1 for m in models_list if m["hit"])
    else:
        models_list = [
            m for m in models_list
            if model_passes_tags(m, developer_sel, provider_sel, harness_sel)
        ]
        highlight_hits = 0

    # Разработчик, провайдер и харнесс — выпадающие списки только из справочника
    lookup_data = load_lookups()

    return ADD_TEMPLATE.render(
        models_list=models_list,
        highlight_hits=highlight_hits,
        developer_options=lookup_data["developers"],
        provider_options=lookup_data["providers"],
        harness_options=lookup_data["harnesses"],
        **filter_ctx,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Рейтинг", "href": "/"},
            {"label": "Настройки", "href": "/settings"},
            {"label": "Добавить модель"},
        ],
    )


@app.route("/add_model", methods=["POST"])
def add_model():
    name = request.form.get("name", "").strip()
    developer = request.form.get("developer", "").strip()
    provider = request.form.get("provider", "").strip()
    harness = request.form.get("harness", "").strip()

    if not name:
        return redirect(url_for("add_page", error="Введите название модели"))

    models_path = MODELS_PATH
    if not models_path.exists():
        return redirect(url_for("add_page", error="models.yaml не найден"))

    # Разработчик, провайдер и харнесс — пустые или значения из справочника
    for kind, value, label in (
        ("developer", developer, "Разработчик"),
        ("provider", provider, "Провайдер"),
        ("harness", harness, "Харнесс"),
    ):
        if value and not has_value(kind, value):
            return redirect(url_for(
                "add_page",
                error=f"{label} «{value}» отсутствует в справочнике: добавьте значение в разделе «Справочники».",
            ))

    text = models_path.read_text(encoding="utf-8")
    models, preamble = parse_existing(text)

    existing_ids = [m["id"] for m in models]
    model_id = slugify(name, existing_ids)

    new_model = {
        "id": model_id,
        "name": name,
        "developer": developer,
        "provider": provider,
        "harness": harness,
        "version": "",
        "released": "",
        "added": date.today().isoformat(),
        "status": "active",
        "notes": "",
    }
    models.append(new_model)
    models.sort(key=lambda m: m["id"])

    out = preamble.rstrip() + "\n\nmodels:\n"
    for m in models:
        out += format_model(m) + "\n"

    models_path.write_text(out, encoding="utf-8")

    index_data = generate_index()
    save_index(index_data)

    return redirect(url_for("add_page", success=f"Модель «{name}» добавлена."))


@app.route("/settings")
def settings_page():
    index_data = ensure_index()
    models = index_data.get("models", {})

    # Фильтр плашки «Модели»: active / all / inactive (по умолчанию active).
    answer_filter = valid_answer_filter(request.args.get("answer_filter"))
    hidden_fields = [{"name": "answer_filter", "value": answer_filter}]
    status_models = list(models.values())
    facet_models = [
        info for info in models.values()
        if _status_value_matches(answer_filter, info)
    ]
    filter_ctx = filter_panel_context(
        models,
        action="/settings",
        reset_url=url_for("settings_page"),
        hidden_fields=hidden_fields,
        facet_pool=facet_models,
        status_pool=status_models,
        status_param="answer_filter",
        status_selected=answer_filter,
        reset_extra=answer_filter != "active",
    )
    developer_sel = filter_ctx["filter_developer_sel"]
    provider_sel = filter_ctx["filter_provider_sel"]
    harness_sel = filter_ctx["filter_harness_sel"]
    filter_view = filter_ctx["filter_view"]
    highlight = filter_view == "highlight"

    models_active_list, models_archived_list = [], []
    for mid, info in models.items():
        entry = {
            "id": mid,
            "name": info.get("name", mid),
            "developer": info.get("developer", ""),
            "provider": info.get("provider", ""),
            "harness": info.get("harness", ""),
            "caption": page_caption(info),
        }
        # В «Подсвечивать» фильтр не сужает раскрытые списки и счётчики.
        if not highlight and not model_passes_tags(
            entry, developer_sel, provider_sel, harness_sel
        ):
            continue
        if is_model_active(info):
            models_active_list.append(entry)
        else:
            models_archived_list.append(entry)
    models_active_list.sort(key=lambda m: m["name"].lower())
    models_archived_list.sort(key=lambda m: m["name"].lower())

    n_active_models = sum(1 for info in models.values() if is_model_active(info))


    # Секция «Справочники»: значения справочника + счётчики моделей;
    # значения реестра вне справочника — отдельными строками в конце.
    lookup_data = load_lookups()
    lookup_sections = []
    for kind, title, plural in (
        ("developer", "Разработчики", "developers"),
        ("provider", "Провайдеры", "providers"),
        ("harness", "Харнессы", "harnesses"),
    ):
        values = lookup_data[plural]
        counts: dict[str, int] = {}
        for info in models.values():
            val = str(info.get(kind) or "").strip()
            if val:
                counts[val] = counts.get(val, 0) + 1
        rows = [
            {"value": v, "count": counts.get(v, 0), "external": False}
            for v in values
        ]
        known = set(values)
        rows += [
            {"value": v, "count": counts[v], "external": True}
            for v in sorted((c for c in counts if c not in known), key=str.lower)
        ]
        lookup_sections.append({"kind": kind, "title": title, "rows": rows})

    return SETTINGS_TEMPLATE.render(
        models_total=len(models),
        models_active=len(models_active_list),
        models_archived=len(models_archived_list),
        models_active_list=models_active_list,
        models_archived_list=models_archived_list,
        answer_filter=answer_filter,
        active_models_total=n_active_models,
        lookup_sections=lookup_sections,
        **filter_ctx,
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Рейтинг", "href": "/"},
            {"label": "Настройки"},
        ],
    )


def _settings_redirect(error: str = "", success: str = ""):
    """Redirect на /settings с одним сообщением (error или success)."""
    params: dict = {}
    if error:
        params["error"] = error
    elif success:
        params["success"] = success
    return redirect(url_for("settings_page", **params))


def _settings_filter_params(models: dict) -> dict:
    """Параметры блока «Фильтр» /settings из формы/query — для redirect.

    Возвращает answer_filter и непустые agents/providers/only_debts и
    не-дефолтные настройки отображения view/chips/captions, чтобы POST-действия
    страницы не теряли состояние фильтров и режим.
    """
    params: dict = {
        "answer_filter": valid_answer_filter(request.values.get("answer_filter")),
    }
    for key, param, plural in (
        ("developer", "developers", "developers"),
        ("provider", "providers", "providers"),
        ("harness", "harnesses", "harnesses"),
    ):
        csv = _tags_csv(_parse_tag_tokens(
            _tag_query_csv(request.values, param), _tag_values(models, key)[0],
        ))
        if csv:
            params[param] = csv
    if (request.values.get("only_debts") or "").strip() == "1":
        params["only_debts"] = "1"
    view = valid_filter_view(request.values.get("view"))
    if view != "hide":
        params["view"] = view
    chips = valid_chips_order(request.values.get("chips"))
    if chips != "alpha":
        params["chips"] = chips
    # Подписи: дефолт — видны, поэтому в redirect попадает только
    # отклонение «скрыты» (`captions=hide`).
    if valid_captions_state(request.values.get("captions")) == "hide":
        params["captions"] = "hide"
    return params


# kind → название списка для сообщений пользователю и ключ в lookups.yaml
LOOKUP_KIND_TITLES = {
    "developer": "разработчиков",
    "provider": "провайдеров",
    "harness": "харнессов",
}
LOOKUP_KIND_PLURALS = {
    "developer": "developers",
    "provider": "providers",
    "harness": "harnesses",
}


@app.route("/lookups/add", methods=["POST"])
def lookup_add():
    kind = request.form.get("kind", "").strip()
    value = request.form.get("value", "").strip()
    if kind not in LOOKUP_KIND_TITLES:
        return _settings_redirect(error="Неизвестный справочник")
    if not value:
        return _settings_redirect(error="Введите значение")
    existing = find_value(kind, value)
    if existing:
        return _settings_redirect(error=f"Значение уже есть в справочнике: {existing}")
    if not add_value(kind, value):
        return _settings_redirect(error=f"Не удалось добавить значение: {value}")
    return _settings_redirect(
        success=f"В справочник {LOOKUP_KIND_TITLES[kind]} добавлено значение: {value}",
    )


@app.route("/lookups/promote", methods=["POST"])
def lookup_promote():
    kind = request.form.get("kind", "").strip()
    value = request.form.get("value", "").strip()
    if kind not in LOOKUP_KIND_TITLES:
        return _settings_redirect(error="Неизвестный справочник")
    if not value:
        return _settings_redirect(error="Введите значение")
    existing = find_value(kind, value)
    if existing:
        return _settings_redirect(error=f"Значение уже есть в справочнике: {existing}")
    if not add_value(kind, value):
        return _settings_redirect(error=f"Не удалось внести значение: {value}")
    return _settings_redirect(
        success=f"Значение «{value}» внесено в справочник {LOOKUP_KIND_TITLES[kind]}",
    )


@app.route("/lookups/rename", methods=["POST"])
def lookup_rename():
    kind = request.form.get("kind", "").strip()
    old = request.form.get("old", "").strip()
    new = request.form.get("new", "").strip()
    if kind not in LOOKUP_KIND_TITLES:
        return _settings_redirect(error="Неизвестный справочник")
    if not new:
        return _settings_redirect(error="Введите новое значение")
    if new == old:
        return _settings_redirect(error="Новое значение совпадает с текущим")
    existing = find_value(kind, new)
    if existing and existing != old:
        return _settings_redirect(error=f"Значение уже есть в справочнике: {existing}")

    lookup_data = load_lookups()
    values = lookup_data[LOOKUP_KIND_PLURALS[kind]]
    if old not in values:
        return _settings_redirect(error=f"Значение «{old}» не найдено в справочнике")

    models_path = MODELS_PATH
    if not models_path.exists():
        return _settings_redirect(error="data/models.yaml не найден")
    text = models_path.read_text(encoding="utf-8")
    models, preamble = parse_existing(text)

    # Справочник: переименование с сохранением позиции в списке
    values[values.index(old)] = new
    save_lookups(lookup_data)

    # Реестр: каскад по всем моделям со старым значением
    updated = 0
    for m in models:
        if str(m.get(kind) or "").strip() == old:
            m[kind] = new
            updated += 1
    models.sort(key=lambda m: m["id"])
    out = preamble.rstrip() + "\n\nmodels:\n"
    for m in models:
        out += format_model(m) + "\n"
    models_path.write_text(out, encoding="utf-8")

    index_data = generate_index()
    save_index(index_data)
    return _settings_redirect(
        success=f"Значение «{old}» переименовано в «{new}»: обновлено моделей — {updated}.",
    )


@app.route("/lookups/delete", methods=["POST"])
def lookup_delete():
    kind = request.form.get("kind", "").strip()
    value = request.form.get("value", "").strip()
    if kind not in LOOKUP_KIND_TITLES:
        return _settings_redirect(error="Неизвестный справочник")
    if not value:
        return _settings_redirect(error="Введите значение")

    lookup_data = load_lookups()
    values = lookup_data[LOOKUP_KIND_PLURALS[kind]]
    if value not in values:
        return _settings_redirect(error=f"Значение «{value}» не найдено в справочнике")

    index_data = ensure_index()
    count = sum(
        1 for info in index_data.get("models", {}).values()
        if str(info.get(kind) or "").strip() == value
    )
    if count:
        return _settings_redirect(
            error=f"Значение «{value}» используется у {count} моделей — удаление запрещено",
        )
    values.remove(value)
    save_lookups(lookup_data)
    return _settings_redirect(success=f"Значение «{value}» удалено из справочника")


@app.route("/edit/<model_id>")
def edit_page(model_id: str):
    index_data = ensure_index()
    info = index_data.get("models", {}).get(model_id)
    if not info:
        return redirect(url_for("leaderboard", error="Модель не найдена"))

    # Разработчик, провайдер и харнесс — выпадающие списки только из справочника
    lookup_data = load_lookups()

    return EDIT_TEMPLATE.render(
        model={
            "id": model_id,
            "name": info.get("name", ""),
            "status": info.get("status", "active"),
            "developer": str(info.get("developer") or "").strip(),
            "provider": str(info.get("provider") or "").strip(),
            "harness": str(info.get("harness") or "").strip(),
        },
        developer_options=lookup_data["developers"],
        provider_options=lookup_data["providers"],
        harness_options=lookup_data["harnesses"],
        error=request.args.get("error", ""),
        success=request.args.get("success", ""),
        crumbs=[
            {"label": "Рейтинг", "href": "/"},
            {"label": info.get("name", model_id), "href": f"/model/{model_id}"},
            {"label": "Редактирование"},
        ],
    )


@app.route("/edit/<model_id>", methods=["POST"])
def edit_model(model_id: str):
    name = request.form.get("name", "").strip()
    status = request.form.get("status", "").strip()
    developer = request.form.get("developer", "").strip()
    provider = request.form.get("provider", "").strip()
    harness = request.form.get("harness", "").strip()

    if not name:
        return redirect(url_for("edit_page", model_id=model_id, error="Введите название модели"))

    if status not in ("active", "archived"):
        return redirect(url_for("edit_page", model_id=model_id, error="Неверный статус"))

    # Разработчик, провайдер и харнесс: пустое значение, значение из
    # справочника или текущее значение модели без изменений (вне справочника).
    index_data = ensure_index()
    current = index_data.get("models", {}).get(model_id, {})
    for kind, value, label in (
        ("developer", developer, "Разработчик"),
        ("provider", provider, "Провайдер"),
        ("harness", harness, "Харнесс"),
    ):
        current_value = str(current.get(kind) or "").strip()
        if value and value != current_value and not has_value(kind, value):
            return redirect(url_for(
                "edit_page", model_id=model_id,
                error=f"{label} «{value}» отсутствует в справочнике: добавьте значение в разделе «Справочники».",
            ))

    if not update_model(model_id, name, status, developer, provider, harness):
        return redirect(url_for("leaderboard", error="Не удалось обновить модель"))

    status_label = "активна" if status == "active" else "неактивна (архив)"
    return redirect(url_for(
        "model_page",
        model_id=model_id,
        success=f"Модель «{name}» обновлена, статус: {status_label}.",
    ))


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
