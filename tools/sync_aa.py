"""Синхронизация снапшота Artificial Analysis (capability external-rating).

Провайдер — скрапинг публичных страниц моделей AA
(https://artificialanalysis.ai/models/<slug>): все подоценки
headline-effort присутствуют там в FAQ-списке машиночитаемым видом.

Sync также ведёт реестр моделей (`data/models.yaml`): id записи —
AA slug напрямую. Новые модели обнаруживаются по sitemap AA:
slug вне реестра запрашивается и добавляется в реестр и снапшот,
только если страница отдала полный валидный набор подоценок
закреплённой версии индекса; неполные пропускаются с предупреждением.
Имена записей обновляются со страниц AA. Записи реестра не удаляются:
ушедшая модель (HTTP 404/410) замораживается по последнему значению
(история aa_history.jsonl).

Запуск: python tools/sync_aa.py [--snapshot PATH] [--history PATH]
        [--models PATH] [--no-discover]
Невалидный ответ источника -> exit 1, существующий снапшот не трогается.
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
    EVALUATION_KEYS,
    EXPECTED_AA_INDEX_VERSION,
    HISTORY_PATH,
    SNAPSHOT_PATH,
    append_history_if_changed,
    briefcase_norm_unclipped,
    load_history_last_seen,
    load_snapshot,
    official_weights,
    record_aa_version,
    validate_evaluations,
    write_json_atomic,
)
import elo  # noqa: E402

USER_AGENT = "Benchmark-sync/1.0 (personal benchmark; contact: repository owner)"
SITEMAP_URL = "https://artificialanalysis.ai/sitemap.xml"

MODELS_HEADER = """# Реестр моделей Benchmark V2: записи ведёт tools/sync_aa.py.
# Одна запись на модель AA: id — slug страницы AA, name — имя со страницы,
# added — дата первого появления. Ручные правки допустимы; sync может
# обновить name со страницы AA и добавить новые модели.
"""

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


def _fetch_text(url: str, timeout: float) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="ignore")


def fetch_page(slug: str, timeout: float = 30.0) -> str:
    return _fetch_text(f"https://artificialanalysis.ai/models/{slug}", timeout)


def fetch_sitemap(timeout: float = 30.0) -> str:
    return _fetch_text(SITEMAP_URL, timeout)


def parse_sitemap_slugs(sitemap_text: str) -> dict[str, str | None]:
    """slug -> lastmod из sitemap AA ({} при пустом/битом входе)."""
    result: dict[str, str | None] = {}
    for block in re.findall(r"<url>(.*?)</url>", sitemap_text, re.S):
        m_loc = re.search(r"<loc>https://artificialanalysis\.ai/models/([^<]+)</loc>", block)
        if not m_loc:
            continue
        slug = m_loc.group(1).strip().strip("/")
        if "/" in slug or not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", slug):
            continue
        m_mod = re.search(r"<lastmod>([^<]+)</lastmod>", block)
        result[slug] = m_mod.group(1).strip() if m_mod else None
    return result


def strip_text(page_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", page_html)
    return re.sub(r"\s+", " ", html.unescape(text))


def parse_display_name(page_html: str, slug: str) -> str:
    """Имя модели со страницы AA: <title> вида «<Name> Models - ...»."""
    m = re.search(r"<title>([^<]+)</title>", page_html)
    if m:
        title = html.unescape(m.group(1)).strip()
        for suffix in (" Models -", " - Intelligence", " | Artificial Analysis"):
            if suffix in title:
                title = title.split(suffix)[0].strip()
        if title:
            return title
    return ""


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


def registry_entries(path: Path | None = None) -> list[dict]:
    """Записи реестра (id/name/added) из models.yaml."""
    return [
        {"id": m["id"], "name": m.get("name", ""), "added": m.get("added", "")}
        for m in elo.load_models_yaml(path)
        if m.get("id")
    ]


def _file_digest(path: Path) -> str:
    import hashlib

    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def format_registry(entries: list[dict]) -> str:
    lines = [MODELS_HEADER.rstrip(), "", "models:"]
    for e in sorted(entries, key=lambda x: x["id"]):
        lines.append(f"  - id: {e['id']}")
        if e.get("name"):
            lines.append(f"    name: {e['name']}")
        if e.get("added"):
            lines.append(f"    added: {e['added']}")
    return "\n".join(lines) + "\n"


def write_registry_if_changed(
    entries: list[dict], path: Path, expected_digest: str | None = None
) -> bool:
    """Перезаписывает models.yaml только при различиях с диском.

    Если файл менялся с начала прогона (expected_digest не совпал) —
    запись пропускается с предупреждением: правки владельца не затираются,
    реестр подхватится следующим sync.
    """
    if expected_digest is not None and _file_digest(path) != expected_digest:
        print(
            f"WARNING: {path} изменился во время sync — запись реестра пропущена",
            file=sys.stderr,
        )
        return False
    current = registry_entries(path)
    key = lambda es: sorted((e["id"], e.get("name", ""), e.get("added", "")) for e in es)
    if key(current) == key(entries):
        return False
    text = format_registry(entries)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return True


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


def _resolve_gone(gone, prev_snapshot, history_path):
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
            unresolved.append(
                f"{slug}: HTTP 404 и нет последнего значения"
            )
        else:
            frozen_entries[slug] = frozen
    return frozen_entries, unresolved


def _valid_candidate(entry: dict) -> bool:
    """Полная валидная запись для авто-добавления новой модели."""
    if entry.get("aa_index_version") != EXPECTED_AA_INDEX_VERSION:
        return False
    return not validate_evaluations(entry.get("evaluations", {}), entry.get("aa_index"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота AA")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_PATH)
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
    parser.add_argument("--models", type=Path, default=None,
                        help="путь к реестру (по умолчанию elo.MODELS_PATH)")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--no-discover", action="store_true",
                        help="не обнаруживать новые модели AA по sitemap")
    parser.add_argument("--discover-limit", type=int, default=100,
                        help="сколько кандидатов проверить за прогон (по убыванию lastmod); -1 — без ограничения")
    parser.add_argument(
        "--skip-if-unchanged",
        action="store_true",
        help="не перезаписывать снапшот, если модели и версия индекса те же",
    )
    args = parser.parse_args(argv)

    models_path = args.models or elo.MODELS_PATH
    registry_digest_at_start = _file_digest(models_path)
    reg_entries = registry_entries(models_path)
    if not reg_entries:
        print(f"ERROR: реестр моделей пуст или отсутствует: {models_path}", file=sys.stderr)
        return 1
    known_ids = {e["id"] for e in reg_entries}
    slugs = sorted(known_ids)
    today = datetime.now(timezone.utc).date().isoformat()

    try:
        prev_snapshot = load_snapshot(args.snapshot)
    except json.JSONDecodeError as exc:
        print(
            f"WARNING: прошлый снапшот повреждён ({exc}) — заморозка только из истории",
            file=sys.stderr,
        )
        prev_snapshot = None
    prev_models = (prev_snapshot or {}).get("models") or {}
    prev_fetched_at = (prev_snapshot or {}).get("fetched_at") or ""
    # Slug, попавшие в снимок раньше реестра (устаревший порядок записи):
    # догружаем как известные, чтобы реестр не отставал от снимка.
    orphan_slugs = sorted(set(prev_models) - known_ids)
    if orphan_slugs:
        for slug in orphan_slugs:
            slugs.append(slug)
        slugs.sort()
        print(f"orphan slug из снимка без реестра: {' '.join(orphan_slugs)}", file=sys.stderr)

    entries: dict[str, dict] = {}
    gone: list[str] = []
    errors: list[str] = []
    display_names: dict[str, str] = {}
    for slug in slugs:
        try:
            page_html = fetch_page(slug, args.timeout)
            entry = parse_model_page(strip_text(page_html), slug)
            entries[slug] = entry
            display_names[slug] = parse_display_name(page_html, slug)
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

    # Обнаружение новых моделей AA (best-effort: ошибки кандидатов не фатальны).
    new_reg_entries: list[dict] = []
    if not args.no_discover:
        try:
            sitemap = parse_sitemap_slugs(fetch_sitemap(args.timeout))
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: sitemap недоступен, обнаружение пропущено: {exc}", file=sys.stderr)
            sitemap = {}
        skipped: list[str] = []
        candidates = [
            slug for slug in sitemap
            if slug not in known_ids and slug not in prev_models
        ]
        candidates.sort(key=lambda s: sitemap.get(s) or "", reverse=True)
        if args.discover_limit >= 0:
            candidates = candidates[: args.discover_limit]
        for slug in candidates:
            lastmod = sitemap.get(slug)
            if prev_fetched_at and lastmod and lastmod <= prev_fetched_at[:10]:
                continue  # страница не менялась с прошлого sync — уже проверялась
            try:
                page_html = fetch_page(slug, args.timeout)
                entry = parse_model_page(strip_text(page_html), slug)
            except Exception as exc:  # noqa: BLE001 - кандидат неполон/недоступен: пропуск
                skipped.append(f"{slug}: {exc}")
                continue
            if not _valid_candidate(entry):
                skipped.append(slug)
                continue
            entries[slug] = entry
            name = parse_display_name(page_html, slug) or slug
            display_names[slug] = name
            new_reg_entries.append({"id": slug, "name": name, "added": today})
            print(f"new {slug}: добавлена в реестр и снапшот")
        if skipped:
            print(
                f"WARNING: slug без полного набора подоценок пропущены "
                f"({len(skipped)}): {' '.join(skipped)}",
                file=sys.stderr,
            )

    frozen_entries: dict[str, dict] = {}
    if gone:
        frozen_entries, unresolved = _resolve_gone(gone, prev_snapshot, args.history)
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

    # Реестр пишется раньше снимка: при сбое между записями следующий sync
    # просто перезапросит slug из реестра, а не потеряет его в снимке без записи.
    updated_entries = list(reg_entries)
    by_id = {e["id"]: e for e in updated_entries}
    for e in new_reg_entries:
        by_id[e["id"]] = e
    for slug, name in display_names.items():
        if slug in by_id:
            if name and by_id[slug].get("name") != name:
                by_id[slug] = {**by_id[slug], "name": name}
        else:
            by_id[slug] = {"id": slug, "name": name or slug, "added": today}
    updated_entries = list(by_id.values())
    if write_registry_if_changed(updated_entries, models_path, registry_digest_at_start):
        print(f"реестр обновлён: {models_path}")

    appended = append_history_if_changed(
        fetched_models, payload["aa_index_version"], fetched_at, args.history
    )
    if appended:
        print(f"история дополнена: {args.history}")
    write_snapshot_atomic(payload, args.snapshot)

    print(
        f"снапшот записан: {args.snapshot} "
        f"(моделей AA: {len(payload['models'])}, версия индекса "
        f"{payload['aa_index_version']}, fetched_at {fetched_at})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
