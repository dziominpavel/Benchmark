"""Внешний рейтинг Artificial Analysis: Personal Index (capability
external-rating, change benchmark-v2-personal-index).

Чистый расчёт без сети: снапшот (data/external/aa_snapshot.json) и
таблица соответствий (data/external/aa_map.yaml) -> секция `external`
в data/index.json. Сеть живёт только в tools/sync_aa.py.

Математика и правила null/effort/residual — docs/personal-index.md.
"""

from __future__ import annotations

import json
from pathlib import Path

PERSONAL_INDEX_VERSION = "p1"

BASE_DIR = Path(__file__).resolve().parent.parent
EXTERNAL_DIR = BASE_DIR / "data" / "external"
SNAPSHOT_PATH = EXTERNAL_DIR / "aa_snapshot.json"
AA_MAP_PATH = EXTERNAL_DIR / "aa_map.yaml"

# Ключи снапшота: 9 оценок AA, Omniscience — две подоценки (10 ключей).
# Percent-оценки 0..100, aa_briefcase — Elo.
EVALUATION_KEYS = (
    "aa_briefcase",
    "automation_bench",
    "gdp_pdf",
    "frontier_code",
    "terminal_bench",
    "terminal_bench_science",
    "critpt_hard",
    "omniscience_accuracy",
    "omniscience_non_hallucination",
    "hle_diamond",
)
PERCENT_KEYS = tuple(k for k in EVALUATION_KEYS if k != "aa_briefcase")

# Официальные веса Intelligence Index v5 (для residual-нормировки Briefcase).
OFFICIAL_WEIGHTS = {
    "aa_briefcase": 0.15,
    "automation_bench": 0.05,
    "gdp_pdf": 0.05,
    "frontier_code": 0.15,
    "terminal_bench": 0.10,
    "terminal_bench_science": 0.15,
    "critpt_hard": 0.10,
    "omniscience_accuracy": 0.10,
    "omniscience_non_hallucination": 0.05,
    "hle_diamond": 0.10,
}

# Веса Personal Index p1 (проценты, сумма 100).
PERSONAL_WEIGHTS = {
    "frontier_code": 30,
    "terminal_bench": 20,
    "aa_briefcase": 25,
    "automation_bench": 5,
    "gdp_pdf": 5,
    "omniscience_accuracy": 5,
    "omniscience_non_hallucination": 10,
    "hle_diamond": 0,
    "terminal_bench_science": 0,
    "critpt_hard": 0,
}

# Категории доски и ключи сортировки внешнего рейтинга — единый реестр:
# server.py, export_web.py и mirror.js строят порядки от этих кортежей.
CATEGORY_KEYS = ("coding", "knowledge", "general")
EXTERNAL_SORT_KEYS = ("personal",) + CATEGORY_KEYS


