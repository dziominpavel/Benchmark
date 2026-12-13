#!/usr/bin/env python3
"""render_helpers.py — helpers для рендеринга профиля модели.

Используются tools/server.py: форматирование внешнего балла AA
(`format_external_score`) и агрегация метаданных страницы модели
(`get_model_detail`).
"""

from __future__ import annotations


def format_external_score(value) -> str:
    """Personal/категория внешнего рейтинга: 1 знак, null — «нет данных AA»."""
    if value is None:
        return "нет данных AA"
    return f"{float(value):.1f}"


def format_price(value) -> str:
    """Blended-цена $/1M: ≥$1 — 2 знака, <$1 — 3 знака, null — «нет данных AA»."""
    if value is None:
        return "нет данных AA"
    price = float(value)
    return f"${price:.2f}" if price >= 1 else f"${price:.3f}"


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
