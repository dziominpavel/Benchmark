#!/usr/bin/env python3
"""
data_cache.py — memo-слой производных структур консоли.

DataKey — снимок входных данных:
  * sha256 управляющих файлов: models.yaml, lookups.yaml — файлы
    малы, хэшируются на каждый вызов;
  * sha256 снапшота AA и карты соответствий — последним элементом
    ключа (внешний контур).

cached(name, builder) возвращает значение из мемо; при смене DataKey мемо
сбрасывается целиком и builder вызывается заново. Сборка идёт под
threading.RLock (однократно даже при параллельных запросах). Значения
разделяются между вызовами: вызывающие не должны менять их структуру —
только читать. Ключ проверяется на каждом вызове, поэтому правка
управляющего файла или внешнего контура (в том числе другим процессом)
видна следующему запросу: устаревших ответов дольше одного запроса не бывает.

Зависимости: только stdlib + elo.py + lookups.py + external_rating.py.
"""

from __future__ import annotations

import threading
from pathlib import Path

import elo
import external_rating
import lookups


_LOCK = threading.RLock()
_key: tuple | None = None
_values: dict[str, object] = {}


def _file_sha256(path: Path) -> str:
    """sha256 файла; отсутствующий/недоступный файл — sha256 пустых данных."""
    return external_rating.file_sha256(path)


def control_file_paths() -> tuple[Path, ...]:
    """Пути управляющих файлов, влияющих на производные консоли."""
    return (
        elo.MODELS_PATH,
        lookups.LOOKUPS_PATH,
    )


def data_key() -> tuple:
    """Текущий ключ входных данных: контрольные файлы + внешний контур.

    Внешний дайджест — последним элементом (снапшот AA и карта
    соответствий): его смена инвалидирует memo так же, как правка
    реестра.
    """
    files_key = tuple(_file_sha256(p) for p in control_file_paths())
    return files_key + (external_rating.external_digest(),)


def cached(name: str, builder):
    """Возвращает значение мемо по имени; перестраивает при смене ключа."""
    global _key
    key = data_key()
    with _LOCK:
        if key != _key:
            _values.clear()
            _key = key
        if name not in _values:
            _values[name] = builder()
        return _values[name]


def clear() -> None:
    """Сбрасывает мемо целиком (тесты, ручная инвалидация)."""
    global _key
    with _LOCK:
        _values.clear()
        _key = None


def peek_key() -> tuple | None:
    """Текущий запомненный ключ (диагностика/тесты)."""
    with _LOCK:
        return _key
