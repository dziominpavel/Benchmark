#!/usr/bin/env python3
"""render_helpers.py — helpers для рендеринга профиля модели.

Используются tools/server.py: форматирование внешнего балла AA
(`format_external_score`) и агрегация метаданных страницы модели
(`get_model_detail`).
"""

from __future__ import annotations

import json


def island_script(island_id: str, payload: dict, sort_keys: bool = False) -> str:
    """JSON-остров как script-тег (`</` экранируется от обрыва блока).

    Единая реализация для острова зеркала (export_web, sort_keys=True —
    детерминированный вывод) и острова страницы сравнения (server.py,
    порядок вставки = порядок мест рейтинга)."""
    data = json.dumps(
        payload, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":")
    )
    return (
        f'<script type="application/json" id="{island_id}">'
        + data.replace("</", "<\\/")
        + "</script>"
    )


def format_external_score(value, fixed: bool = False) -> str:
    """Personal/категория внешнего рейтинга: 1 знак, null — «N/A».
    fixed — зафиксированная оценка старой-эры модели: префикс «≈»."""
    if value is None:
        return "N/A"
    text = f"{float(value):.1f}"
    return f"≈{text}" if fixed else text


def format_progress(value) -> str:
    """Progress Index v1: целое как на графиках AA, null — «N/A»."""
    if value is None:
        return "N/A"
    number = float(value)
    import math

    return str(math.floor(number + 0.5)) if number >= 0 else str(math.ceil(number - 0.5))


def format_price(value) -> str:
    """Цена $/1M и $/task: 2 знака; ноль — «$0.00»; положительная
    меньше $0.01 — 3 знака (значение не врёт округлением вверх);
    null — «N/A»."""
    if value is None:
        return "N/A"
    price = float(value)
    if price == 0:
        return "$0.00"
    if price < 0.01:
        return f"${price:.3f}"
    return f"${price:.2f}"


def format_token_count(value) -> str:
    """Токены на задачу в масштабе AA («60.9M», «347k»); null — «N/A»."""
    if value is None:
        return "N/A"
    tokens = float(value)
    if tokens >= 1_000_000:
        return f"{tokens / 1_000_000:g}M"
    if tokens >= 1_000:
        return f"{tokens / 1_000:g}k"
    return f"{tokens:g}"


def format_score_pct(value) -> str:
    """Процент ширины шкалы 0–100 с одним знаком; None — «0.0»."""
    if value is None:
        return "0.0"
    return f"{float(value):.1f}"


def get_model_detail(index_data: dict, model_id: str) -> dict | None:
    """Агрегирует данные страницы модели из кэша index.json.

    Возвращает None для неизвестного id.
    Иначе: id, name, meta (только дата добавления, если задана).
    """
    models = index_data.get("models", {})
    info = models.get(model_id)
    if info is None:
        return None

    added = str(info.get("added") or "").strip()
    meta: list[dict] = []
    if added:
        meta.append({"label": "Добавлена", "value": added})

    return {
        "id": model_id,
        "name": info.get("name", model_id),
        "meta": meta,
    }
