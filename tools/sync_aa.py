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


EFFORT_RANK = {"low": 1, "medium": 2, "high": 3, "xhigh": 4, "max": 5}

EFFORT_MARKER_RE = re.compile(
    r"has evaluated .{0,120}?\((Max|Xhigh|High|Medium|Low)(?:,|\))"
    r"|Default effort (Max|Xhigh|High|Medium|Low)\b"
)

def _check_segment(segment: str, slug: str) -> None:
    """Неоднозначность внутри выбранного effort-сегмента: одна счётная
    метрика с двумя разными значениями в одном блоке — сигнал смены
    формата страницы. (AA легитимно приводит старые и новые версии
    бенчмарков рядом — паттерны закрепляют нужную версию.)"""
    for key in EVALUATION_KEYS:
        values = set(re.findall(PATTERNS[key], segment))
        if len(values) > 1:
            raise ValueError(
                f"{slug}: неоднозначная подоценка {key} в блоке effort "
                f"(значения {sorted(values)})"
            )


def _pick_aa_version(text: str) -> str | None:
    """Версия Intelligence Index в тексте: закреплённая — приоритетно
    (страницы AA упоминают исторические версии рядом), иначе первая."""
    versions = re.findall(r"Intelligence Index v(\d+(?:\.\d+)*)", text)
    if not versions:
        return None
    if EXPECTED_AA_INDEX_VERSION in versions:
        return EXPECTED_AA_INDEX_VERSION
    return versions[0]


def _parse_segment(segment: str, effort: str) -> tuple[dict, list[str]]:
    """(частичная запись, список отсутствующих ключей) одного сегмента."""
    evaluations, missing = {}, []
    for key in EVALUATION_KEYS:
        m = re.search(PATTERNS[key], segment)
        if not m:
            missing.append(key)
        else:
            evaluations[key] = float(m.group(1))
    # Только effort-метка внутри сегмента: generic «scores … Index»
    # в огромных сегментах ловит чужие значения (Low-эффорт той же
    # модели, новости других моделей) — глобальный fallback ниже.
    aa_index = None
    m = re.search(rf"scores (\d+) \({effort}\)", segment, re.IGNORECASE)
    if m:
        aa_index = int(m.group(1))
    return {
        "effort_used": effort,
        "aa_index": aa_index,
        "aa_index_version": _pick_aa_version(segment),
        "evaluations": evaluations,
    }, missing


def parse_model_page(text: str, slug: str) -> dict:
    """Снапшот-запись одной модели из очищенного текста страницы.

    Effort-осведомлённо: индекс и все подоценки берутся из одного
    сегмента старшего доступного effort; неполный старший сегмент —
    ошибка, значения разных effort не смешиваются (D1 ревью).
    Поднимает ValueError с именем slug и поля при любой отсутствующей
    или неоднозначной величине — вызывающий трактует как невалидный ответ.
    """
    markers = [
        (m.start(), (m.group(1) or m.group(2)).lower())
        for m in EFFORT_MARKER_RE.finditer(text)
    ]
    if not markers:
        return _parse_headline(text, slug)

    bounds = [pos for pos, _ in markers] + [len(text)]
    segments = [
        (effort, text[bounds[i]:bounds[i + 1]])
        for i, (_, effort) in enumerate(markers)
    ]
    top_rank = max(EFFORT_RANK[e] for e, _ in segments)
    top = [(e, s) for e, s in segments if EFFORT_RANK[e] == top_rank]

    # Кандидат — сегмент старшего effort с полным набором метрик;
    # выбирается кратчайший (FAQ-блок, а не хвост страницы с таблицами
    # и новостями). Индекс резолвится после выбора сегмента.
    best: dict | None = None
    best_segment = ""
    for effort, segment in top:
        parsed, missing = _parse_segment(segment, effort)
        if not missing and (
            best is None or len(segment) < len(best_segment)
        ):
            best, best_segment = parsed, segment
    if best is None:
        effort_name = top[0][0]
        _, missing = _parse_segment(top[0][1], effort_name)
        raise ValueError(
            f"{slug}: неполный вектор старшего effort {effort_name}: "
            f"отсутствуют {missing}"
        )

    entry = best
    _check_segment(best_segment, slug)
    if entry["aa_index"] is None:
        # Индекс иногда напечатан до блока effort («scores 65 (max)»);
        # метка effort делает этот поиск однозначным. Generic-fallback
        # (первое «scores … Index» страницы) — legacy-семантика страниц
        # без effort-индекса (напр. Kimi K3): сегментные generic-совпадения
        # из хвостов страниц не используем.
        effort_name = entry["effort_used"]
        m = re.search(rf"scores (\d+) \({effort_name}\)", text, re.IGNORECASE)
        if not m:
            m = re.search(
                r"scores (\d+) on the Artificial Analysis Intelligence Index", text
            )
        if not m:
            raise ValueError(f"{slug}: не найден официальный индекс AA")
        entry["aa_index"] = int(m.group(1))
    if entry["aa_index_version"] is None:
        version = _pick_aa_version(text)
        if version is None:
            raise ValueError(f"{slug}: не найдена версия Intelligence Index")
        entry["aa_index_version"] = version
    return entry


