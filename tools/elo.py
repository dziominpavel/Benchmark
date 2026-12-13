#!/usr/bin/env python3
"""
elo.py — генератор index.json для приложения Benchmark V2.

Исторически файл был ELO-движком с реплеем журнала вердиктов;
после полной зачистки (change v2-purge-elo-infra) здесь осталась
только генерация производного индекса: реестр моделей
(`data/models.yaml`) + секция внешнего рейтинга AA
(снапшот и карта соответствий). Журнал вердиктов V1 на диске
остаётся архивом, но генератором больше не читается.

index.json (схема v3): version, updated, external_digest,
models (метаданные реестра), external (секция AA).

Использование:
    python tools/elo.py                    # пересчёт + запись index.json
    python tools/elo.py --check            # проверка актуальности (без записи)

Зависимости: только stdlib + external_rating.py.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import date
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import external_rating  # noqa: E402
from external_rating import (  # noqa: E402
    build_external_section,
    canonical_bytes,
    external_digest,
    load_snapshot,
    write_json_atomic,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
INDEX_PATH = DATA_DIR / "index.json"
MODELS_PATH = DATA_DIR / "models.yaml"

INDEX_VERSION = 3


def _atomic_write_json(path: Path, data: dict) -> None:
    # Каноническая реализация — external_rating.write_json_atomic
    # (тот же tmp+replace, indent=2, без sort_keys и trailing newline).
    write_json_atomic(path, data)


def load_models_yaml(path: Path | None = None) -> list[dict]:
    """Парсит models.yaml — возвращает список моделей
    (id, name, added)."""
    models_path = path or MODELS_PATH
    if not models_path.exists():
        return []

    text = models_path.read_text(encoding="utf-8")
    m = re.search(r"^models:[ \t]*(.*)$", text, re.MULTILINE)
    if not m:
        return []

    body = text[m.end():]
    entries = re.findall(
        r"^\s*-\s+id:\s*(.+?)(?=^\s*-\s+id:|\Z)",
        body, re.MULTILINE | re.DOTALL,
    )

    models = []
    for entry in entries:
        model = {}
        lines = entry.strip().splitlines()
        if lines:
            first = lines[0].strip()
            if ":" not in first:
                model["id"] = first
                lines = lines[1:]
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line:
                key, _, val = line.partition(":")
                key = key.strip()
                val = val.strip()
                if (val.startswith('"') and val.endswith('"')) or (
                    val.startswith("'") and val.endswith("'")
                ):
                    val = val[1:-1]
                model[key] = val
        if model.get("id"):
            models.append(model)
    return models


def generate_index() -> dict:
    """Полная генерация index.json (схема v3, без журнала и ELO)."""
    models = load_models_yaml()
    model_ids = [m["id"] for m in models]

    models_out = {}
    for m in models:
        mid = m["id"]
        models_out[mid] = {
            "name": m.get("name", ""),
            "added": m.get("added", ""),
        }

    # Снапшот читается один раз: дайджест и секция строятся из одних байтов.
    try:
        snap_bytes = external_rating.SNAPSHOT_PATH.read_bytes()
        digest = hashlib.sha256(canonical_bytes(snap_bytes)).hexdigest()
        snapshot = json.loads(snap_bytes)
    except OSError:
        digest = external_digest()
        snapshot = load_snapshot()
    return {
        "version": INDEX_VERSION,
        "updated": date.today().isoformat(),
        "external_digest": digest,
        "models": models_out,
        "external": build_external_section(model_ids, snapshot),
    }


def save_index(data: dict) -> None:
    """Записывает index.json (атомарно)."""
    _atomic_write_json(INDEX_PATH, data)


def is_index_stale(idx: dict | None = None) -> bool:
    """Проверяет, устарел ли index.json vs models.yaml и внешний контур.

    Принимает уже прочитанный объект index.json (`idx`), чтобы консоль
    не парсила файл дважды; без аргумента читает файл сам.
    """
    if idx is None:
        if not INDEX_PATH.exists():
            return True
        try:
            idx = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return True

    # Битый/пустой индекс и чужая схема — контролируемо устарел (I1/I4).
    if not isinstance(idx, dict):
        return True
    if idx.get("version") != INDEX_VERSION:
        return True
    external = idx.get("external")
    if not isinstance(external, dict):
        return True
    if external.get("personal_index_version") != external_rating.PERSONAL_INDEX_VERSION:
        return True
    if not isinstance(idx.get("models"), dict) or not isinstance(
        external.get("models"), dict
    ):
        return True

    # Внешний контур: снапшот изменился без перегенерации — устарел
    if idx.get("external_digest") != external_digest():
        return True

    models = load_models_yaml()
    indexed_models = set(idx.get("models", {}).keys())
    yaml_models = {m["id"] for m in models}
    if indexed_models != yaml_models:
        return True
    if set(external.get("models", {}).keys()) != yaml_models:
        return True

    # Метаданные моделей (name, added) тоже влияют на UI.
    for m in models:
        mid = m["id"]
        info = idx.get("models", {}).get(mid, {})
        for key in ("name", "added"):
            if info.get(key, "") != m.get(key, ""):
                return True

    return False


def run_check() -> int:
    """Проверяет актуальность index.json. Возвращает exit code."""
    if is_index_stale():
        print("  ✗ index.json устарел или отсутствует — нужен пересчёт")
        print("\nНайдено проблем: 1")
        return 1
    print("index.json актуален.")
    return 0


# ─── CLI ────────────────────────────────────────────────────────────


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(
        description="Генератор index.json: реестр моделей + внешний рейтинг AA")
    parser.add_argument("--check", action="store_true",
                        help="Проверить актуальность индекса (без записи)")
    args = parser.parse_args()

    if args.check:
        return run_check()

    data = generate_index()
    save_index(data)
    print(f"index.json обновлён: {len(data['models'])} моделей.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
