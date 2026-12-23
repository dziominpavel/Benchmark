"""Синхронизация снапшота Arena WebDev (capability external-rating,
change arena-webdev-frontend-component).

Источник — официальный датасет Arena на Hugging Face
(`lmarena-ai/leaderboard-dataset`, подблок webdev) через datasets-server
rows API. Прямой сбор страниц arena.ai не используется (Cloudflare + ToU).

Артефакты: снапшот `data/external/arena_webdev_snapshot.json` (ключ записи —
AA slug из карты соответствий), append-only история
`arena_webdev_history.jsonl`, карта `arena_webdev_map.yaml`
(AA slug -> запись Arena). Семантика зеркалит sync_aa.py: fail-closed
ошибки не пишут снапшот и историю, исчезнувшая модель замораживается
последним значением, неизменённый sync историю не дополняет.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from external_rating import (
    ARENA_HISTORY_PATH,
    ARENA_SNAPSHOT_PATH,
    EXTERNAL_DIR,
    append_history_if_changed,
    read_snapshot,
    write_json_atomic,
)

ARENA_MAP_PATH = EXTERNAL_DIR / "arena_webdev_map.yaml"
DATASET_API = "https://datasets-server.huggingface.co/rows"
DATASET_NAME = "lmarena-ai/leaderboard-dataset"
CONFIG = "webdev"
SPLIT = "latest"
PAGE_SIZE = 100
MIN_BOARD_MODELS = 100
MASS_DISAPPEAR_FRACTION = 0.20
VOTE_DROP_FRACTION = 0.05

# Старшинство effort внутри одной записи Arena (спайк 23.12.2026):
# суффикс в скобках имени модели; даты вида "(0902)" effort не несут.
_EFFORT_ORDER = {
    "max": 6,
    "xhigh": 5,
    "high": 4,
    "thinking": 3.5,
    "reasoning": 3.5,
    "medium": 3,
    "low": 2,
    "non-thinking": 1.5,
    "instant": 1.5,
    "minimal": 1,
}

# Префиксный матчинг — только уровни шкалы AA (+minimal): arena-специфичные
# токены (thinking/reasoning/non-thinking/instant) матчим точно (см. набор выше).
_EFFORT_PREFIXES = ("xhigh", "max", "high", "medium", "low", "minimal")


class SyncArenaError(RuntimeError):
    """Фатальная ошибка синка: снапшот и история не пишутся."""


def parse_effort(model_name: str) -> str | None:
    """Канонический effort из скобочного суффикса имени; None если его нет."""
    m = re.search(r"\(([^)]*)\)\s*$", model_name or "")
    if not m:
        return None
    for token in (t.strip().lower() for t in m.group(1).split(",")):
        if token in _EFFORT_ORDER:
            return token
        for known in _EFFORT_PREFIXES:
            if token.startswith(known):
                return known
    return None


def base_name(model_name: str) -> str:
    """База имени без скобочного суффикса (для группировки по модели)."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", model_name or "").strip()


def load_map(path: Path) -> dict[str, str]:
    """Карта AA slug -> запись Arena. Формат одной строкой на запись:

        aa-slug: Базовое имя записи
        aa-slug2: Точное полное имя (Max)      # скобки = точный пин строки

    Комментарии (#) и пустые строки пропускаются; PyYAML не нужен.
    """
    entries: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        slug, sep, value = line.partition(":")
        if not sep or not slug.strip() or not value.strip():
            raise SyncArenaError(f"битая строка карты {path}: {raw!r}")
        slug = slug.strip()
        if slug in entries:
            raise SyncArenaError(f"дубль slug в карте {path}: {slug}")
        entries[slug] = value.strip()
    return entries


def fetch_board_rows(timeout: float = 30.0) -> list[dict]:
    """Все строки доски `latest` датасета постранично (без фильтра категорий)."""
    rows: list[dict] = []
    offset = 0
    while True:
        query = urllib.parse.urlencode(
            {"dataset": DATASET_NAME, "config": CONFIG, "split": SPLIT,
             "offset": offset, "length": PAGE_SIZE}
        )
        url = f"{DATASET_API}?{query}"
        last_exc: Exception | None = None
        payload = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    payload = json.loads(resp.read().decode("utf-8", "ignore"))
                break
            except Exception as exc:  # сеть/API: повтор, потом фатально
                last_exc = exc
                time.sleep(1 + attempt)
        if payload is None:
            raise SyncArenaError(f"датасет HF недоступен (offset={offset}): {last_exc}")
        batch = [r.get("row") or {} for r in payload.get("rows", [])]
        rows.extend(batch)
        total = payload.get("num_rows_total")
        offset += len(batch)
        if not batch or (isinstance(total, int) and offset >= total):
            return rows


def _effort_rank(effort: str | None) -> float:
    return _EFFORT_ORDER.get(effort or "", 0)


def _row_entry(row: dict, effort: str | None) -> dict:
    rating = float(row["rating"])
    lower = float(row.get("rating_lower") or rating)
    upper = float(row.get("rating_upper") or rating)
    return {
        "arena_model": row["model_name"],
        "effort": effort,
        "rank": row.get("rank"),
        "score": rating,
        "ci_95": round((upper - lower) / 2, 1),
        "votes": int(row.get("vote_count") or 0),
        "frozen": False,
    }