def _parse_headline(text: str, slug: str) -> dict:
    """Legacy-путь страницы без объявлений effort (один блок)."""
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
) -> str:
    """Перезаписывает models.yaml только при различиях с диском.

    Возвращает "written" / "unchanged" / "conflict". Конфликт (файл
    менялся с начала прогона) — отдельный исход: вызывающий обязан
    отменить публикацию до записи снимка, чтобы правки владельца
    не затирались, а рассинхрон реестра/снимка не накапливался (D4).
    """
    if expected_digest is not None and _file_digest(path) != expected_digest:
        print(
            f"ERROR: {path} изменился во время sync — публикация отменена до записи снимка",
            file=sys.stderr,
        )
        return "conflict"
    current = registry_entries(path)
    key = lambda es: sorted((e["id"], e.get("name", ""), e.get("added", "")) for e in es)
    if key(current) == key(entries):
        return "unchanged"
    text = format_registry(entries)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return "written"


def write_snapshot_atomic(payload: dict, path: Path = SNAPSHOT_PATH) -> None:
    write_json_atomic(
        path, payload, sort_keys=True, trailing_newline=True, mkdir=True
    )


def _frozen_candidate_valid(fields: dict) -> bool:
    """Замороженная запись пригодна только валидная (D6 ревью):
    типы/диапазоны подоценок и целочисленный индекс."""
    if not isinstance(fields.get("aa_index"), int):
        return False
    return not validate_evaluations(fields.get("evaluations") or {}, fields["aa_index"])


def _frozen_entry(slug: str, prev_snapshot: dict | None, history_last_seen: dict) -> dict | None:
    """Замороженная запись ушедшей модели из прошлого снимка или истории.

    Сохраняет исходные last_seen_at/версию, если запись уже была
    заморожена; невалидная запись снимка не блокирует валидную историю;
    None — валидного последнего значения нет нигде.
    """
    prev_models = (prev_snapshot or {}).get("models") or {}
    candidates = []
    if slug in prev_models:
        entry = prev_models[slug]
        candidates.append((
            {
                "effort_used": entry.get("effort_used"),
                "aa_index": entry.get("aa_index"),
                "evaluations": entry.get("evaluations", {}),
            },
            entry.get("last_seen_at") or (prev_snapshot or {}).get("fetched_at"),
            record_aa_version(entry, (prev_snapshot or {}).get("aa_index_version")),
        ))
    if slug in history_last_seen:
        seen = history_last_seen[slug]
        candidates.append((
            {
                "effort_used": seen.get("effort_used"),
                "aa_index": seen.get("aa_index"),
                "evaluations": seen.get("evaluations", {}),
            },
            seen.get("last_seen_at"),
            seen.get("aa_index_version"),
        ))
    for fields, last_seen_at, version in candidates:
        if _frozen_candidate_valid(fields):
            return {
                **fields,
                "frozen": True,
                "last_seen_at": last_seen_at,
                "aa_index_version": version,
            }
    return None


def _resolve_gone(gone, prev_snapshot, history_path):
    """(замороженные записи, неразрешённые slug) для slug с HTTP 404/410.

    История читается только ради slug, у которых нет валидной записи
    в прошлом снимке (`only=`).
    """
    prev_models = (prev_snapshot or {}).get("models") or {}
    def _prev_valid(slug: str) -> bool:
        entry = prev_models.get(slug)
        if entry is None:
            return False
        return _frozen_candidate_valid({
            "aa_index": entry.get("aa_index"),
            "evaluations": entry.get("evaluations", {}),
        })
    needed = {slug for slug in gone if not _prev_valid(slug)}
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


def _fetch_page_resilient(slug: str, timeout: float, stats: dict) -> str:
    """Страница известной модели с повторами временных ошибок (D9).

    404/410 пробрасываются сразу (семантика «ушла»); 429/5xx и сетевые
    ошибки — до 2 повторов с паузой 2/4 с (Retry-After — до 30 с).
    """
    import time

    delay = 2.0
    for attempt in range(3):
        stats["requests"] += 1
        try:
            return fetch_page(slug, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410) or attempt == 2 or not (
                exc.code == 429 or exc.code >= 500
            ):
                raise
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            wait = delay
            if retry_after:
                try:
                    wait = min(float(retry_after), 30.0)
                except ValueError:
                    pass
            stats["retries"] += 1
            time.sleep(wait)
            delay *= 2
        except (urllib.error.URLError, TimeoutError, OSError):
            if attempt == 2:
                raise
            stats["retries"] += 1
            time.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


