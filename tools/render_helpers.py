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


def get_model_detail(index_data: dict, model_id: str,
                     registry: dict | None = None) -> dict | None:
    """Агрегирует данные страницы модели из кэша index.json.

    `registry` — сырые записи models.yaml ({id: запись}): из них берутся
    поля метаданных (версия, релиз, заметки), которых нет в index.
    Возвращает None для неизвестного id. Иначе словарь:
      id, name, developer, provider, harness, status,
      meta (непустые поля реестра: [{label, value}] — разработчик,
      провайдер, харнесс, версия, релиз, добавлена, статус, заметки).
    """
    models = index_data.get("models", {})
    info = models.get(model_id)
    if info is None:
        return None

    # Метаданные реестра: только непустые поля, в порядке показа. Сырые
    # записи models.yaml содержат version/released/notes, которых нет в index.
    registry_entry = (registry or {}).get(model_id) or info
    status_labels = {"active": "активна", "archived": "неактивна"}
    meta: list[dict] = []
    for label, key in (("Разработчик", "developer"), ("Провайдер", "provider"),
                       ("Харнесс", "harness"), ("Версия", "version"),
                       ("Релиз", "released"), ("Добавлена", "added")):
        value = str(registry_entry.get(key) or "").strip()
        if value:
            meta.append({"label": label, "value": value})
    status = str(registry_entry.get("status") or "").strip()
    if status:
        meta.append({"label": "Статус", "value": status_labels.get(status, status)})
    notes = str(registry_entry.get("notes") or "").strip()
    if notes:
        meta.append({"label": "Заметки", "value": notes})

    return {
        "id": model_id,
        "name": info.get("name", model_id),
        "developer": info.get("developer", ""),
        "provider": info.get("provider", ""),
        "harness": info.get("harness", ""),
        "status": info.get("status", "active"),
        "meta": meta,
    }