def _clip(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def briefcase_norm(aa_index: float, evaluations: dict) -> float:
    """Residual-нормировка AA-Briefcase (публикуется только как Elo)."""
    others = sum(
        OFFICIAL_WEIGHTS[k] * float(evaluations[k])
        for k in EVALUATION_KEYS
        if k != "aa_briefcase"
    )
    return _clip((float(aa_index) - others) / OFFICIAL_WEIGHTS["aa_briefcase"])


def validate_evaluations(evaluations: dict, aa_index) -> list[str]:
    """Проблемы вектора подоценок; пустой список = валиден."""
    problems: list[str] = []
    if aa_index is None or not (0 <= float(aa_index) <= 100):
        problems.append(f"aa_index вне 0..100: {aa_index!r}")
    for key in EVALUATION_KEYS:
        if key not in evaluations or evaluations[key] is None:
            problems.append(f"отсутствует подоценка {key}")
            continue
        try:
            value = float(evaluations[key])
        except (TypeError, ValueError):
            problems.append(f"подоценка {key} не число: {evaluations[key]!r}")
            continue
        if key == "aa_briefcase":
            if value <= 0:
                problems.append(f"aa_briefcase (Elo) должен быть > 0: {value}")
        elif key in PERCENT_KEYS and not (0 <= value <= 100):
            problems.append(f"подоценка {key} вне 0..100: {value}")
    return problems


def personal_and_categories(evaluations: dict, aa_index):
    """(personal, categories, briefcase_norm) или (None, null-категории, None).

    Любая отсутствующая подоценка -> null без импутации.
    """
    null_cats = {key: None for key in CATEGORY_KEYS}
    if aa_index is None or any(evaluations.get(k) is None for k in EVALUATION_KEYS):
        return None, null_cats, None
    ev = {k: float(evaluations[k]) for k in EVALUATION_KEYS}
    bnorm = briefcase_norm(aa_index, ev)
    ev["aa_briefcase"] = bnorm
    personal = sum(PERSONAL_WEIGHTS[k] * ev[k] for k in EVALUATION_KEYS) / 100.0
    categories = {
        "coding": 0.6 * ev["frontier_code"] + 0.4 * ev["terminal_bench"],
        "knowledge": (
            25 * ev["aa_briefcase"] + 5 * ev["automation_bench"] + 5 * ev["gdp_pdf"]
        ) / 35.0,
        "general": (
            5 * ev["omniscience_accuracy"]
            + 10 * ev["omniscience_non_hallucination"]
        ) / 15.0,
    }
    return personal, categories, bnorm


def _unquote(val: str) -> str:
    val = val.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
        return val[1:-1]
    return val


def parse_aa_map(text: str) -> dict:
    """Парсит aa_map.yaml: {id: {"aa_slug": ..., "effort": ...}}.

    Формат файла фиксирован (см. шапку aa_map.yaml); полный YAML-парсер
    проекту не нужен (как models.yaml в elo.py).
    """
    result: dict[str, dict] = {}
    current: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or line == "models:":
            continue
        if not raw.startswith((" ", "\t")):
            continue
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip().rstrip(":")
        val = _unquote(val)
        indent = len(raw) - len(raw.lstrip())
        if indent <= 2 and not line.startswith(("aa_slug", "effort")):
            current = key
            result.setdefault(current, {})
        elif current is not None and key in ("aa_slug", "effort"):
            result[current][key] = val
    return {mid: m for mid, m in result.items() if m.get("aa_slug")}


def load_aa_map(path: Path | None = None) -> dict:
    path = path or AA_MAP_PATH
    try:
        return parse_aa_map(path.read_text(encoding="utf-8"))
    except OSError:
        return {}


def load_snapshot(path: Path | None = None) -> dict | None:
    path = path or SNAPSHOT_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None


def write_json_atomic(path: Path, payload, *, indent=2, sort_keys=False,
                      trailing_newline=False, mkdir=False) -> None:
    """Атомарная запись JSON (tmp + replace) — единый путь для
    index.json (elo.py) и снапшота (sync_aa.py) с сохранением
    байтового формата каждого вызывающего места."""
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        payload, ensure_ascii=False, indent=indent, sort_keys=sort_keys
    )
    if trailing_newline:
        text += "\n"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def snapshot_entry_for(model_id: str, snapshot: dict | None, aa_map: dict) -> dict:
    """Сырая запись снапшота одной записи реестра ({} если нет маппинга)."""
    if not snapshot:
        return {}
    slug = (aa_map.get(model_id) or {}).get("aa_slug", "")
    return (snapshot.get("models", {}) or {}).get(slug) or {}


def section_meta(section: dict) -> dict:
    """Метаданные происхождения внешнего рейтинга для шаблонов."""
    return {
        "fetched_at": section.get("fetched_at"),
        "personal_index_version": section.get("personal_index_version"),
        "aa_index_version": section.get("aa_index_version"),
    }


def _null_entry() -> dict:
    return {
        "personal": None,
        "categories": {key: None for key in CATEGORY_KEYS},
        "aa_index": None,
        "effort_used": None,
        "briefcase_norm": None,
    }


def build_external_section(model_ids, snapshot: dict | None, aa_map: dict) -> dict:
    """Секция `external` для index.json. Без сети и без падений:
    отсутствующий снапшот/карта дают null-значения моделей."""
    section = {
        "personal_index_version": PERSONAL_INDEX_VERSION,
        "aa_index_version": None,
        "fetched_at": None,
        "models": {},
    }
    if not snapshot:
        section["models"] = {mid: _null_entry() for mid in model_ids}
        return section
    section["aa_index_version"] = snapshot.get("aa_index_version")
    section["fetched_at"] = snapshot.get("fetched_at")
    snap_models = snapshot.get("models", {})
    for mid in model_ids:
        mapping = aa_map.get(mid)
        entry = snap_models.get(mapping["aa_slug"]) if mapping else None
        if not entry:
            section["models"][mid] = _null_entry()
            continue
        evaluations = entry.get("evaluations", {})
        personal, categories, bnorm = personal_and_categories(
            evaluations, entry.get("aa_index")
        )
        section["models"][mid] = {
            "personal": personal,
            "categories": categories,
            "aa_index": entry.get("aa_index"),
            "effort_used": entry.get("effort_used"),
            "briefcase_norm": bnorm,
        }
    return section
