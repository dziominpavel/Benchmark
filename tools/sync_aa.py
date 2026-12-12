"""Синхронизация снапшота Artificial Analysis (capability external-rating).

Провайдер фазы 1 — скрапинг публичных страниц моделей AA
(https://artificialanalysis.ai/models/<slug>): все подоценки
headline-effort присутствуют там в FAQ-списке машиночитаемым видом.
API-адаптер добавляется позже без изменения формата снапшота.

Запуск: python tools/sync_aa.py [--map PATH] [--snapshot PATH]
Невалидный ответ источника -> exit 1, существующий снапшот не трогается.
Исключение: HTTP 404/410 страницы модели — модель ушла из AA и
замораживается по последнему значению (история aa_history.jsonl),
остальные модели синхронизируются.
Секреты в снапшот не пишутся (ключ API провайдеру не нужен).
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from external_rating import (  # noqa: E402
    AA_MAP_PATH,
    EVALUATION_KEYS,
    EXPECTED_AA_INDEX_VERSION,
    HISTORY_PATH,
    SNAPSHOT_PATH,
    append_history_if_changed,
    briefcase_norm_unclipped,
    load_aa_map,
    load_history_last_seen,
    load_snapshot,
    official_weights,
    record_aa_version,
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
    if versions != {EXPECTED_AA_INDEX_VERSION}:
        problems.append(
            f"версия индекса AA: ожидалась {EXPECTED_AA_INDEX_VERSION}, "
            f"получено {sorted(map(str, versions))} — остановитесь и "
            f"обновите EXPECTED_AA_INDEX_VERSION и карту официальных весов "
            f"после ревью изменений AA"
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


def _frozen_entry(slug: str, prev_snapshot: dict | None, history_last_seen: dict) -> dict | None:
    """Замороженная запись ушедшей модели из прошлого снимка или истории.

    Сохраняет исходные last_seen_at/версию, если запись уже была
    заморожена; None — модель никогда не попадала в снимок/историю.
    """
    prev_models = (prev_snapshot or {}).get("models") or {}
    if slug in prev_models:
        entry = prev_models[slug]
        fields = {
            "effort_used": entry.get("effort_used"),
            "aa_index": entry.get("aa_index"),
            "evaluations": entry.get("evaluations", {}),
        }
        last_seen_at = entry.get("last_seen_at") or (prev_snapshot or {}).get("fetched_at")
        version = record_aa_version(entry, (prev_snapshot or {}).get("aa_index_version"))
    elif slug in history_last_seen:
        seen = history_last_seen[slug]
        fields = {
            "effort_used": seen.get("effort_used"),
            "aa_index": seen.get("aa_index"),
            "evaluations": seen.get("evaluations", {}),
        }
        last_seen_at = seen.get("last_seen_at")
        version = seen.get("aa_index_version")
    else:
        return None
    return {
        **fields,
        "frozen": True,
        "last_seen_at": last_seen_at,
        "aa_index_version": version,
    }


def _resolve_gone(gone, prev_snapshot, history_path, aa_map):
    """(замороженные записи, неразрешённые slug) для slug с HTTP 404/410.

    История читается только ради slug, отсутствующих в прошлом снимке,
    и только по ним (`only=`).
    """
    prev_models = (prev_snapshot or {}).get("models") or {}
    needed = {slug for slug in gone if slug not in prev_models}
    history_last_seen = (
        load_history_last_seen(history_path, only=needed) if needed else {}
    )
    frozen_entries: dict[str, dict] = {}
    unresolved: list[str] = []
    for slug in gone:
        frozen = _frozen_entry(slug, prev_snapshot, history_last_seen)
        if frozen is None:
            ids = [mid for mid, m in aa_map.items() if m.get("aa_slug") == slug]
            unresolved.append(
                f"{slug}: HTTP 404 и нет последнего значения "
                f"(записи реестра: {' '.join(ids) or '—'})"
            )
        else:
            frozen_entries[slug] = frozen
    return frozen_entries, unresolved


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота AA")
    parser.add_argument("--map", type=Path, default=AA_MAP_PATH)
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_PATH)
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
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
    try:
        prev_snapshot = load_snapshot(args.snapshot)
    except json.JSONDecodeError as exc:
        print(
            f"WARNING: прошлый снапшот повреждён ({exc}) — заморозка только из истории",
            file=sys.stderr,
        )
        prev_snapshot = None

    entries: dict[str, dict] = {}
    gone: list[str] = []
    errors: list[str] = []
    for slug in slugs:
        try:
            entry = parse_model_page(strip_text(fetch_page(slug, args.timeout)), slug)
            entries[slug] = entry
            print(f"ok {slug}: aa={entry['aa_index']} effort={entry['effort_used']}")
            if official_weights(entry.get("aa_index_version")) is not None:
                raw_norm = briefcase_norm_unclipped(
                    entry["aa_index"], entry["evaluations"], entry["aa_index_version"]
                )
                if not 0 <= raw_norm <= 100:
                    print(
                        f"WARNING {slug}: briefcase_norm {raw_norm:.1f} вне 0..100 (клемп)",
                        file=sys.stderr,
                    )
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                gone.append(slug)
                print(f"gone {slug}: HTTP {exc.code} — кандидат на заморозку", file=sys.stderr)
            else:
                errors.append(f"{slug}: {exc}")
                print(f"ERROR {slug}: {exc}", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001 - любая сетевая/парс-ошибка = невалиден источник
            errors.append(f"{slug}: {exc}")
            print(f"ERROR {slug}: {exc}", file=sys.stderr)
    if errors:
        print(
            f"ERROR: снапшот не записан, ошибок: {len(errors)} (существующий файл не тронут)",
            file=sys.stderr,
        )
        return 1
    if not entries:
        print(
            "ERROR: снапшот не записан, ни одна модель не получена с источника "
            f"(ушедших: {len(gone)})",
            file=sys.stderr,
        )
        return 1

    frozen_entries: dict[str, dict] = {}
    if gone:
        frozen_entries, unresolved = _resolve_gone(gone, prev_snapshot, args.history, aa_map)
        if unresolved:
            for problem in unresolved:
                print(f"ERROR {problem}", file=sys.stderr)
            print(
                "ERROR: снапшот не записан, есть slug без последнего значения "
                "(существующий файл не тронут)",
                file=sys.stderr,
            )
            return 1

    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        payload = build_snapshot(entries, fetched_at)
    except ValueError as exc:
        print(f"ERROR: невалидный снапшот:\n{exc}", file=sys.stderr)
        return 1
    fetched_models = {
        slug: payload["models"][slug] for slug in entries
    }
    payload["models"].update(frozen_entries)

    if args.skip_if_unchanged:
        if prev_snapshot is not None and (
            prev_snapshot.get("models") == payload["models"]
            and prev_snapshot.get("aa_index_version") == payload["aa_index_version"]
        ):
            print("без изменений: снапшот не перезаписан")
            return 0

    appended = append_history_if_changed(
        fetched_models, payload["aa_index_version"], fetched_at, args.history
    )
    if appended:
        print(f"история дополнена: {args.history}")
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