def build_snapshot(rows, prev_snapshot, arena_map: dict[str, str], fetched_at: str):
    """(снапшот, сводка, fetch-часть) из строк датасета; SyncArenaError при нарушениях."""
    overall = [r for r in rows if r.get("category") == "overall" and r.get("model_name")]
    if len(overall) < MIN_BOARD_MODELS:
        raise SyncArenaError(
            f"доска overall слишком мала: {len(overall)} < {MIN_BOARD_MODELS}"
        )
    dates = [str(r.get("leaderboard_publish_date") or "")[:10] for r in overall]
    board_date = max(dates) if dates else ""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", board_date):
        raise SyncArenaError(f"не распознанная дата доски: {board_date!r}")
    total_votes = sum(int(r.get("vote_count") or 0) for r in overall)

    prev_models: dict = {}
    if prev_snapshot:
        prev_models = prev_snapshot.get("models") or {}
        prev_date = str(prev_snapshot.get("leaderboard_date") or "")
        if prev_date and board_date < prev_date:
            raise SyncArenaError(
                f"дата доски раньше предыдущей: {board_date} < {prev_date}"
            )
        prev_votes = prev_snapshot.get("total_votes")
        if isinstance(prev_votes, int) and prev_votes > 0:
            if total_votes < prev_votes * (1 - VOTE_DROP_FRACTION):
                raise SyncArenaError(
                    f"голоса доски упали >5%: {total_votes} < {prev_votes}"
                )

    by_base: dict[str, list[dict]] = {}
    for row in overall:
        by_base.setdefault(base_name(row["model_name"]).lower(), []).append(row)

    resolved: dict[str, dict] = {}
    used_rows: set[tuple[str, int | None]] = set()
    unresolved: list[str] = []
    for slug, target in arena_map.items():
        if "(" in target:
            candidates = [r for r in overall if r["model_name"] == target]
        else:
            candidates = by_base.get(target.lower(), [])
        if not candidates:
            unresolved.append(slug)
            continue
        chosen = max(
            candidates,
            key=lambda r: (
                _effort_rank(parse_effort(str(r["model_name"]))),
                int(r.get("vote_count") or 0),
            ),
        )
        effort = parse_effort(str(chosen["model_name"]))
        entry = _row_entry(chosen, effort)
        if not (500.0 <= entry["score"] <= 3000.0) or entry["votes"] < 0:
            raise SyncArenaError(
                f"значение вне инвариантов для {slug}: score={entry['score']} votes={entry['votes']}"
            )
        identity = (str(chosen["model_name"]), chosen.get("rank"))
        if identity in used_rows:
            raise SyncArenaError(f"дубль записи Arena после резолва: {identity}")
        used_rows.add(identity)
        resolved[slug] = entry

    prev_present = set(prev_models)
    disappeared = prev_present - set(resolved)
    if prev_present and len(disappeared) / len(prev_present) > MASS_DISAPPEAR_FRACTION:
        raise SyncArenaError(
            f"массовое исчезновение с доски Arena: {len(disappeared)}/{len(prev_present)}"
        )

    models = dict(resolved)
    frozen_now: list[str] = []
    for slug in sorted(disappeared):
        carried = dict(prev_models[slug])
        carried["frozen"] = True
        carried.setdefault("last_seen_at", prev_snapshot.get("fetched_at"))
        models[slug] = carried
        frozen_now.append(slug)

    never_seen = [s for s in unresolved if s not in prev_present]
    snapshot = {
        "source": f"hf:{DATASET_NAME}:{CONFIG}/overall",
        "leaderboard_date": board_date,
        "fetched_at": fetched_at,
        "total_models": len(overall),
        "total_votes": total_votes,
        "models": models,
    }
    summary = {
        "frozen_now": frozen_now,
        "unresolved": unresolved,
        "never_seen": never_seen,
    }
    fetched_part = dict(resolved)
    return snapshot, summary, fetched_part


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота Arena WebDev с HF-датасета")
    parser.add_argument("--snapshot", type=Path, default=ARENA_SNAPSHOT_PATH)
    parser.add_argument("--history", type=Path, default=ARENA_HISTORY_PATH)
    parser.add_argument("--map", type=Path, default=ARENA_MAP_PATH)
    parser.add_argument("--skip-if-unchanged", action="store_true")
    args = parser.parse_args(argv)

    try:
        arena_map = load_map(args.map)
        if not arena_map:
            raise SyncArenaError(f"пустая карта соответствий: {args.map}")
        prev_snapshot = read_snapshot(args.snapshot)[1]
        rows = fetch_board_rows()
        fetched_at = datetime.now(timezone.utc).isoformat()
        snapshot, summary, fetched_part = build_snapshot(
            rows, prev_snapshot, arena_map, fetched_at
        )
    except (SyncArenaError, OSError, ValueError) as exc:
        print(f"arena sync остановлен: {exc}", file=sys.stderr)
        return 1

    if args.skip_if_unchanged and prev_snapshot:
        prev_fetched = {
            slug: entry
            for slug, entry in (prev_snapshot.get("models") or {}).items()
            if not (isinstance(entry, dict) and entry.get("frozen"))
        }
        if (
            prev_fetched == fetched_part
            and prev_snapshot.get("leaderboard_date") == snapshot["leaderboard_date"]
        ):
            print(f"arena: unchanged date={snapshot['leaderboard_date']} resolved={len(fetched_part)}")
            return 0

    appended = append_history_if_changed(
        fetched_part, snapshot["leaderboard_date"], fetched_at, args.history,
        version_field="leaderboard_date",
    )
    write_json_atomic(args.snapshot, snapshot, indent=2, sort_keys=True, trailing_newline=True, mkdir=True)
    print(
        f"arena: date={snapshot['leaderboard_date']} board={snapshot['total_models']} "
        f"resolved={len(fetched_part)} frozen_now={len(summary['frozen_now'])} "
        f"unresolved={len(summary['unresolved'])} history_appended={appended}"
    )
    for slug in summary["never_seen"]:
        print(f"arena warning: slug без записи на доске (карта может ждать релиза): {slug}")
    if summary["frozen_now"]:
        print(f"arena warning: заморожены исчезнувшие: {', '.join(summary['frozen_now'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