def _load_candidates(path: Path) -> dict:
    """Состояние кандидатов discovery: {slug: {lastmod, verdict, checked_at}}."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        print(f"WARNING: {path} не объект — состояние кандидатов сброшено", file=sys.stderr)
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def _candidate_verdict(exc: Exception) -> str:
    """Сетевая ошибка кандидата — 'error' (повтор в следующий запуск),
    всё остальное (парсинг/неполнота) — 'incomplete'."""
    if isinstance(exc, urllib.error.HTTPError):
        return "error" if exc.code == 429 or exc.code >= 500 else "incomplete"
    if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError)):
        return "error"
    return "incomplete"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота AA")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_PATH)
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
    parser.add_argument(
        "--candidates", type=Path,
        default=SNAPSHOT_PATH.parent / "aa_candidates.json",
        help="файл состояния кандидатов discovery",
    )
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
    stats = {"requests": 0, "retries": 0}
    for slug in slugs:
        try:
            page_html = _fetch_page_resilient(slug, args.timeout, stats)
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
    # Состояние кандидатов хранится в aa_candidates.json: кап применяется
    # после отбора требующих проверки (новые / lastmod изменился / error),
    # поэтому 101-й кандидат не теряет очередь (D3).
    new_reg_entries: list[dict] = []
    candidates_state = _load_candidates(args.candidates)
    candidates_before = dict(candidates_state)
    candidates_checked = 0
    candidates_waiting = 0
    if not args.no_discover:
        try:
            sitemap = parse_sitemap_slugs(fetch_sitemap(args.timeout))
            stats["requests"] += 1
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: sitemap недоступен, обнаружение пропущено: {exc}", file=sys.stderr)
            sitemap = {}
        if not sitemap:
            print("WARNING: sitemap пуст — обнаружение пропущено", file=sys.stderr)
        else:
            candidates_state = {
                slug: rec for slug, rec in candidates_state.items() if slug in sitemap
            }
        def _needs_check(slug: str) -> bool:
            rec = candidates_state.get(slug)
            if rec is None:
                return True
            if rec.get("lastmod") != sitemap.get(slug):
                return True
            return rec.get("verdict") == "error"

        queued = sorted(
            (slug for slug in sitemap
             if slug not in known_ids and slug not in prev_models and _needs_check(slug)),
            key=lambda s: sitemap.get(s) or "",
            reverse=True,
        )
        if args.discover_limit >= 0:
            candidates_waiting = max(0, len(queued) - args.discover_limit)
            queued = queued[: args.discover_limit]
        skipped: list[str] = []
        for slug in queued:
            candidates_checked += 1
            lastmod = sitemap.get(slug)
            try:
                stats["requests"] += 1
                page_html = fetch_page(slug, args.timeout)
                entry = parse_model_page(strip_text(page_html), slug)
            except Exception as exc:  # noqa: BLE001 - кандидат неполон/недоступен: пропуск
                candidates_state[slug] = {
                    "lastmod": lastmod,
                    "verdict": _candidate_verdict(exc),
                    "checked_at": today,
                }
                skipped.append(f"{slug}: {exc}")
                continue
            if not _valid_candidate(entry):
                candidates_state[slug] = {
                    "lastmod": lastmod,
                    "verdict": "incomplete",
                    "checked_at": today,
                }
                skipped.append(slug)
                continue
            candidates_state.pop(slug, None)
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

    # Целевой реестр считается независимо от снимка (D2): rename-only
    # изменение применяется, даже если оценки не изменились.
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
    _key = lambda es: sorted(  # noqa: E731
        (e["id"], e.get("name", ""), e.get("added", "")) for e in es
    )
    registry_changed = _key(updated_entries) != _key(reg_entries)
    candidates_changed = candidates_state != candidates_before
    snapshot_unchanged = (
        prev_snapshot is not None
        and prev_snapshot.get("models") == payload["models"]
        and prev_snapshot.get("aa_index_version") == payload["aa_index_version"]
    )

    # Порядок публикаций: реестр → состояние кандидатов → снимок → история.
    # Crash между снимком и историей чинится следующим запуском
    # (append_history_if_changed сравнит модели), а реестр раньше снимка
    # не теряет slug (orphan-adoption). Конфликт реестра отменяет всё (D4).
    reg_status = write_registry_if_changed(
        updated_entries, models_path, registry_digest_at_start
    )
    if reg_status == "conflict":
        return 1
    if reg_status == "written":
        print(f"реестр обновлён: {models_path}")
    if candidates_changed:
        write_json_atomic(args.candidates, candidates_state, sort_keys=True)
        print(f"состояние кандидатов обновлено: {args.candidates}")

    stats_line = (
        f"запросов: {stats['requests']} (повторов: {stats['retries']}), "
        f"кандидатов проверено: {candidates_checked}, ожидают: {candidates_waiting}"
    )
    if args.skip_if_unchanged and snapshot_unchanged:
        if registry_changed or candidates_changed:
            print(f"без изменений оценок: снимок не перезаписан ({stats_line})")
        else:
            print(f"без изменений: снимок не перезаписан ({stats_line})")
        return 0

    write_snapshot_atomic(payload, args.snapshot)
    appended = append_history_if_changed(
        fetched_models, payload["aa_index_version"], fetched_at, args.history
    )
    if appended:
        print(f"история дополнена: {args.history}")

    print(
        f"снапшот записан: {args.snapshot} "
        f"(моделей AA: {len(payload['models'])}, версия индекса "
        f"{payload['aa_index_version']}, fetched_at {fetched_at}; {stats_line})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
