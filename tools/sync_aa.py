"""Синхронизация снапшота Artificial Analysis (capability external-rating).

Провайдер фазы 1 — скрапинг публичных страниц моделей AA
(https://artificialanalysis.ai/models/<slug>): все подоценки
headline-effort присутствуют там в FAQ-списке машиночитаемым видом.
API-адаптер добавляется позже без изменения формата снапшота.

Запуск: python tools/sync_aa.py [--map PATH] [--snapshot PATH]
Невалидный ответ источника -> exit 1, существующий снапшот не трогается.
Секреты в снапшот не пишутся (ключ API провайдеру не нужен).
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from external_rating import (  # noqa: E402
    AA_MAP_PATH,
    EVALUATION_KEYS,
    SNAPSHOT_PATH,
    load_aa_map,
    validate_evaluations,
    write_json_atomic,
)
from elo import load_models_yaml  # noqa: E402

USER_AGENT = "Benchmark-sync/1.0 (personal benchmark; contact: repository owner)"

PATTERNS = {
    "aa_briefcase": r"AA-Briefcase v1\.1 \((\d+)\)",
    "automation_bench": r"AutomationBench-AA \(([\d.]+)%(?:,[^)]*)?\)",
    "gdp_pdf": r"GDP\.pdf \(([\d.]+)%(?:,[^)]*)?\)",
    "frontier_code": r"FrontierCode-AA 2\.0 \(([\d.]+)%(?:,[^)]*)?\)",
    "terminal_bench": r"Terminal-Bench 4\.1 \(([\d.]+)%(?:,[^)]*)?\)",
    "terminal_bench_science": r"Terminal-Bench-Science 0\.1 \(([\d.]+)%(?:,[^)]*)?\)",
    "critpt_hard": r"CritPt v2 \(Hard Subset\) \(([\d.]+)%(?:,[^)]*)?\)",
    "omniscience_accuracy": r"AA-Omniscience v1\.1 Accuracy \(([\d.]+)%(?:,[^)]*)?\)",
    "omniscience_non_hallucination": (
        r"AA-Omniscience v1\.1 Non-Hallucination Rate \(([\d.]+)%(?:,[^)]*)?\)"
    ),
    "hle_diamond": r"HLE-Diamond \(([\d.]+)%(?:,[^)]*)?\)",
}

assert set(PATTERNS) == set(EVALUATION_KEYS), (
    "PATTERNS sync_aa рассинхронизированы с EVALUATION_KEYS external_rating"
)


def fetch_page(slug: str, timeout: float = 30.0) -> str:
    url = f"https://artificialanalysis.ai/models/{slug}"
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def strip_text(page_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", page_html)
    return re.sub(r"\s+", " ", html.unescape(text))


def parse_model_page(text: str, slug: str) -> dict:
    """Снапшот-запись одной модели из очищенного текста страницы.

    Поднимает ValueError с именем slug и поля при любой отсутствующей
    величине — вызывающий код трактует это как невалидный ответ.
    """
    evaluations = {}
    for key in EVALUATION_KEYS:
        pattern = PATTERNS[key]
        m = re.search(pattern, text)
        if not m:
            raise ValueError(f"{slug}: не найдена подоценка {key}")
        evaluations[key] = float(m.group(1))

    m = re.search(
        r"has evaluated .{0,120}?\((Max|Xhigh|High|Medium|Low)(?:,|\))", text
    )
    if not m:
        # Одноконфигурационные страницы AA effort в FAQ не называют;
        # он указан в таблице модели («Default effort max»).
        m = re.search(r"Default effort (Max|Xhigh|High|Medium|Low)\b", text)
    effort_used = m.group(1).lower() if m else "headline"

    aa_index = None
    if effort_used != "headline":
        m = re.search(rf"scores (\d+) \({effort_used}\)", text, re.IGNORECASE)
        if m:
            aa_index = int(m.group(1))
    if aa_index is None:
        m = re.search(
            r"scores (\d+) on the Artificial Analysis Intelligence Index", text
        )
        if m:
            aa_index = int(m.group(1))
    if aa_index is None:
        raise ValueError(f"{slug}: не найден официальный индекс AA")

    m = re.search(r"Intelligence Index v(\d+(?:\.\d+)*)", text)
    if not m:
        raise ValueError(f"{slug}: не найдена версия Intelligence Index")
    aa_index_version = m.group(1)

    return {
        "effort_used": effort_used,
        "aa_index": aa_index,
        "aa_index_version": aa_index_version,
        "evaluations": evaluations,
    }


def build_snapshot(entries: dict, fetched_at: str) -> dict:
    """Валидирует записи и собирает payload снапшота.

    Поднимает ValueError со списком всех проблем; несохранённый вызов
    не должен записывать файл (отвечает main).
    """
    problems: list[str] = []
    versions = set()
    for slug, entry in entries.items():
        versions.add(entry.get("aa_index_version"))
        for problem in validate_evaluations(
            entry.get("evaluations", {}), entry.get("aa_index")
        ):
            problems.append(f"{slug}: {problem}")
    if len(versions) != 1 or None in versions:
        problems.append(
            f"смешанные версии индекса AA в одном снимке: {sorted(map(str, versions))}"
        )
    if problems:
        raise ValueError("\n".join(problems))
    models = {
        slug: {
            "effort_used": entry["effort_used"],
            "aa_index": entry["aa_index"],
            "evaluations": entry["evaluations"],
        }
        for slug, entry in entries.items()
    }
    return {
        "fetched_at": fetched_at,
        "aa_index_version": next(iter(versions)),
        "source": {
            "provider": "web_scrape",
            "tier": "public_pages",
            "url_template": "https://artificialanalysis.ai/models/{slug}",
        },
        "models": models,
    }


def registry_ids() -> list[str]:
    return [m["id"] for m in load_models_yaml() if m.get("id")]


def write_snapshot_atomic(payload: dict, path: Path = SNAPSHOT_PATH) -> None:
    write_json_atomic(
        path, payload, sort_keys=True, trailing_newline=True, mkdir=True
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота AA")
    parser.add_argument("--map", type=Path, default=AA_MAP_PATH)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_PATH)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--skip-if-unchanged",
        action="store_true",
        help="не перезаписывать снапшот, если модели и версия индекса те же",
    )
    args = parser.parse_args(argv)

    aa_map = load_aa_map(args.map)
    if not aa_map:
        print(f"ERROR: карта соответствий пуста или отсутствует: {args.map}", file=sys.stderr)
        return 1
    slugs = sorted({m["aa_slug"] for m in aa_map.values()})

    entries: dict[str, dict] = {}
    errors: list[str] = []
    for slug in slugs:
        try:
            entry = parse_model_page(strip_text(fetch_page(slug, args.timeout)), slug)
            entries[slug] = entry
            print(f"ok {slug}: aa={entry['aa_index']} effort={entry['effort_used']}")
        except Exception as exc:  # noqa: BLE001 - любая сетевая/парс-ошибка = невалиден источник
            errors.append(f"{slug}: {exc}")
            print(f"ERROR {slug}: {exc}", file=sys.stderr)
    if errors:
        print(
            f"ERROR: снапшот не записан, ошибок: {len(errors)} (существующий файл не тронут)",
            file=sys.stderr,
        )
        return 1

    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        payload = build_snapshot(entries, fetched_at)
    except ValueError as exc:
        print(f"ERROR: невалидный снапшот:\n{exc}", file=sys.stderr)
        return 1

    if args.skip_if_unchanged:
        try:
            old = json.loads(args.snapshot.read_text(encoding="utf-8"))
        except OSError:
            old = None
        if old is not None and (
            old.get("models") == payload["models"]
            and old.get("aa_index_version") == payload["aa_index_version"]
        ):
            print("без изменений: снапшот не перезаписан")
            return 0

    write_snapshot_atomic(payload, args.snapshot)
    unmapped = [mid for mid in registry_ids() if mid not in aa_map]
    print(
        f"снапшот записан: {args.snapshot} "
        f"(моделей AA: {len(payload['models'])}, версия индекса "
        f"{payload['aa_index_version']}, fetched_at {fetched_at})"
    )
    print(
        f"без соответствия AA (Personal = null): {len(unmapped)} "
        f"— {' '.join(unmapped)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
