"""Синхронизация снапшота Artificial Analysis (capability external-rating).

Провайдер — скрапинг публичных страниц моделей AA
(https://artificialanalysis.ai/models/<slug>): все подоценки
headline-effort присутствуют там в FAQ-списке машиночитаемым видом.

Sync также ведёт реестр моделей (`data/models.yaml`): id записи —
AA slug напрямую. Новые модели обнаруживаются по sitemap AA:
невиданные slug'и и должные кандидаты делят суммарный лимит
DISCOVERY_PER_RUN проверок за запуск; интервалы перепроверки
неполных кандидатов растут по счётчику неудач (7/30/90 дней),
устаревших по версии — 30/90 дней, сетевые ошибки повторяются
следующим запуском; slug из списка исключённых (`aa_ignored.json`)
и служебные страницы не проверяются никогда. В реестр и снапшот
модель добавляется, только если страница отдала полный валидный
набор подоценок закреплённой версии индекса.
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
import gzip
import hashlib
import html
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from external_rating import (  # noqa: E402
    BASKETS,
    EVALUATION_KEYS,
    EXPECTED_AA_INDEX_VERSION,
    HISTORY_PATH,
    PRICE_BLEND_VERSION,
    PROGRESS_INDEX_VERSION,
    SNAPSHOT_PATH,
    _blended_from_normalized,
    _number_or_none,
    aa_version_is_current,
    append_history_if_changed,
    briefcase_norm_unclipped,
    file_sha256,
    is_patch_variant_of,
    load_history_last_seen,
    load_snapshot,
    normalized_pricing,
    official_weights,
    personal_and_categories,
    progress_fields,
    record_aa_version,
    validate_evaluations,
    write_json_atomic,
)
import elo  # noqa: E402

USER_AGENT = "Benchmark-sync/1.0 (personal benchmark; contact: repository owner)"
AA_BASE_URL = "https://artificialanalysis.ai"
SITEMAP_URL = f"{AA_BASE_URL}/sitemap.xml"
# Служебные верхнеуровневые страницы в sitemap — не модели (task 1.5).
NON_MODEL_SLUGS = frozenset(
    {"caching", "comparisons", "multilingual", "open-source", "recommend", "releases"}
)

# Лимит discovery за запуск: невиданные slug и должные кандидаты делят
# суммарно не более DISCOVERY_PER_RUN проверок; сроки перепроверки — по
# вердикту и счётчику неудач (см. _candidate_due). У модельных страниц
# AA в sitemap нет lastmod, поэтому отбор идёт только по датам.
DISCOVERY_PER_RUN = 50

# Вердикты проверки кандидата discovery (персистентный контракт
# aa_candidates.json — значения не переименовывать).
VERDICT_INCOMPLETE = "incomplete"
VERDICT_DEPRECATED = "deprecated"
VERDICT_ERROR = "error"
CANDIDATE_VERDICTS = (VERDICT_INCOMPLETE, VERDICT_DEPRECATED, VERDICT_ERROR)
# Интервалы перепроверки по attempts: incomplete — 7/30/90 дней,
# deprecated — 30/90 дней (последнее значение — потолок).
_RECHECK_INTERVALS = {
    VERDICT_INCOMPLETE: (7, 30, 90),
    VERDICT_DEPRECATED: (30, 90),
}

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

# Паттерны по корзинам версий AA: каждая принятая корзина обязана иметь
# свой набор паттернов ровно по ключам корзины (реестр external_rating).
PATTERNS_BY_VERSION = {EXPECTED_AA_INDEX_VERSION: PATTERNS}

# Паттерны корзины 5.1: те же якоря, что у 5.0.2, кроме GDP.pdf (v1.1 в имени),
# AutomationBench-AA (v1.5 в имени) и FrontierPhysics вместо CritPt v2.
# 2026-12-20 живые страницы начали отдавать AutomationBench-AA v1.5 (...):
# без якоря версии падал разбор всех моделей.
PATTERNS_V5_1 = {
    key: pattern for key, pattern in PATTERNS.items() if key != "critpt_hard"
}
PATTERNS_V5_1["automation_bench"] = (
    r"AutomationBench-AA v1\.5 \(([\d.]+)%(?:,[^)]*)?\)"
)
PATTERNS_V5_1["gdp_pdf"] = r"GDP\.pdf v1\.1 \(([\d.]+)%(?:,[^)]*)?\)"
PATTERNS_V5_1["frontier_physics"] = r"FrontierPhysics \(([\d.]+)%(?:,[^)]*)?\)"
PATTERNS_BY_VERSION = {"5.0.2": PATTERNS, "5.1": PATTERNS_V5_1, "5.1.1": PATTERNS_V5_1}


def _assert_patterns_cover_baskets() -> None:
    for version, basket in BASKETS.items():
        assert set(PATTERNS_BY_VERSION.get(version, {})) == set(basket["keys"]), (
            f"PATTERNS_BY_VERSION sync_aa не покрывает корзину {version}"
        )


_assert_patterns_cover_baskets()


def _patterns_for_version(version: str | None) -> dict | None:
    """Паттерны корзины версии: точное совпадение, иначе ближайшая
    зарегистрированная по отбрасыванию хвостовых компонентов
    (патч-версии делят паттерны базовой корзины)."""
    current = version
    while current:
        patterns = PATTERNS_BY_VERSION.get(current)
        if patterns is not None:
            return patterns
        if "." not in current:
            break
        current = current.rsplit(".", 1)[0]
    return None


# Сверка патч-версии индекса с методикой AA: страница методики публикует
# состав и веса таблицы. Патч-версия закреплённой корзины принимается
# автоматически, только если эта таблица совпала с корзиной пина ровно
# (подписи, веса и сплит Omniscience 10/5); любое расхождение — fail-closed
# до ручного ревью, как и минорная версия.
METHODOLOGY_URL = f"{AA_BASE_URL}/methodology/intelligence-benchmarking"
_METHODOLOGY_LABELS = {
    "aa_briefcase": "AA-Briefcase v1.1",
    "automation_bench": "AutomationBench-AA v1.5",
    "gdp_pdf": "GDP.pdf v1.1",
    "frontier_code": "FrontierCode-AA 2.0",
    "terminal_bench": "Terminal-Bench 4.1",
    "terminal_bench_science": "Terminal-Bench-Science 0.1",
    "frontier_physics": "FrontierPhysics",
    "omniscience": "AA-Omniscience v1.1",
    "hle_diamond": "HLE-Diamond",
}
_METHODOLOGY_SPLIT_RE = re.compile(
    r"Accuracy \((\d+(?:\.\d+)?)%\) and 1 - Hallucination Rate \((\d+(?:\.\d+)?)%\)"
)


def parse_methodology_weights(text: str) -> dict[str, float] | None:
    """Веса таблицы методики AA ({ключ корзины: доля}) или None, если
    таблица не распознана полностью. Вес строки — последний процент перед
    флагами Tool Usage/Private (✓/✗) в строке таблицы: заголовок следующей
    категории после веса тоже несёт процент, и он весом не является.
    Omniscience в таблице суммарна (15%), сплит — из её описания."""
    start = text.find("Intelligence Index Weighting")
    end = text.find("Additional Evaluations Beyond the Intelligence Index suite")
    if start < 0 or end <= start:
        return None
    segment = text[start:end]
    hits: list[tuple[int, str]] = []
    for key, label in _METHODOLOGY_LABELS.items():
        positions = [m.start() for m in re.finditer(re.escape(label), segment)]
        if len(positions) != 1:
            return None
        hits.append((positions[0], key))
    hits.sort()
    weights: dict[str, float] = {}
    for i, (pos, key) in enumerate(hits):
        slice_end = hits[i + 1][0] if i + 1 < len(hits) else len(segment)
        pcts = re.findall(r"(\d+(?:\.\d+)?)%\s*[✓✗]", segment[pos:slice_end])
        if not pcts:
            return None
        weights[key] = float(pcts[-1]) / 100.0
    split = _METHODOLOGY_SPLIT_RE.search(segment)
    if split is None:
        return None
    weights["omniscience_accuracy"] = float(split.group(1)) / 100.0
    weights["omniscience_non_hallucination"] = float(split.group(2)) / 100.0
    total = weights.pop("omniscience")
    parts = weights["omniscience_accuracy"] + weights["omniscience_non_hallucination"]
    if abs(parts - total) > 1e-9:
        return None
    return weights


def _fetch_methodology_weights(timeout: float) -> dict[str, float] | None:
    """Веса с живой страницы методики AA; любая сетевая/форматная
    проблема — None (вызывающий трактует как «не подтверждено»)."""
    try:
        text = strip_text(_fetch_text(METHODOLOGY_URL, timeout))
    except Exception as exc:  # noqa: BLE001 - сверка fail-closed по None
        print(f"WARNING: методика AA недоступна ({exc})", file=sys.stderr)
        return None
    return parse_methodology_weights(text)


def _methodology_matches_pinned(weights: dict[str, float] | None) -> bool:
    """Методика AA совпала с корзиной закреплённой версии ровно."""
    basket = BASKETS.get(EXPECTED_AA_INDEX_VERSION)
    if basket is None or weights is None:
        return False
    expected = basket["official_weights"]
    return set(weights) == set(expected) and all(
        abs(weights[k] - expected[k]) < 1e-9 for k in expected
    )


# Предохранитель deprecated-заморозки: больше этой доли известных моделей
# за один запуск — сигнал сломанного формата страницы, sync останавливается.
DEPRECATED_MASS_FRACTION = 1 / 3

# Цены страницы AA (НЕ effort-сегменты: цена за токен от effort не зависит).
# Якоря — подписанные фразы FAQ и карточки сводки; таблицы провайдеров
# и чарты страницы намеренно не парсим (там цены всех провайдеров и усилий).
_PRICE_NUM = r"([\d][\d,]*(?:\.\d+)?)"
# Перегенерированные страницы AA вставляют effort-аннотацию после цены
# («costs $0.30 (max) per 1M input tokens …») — якорь обязан её пропускать,
# иначе вся страница теряет pricing (живой случай DeepSeek V4.1 Flash 1214).
_EFFORT_ANNOTATION = r"(?:\s*\([A-Za-z]+\))?"
INPUT_OUTPUT_PRICE_RE = re.compile(
    rf"costs \${_PRICE_NUM}{_EFFORT_ANNOTATION} per 1M input tokens and "
    rf"\${_PRICE_NUM}{_EFFORT_ANNOTATION} per 1M output tokens"
)
CACHE_DISCOUNT_RE = re.compile(r"Cache discount (\d+(?:\.\d+)?)%")
PRINTED_BLENDED_RE = re.compile(
    rf"blended rate \((\d+):(\d+):(\d+) cache hit/input/output ratio\), "
    rf"this is \${_PRICE_NUM}{_EFFORT_ANNOTATION} per 1M tokens"
)
# Цена задачи Intelligence Index и токены на задачу — те же подписанные
# фразы карточки сводки/FAQ («Unknown …» у неизмеренных моделей — норма).
_TOKENS_NUM = r"([\d][\d,]*(?:\.\d+)?)\s*([kMB])?"
COST_PER_TASK_RE = re.compile(
    rf"costs \${_PRICE_NUM} per task to evaluate (.+?) on the Intelligence Index"
)
INPUT_TOKENS_PER_TASK_RE = re.compile(rf"Input tokens per task\s+{_TOKENS_NUM}\b")
OUTPUT_TOKENS_PER_TASK_RE = re.compile(
    rf"{_TOKENS_NUM}\s+Output tokens per Intelligence Index task"
)
OUTPUT_TOKENS_GENERATED_RE = re.compile(
    rf"generated\s+{_TOKENS_NUM}\s+output tokens per task", re.I
)
_EFFORT_PAREN_RE = re.compile(r"\(([^)]+)\)\s*$")


def _price_float(text: str) -> float:
    return float(text.replace(",", ""))


def _scaled_int(num_text: str, suffix: str | None) -> int:
    scaled = _price_float(num_text) * {
        "k": 1e3, "m": 1e6, "b": 1e9,
    }.get((suffix or "").lower(), 1.0)
    return round(scaled)


def parse_pricing(text: str) -> dict | None:
    """Сырой блок `pricing` из очищенного текста страницы или None.

    Вход/выход — FAQ-фраза провайдера по умолчанию, скидка кэша — карточка
    сводки (нет фразы → `cache_discount=None`). Невалидный диапазон →
    None (нормализация external_rating); вызывающий решает про WARNING.
    Поля цены задачи (`cost_per_task`, токены, effort) добавляются только
    когда страница их печатает; `Unknown` у AA — поле отсутствует.
    """
    m = INPUT_OUTPUT_PRICE_RE.search(text)
    if not m:
        return None
    discount = CACHE_DISCOUNT_RE.search(text)
    raw = {
        "input": _price_float(m.group(1)),
        "output": _price_float(m.group(2)),
        "cache_discount": _price_float(discount.group(1)) if discount else None,
    }
    cost = COST_PER_TASK_RE.search(text)
    if cost:
        raw["cost_per_task"] = _price_float(cost.group(1))
        paren = _EFFORT_PAREN_RE.search(cost.group(2).strip())
        if paren:
            raw["task_cost_effort"] = paren.group(1)
    in_tokens = INPUT_TOKENS_PER_TASK_RE.search(text)
    if in_tokens:
        raw["input_tokens_per_task"] = _scaled_int(
            in_tokens.group(1), in_tokens.group(2))
    out_tokens = OUTPUT_TOKENS_PER_TASK_RE.search(text) or \
        OUTPUT_TOKENS_GENERATED_RE.search(text)
    if out_tokens:
        raw["output_tokens_per_task"] = _scaled_int(
            out_tokens.group(1), out_tokens.group(2))
    return normalized_pricing(raw)


def parse_printed_blended(text: str) -> tuple[str, float] | None:
    """Напечатанный AA blended: (пропорция строкой, цена $/1M) или None."""
    m = PRINTED_BLENDED_RE.search(text)
    if not m:
        return None
    ratio = f"{m.group(1)}:{m.group(2)}:{m.group(3)}"
    return ratio, _price_float(m.group(4))


def price_canary_warnings(slug: str, pricing, text: str, effort_used=None) -> list[str]:
    """Сверка вычисленного blended с напечатанным AA (canary дрейфа формата).

    Пустой список — всё сошлось (или сравнивать не с чем: нет сырого pricing
    либо AA не напечатал blended). Допуск — округление входных цен со страницы
    до цента и процента скидки: max(0.006, 2% от напечатанного). Чужая
    пропорция → WARNING по slug; sync не останавливает. Сюда же — WARNING при
    несовпадении effort оценки задачи с effort_used записи.
    """
    norm = normalized_pricing(pricing)
    if norm is None:
        return []
    warnings: list[str] = []
    printed = parse_printed_blended(text)
    if printed is not None:
        ratio, printed_value = printed
        if ratio != PRICE_BLEND_VERSION:
            warnings.append(
                f"WARNING {slug}: пропорция blended у AA {ratio} "
                f"!= закреплённой {PRICE_BLEND_VERSION}"
            )
        else:
            computed = _blended_from_normalized(norm)
            tolerance = max(0.006, 0.02 * printed_value)
            if computed is not None and abs(computed - printed_value) > tolerance:
                warnings.append(
                    f"WARNING {slug}: вычисленный blended {computed:.4f} "
                    f"расходится с напечатанным AA {printed_value}"
                )
    task_effort = norm.get("task_cost_effort")
    if task_effort and effort_used and task_effort != str(effort_used).lower():
        warnings.append(
            f"WARNING {slug}: effort оценки задачи AA {task_effort} "
            f"!= effort_used {effort_used}"
        )
    return warnings


def _warn_pricing(slug: str, entry: dict, text: str) -> None:
    """Предупреждения по цене одной модели в stderr (отсутствие + canary)."""
    if entry.get("pricing") is None:
        print(f"WARNING {slug}: цена не найдена на странице AA", file=sys.stderr)
        return
    for warning in price_canary_warnings(
            slug, entry["pricing"], text, entry.get("effort_used")):
        print(warning, file=sys.stderr)


def _fetch_text(url: str, timeout: float) -> str:
    return _fetch_bytes(url, timeout).decode("utf-8", errors="ignore")


def fetch_page(slug: str, timeout: float = 30.0) -> str:
    return _fetch_text(f"{AA_BASE_URL}/models/{slug}", timeout)


def fetch_sitemap(timeout: float = 30.0) -> str:
    return _fetch_text(SITEMAP_URL, timeout)


def parse_sitemap_slugs(
    sitemap_text: str, excluded: frozenset | set | None = None
) -> dict[str, str | None]:
    """slug -> lastmod из sitemap AA ({} при пустом/битом входе).

    Служебные страницы (NON_MODEL_SLUGS) и slug из `excluded`
    (список исключённых discovery) отфильтровываются на этой границе —
    потребители sitemap о них не знают.
    """
    skip = NON_MODEL_SLUGS | (excluded or frozenset())
    result: dict[str, str | None] = {}
    for block in re.findall(r"<url>(.*?)</url>", sitemap_text, re.S):
        m_loc = re.search(r"<loc>https://artificialanalysis\.ai/models/([^<]+)</loc>", block)
        if not m_loc:
            continue
        slug = m_loc.group(1).strip().strip("/")
        if "/" in slug or not re.fullmatch(r"[a-z0-9][a-z0-9\-]*", slug):
            continue
        if slug in skip:
            continue
        m_mod = re.search(r"<lastmod>([^<]+)</lastmod>", block)
        result[slug] = m_mod.group(1).strip() if m_mod else None
    return result


def _fetch_bytes(url: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


_MANIFEST_RE = re.compile(
    r'"manifest"\s*:\s*\{"path"\s*:\s*"(/data/[^"]+\.txt)"\s*,\s*"key"\s*:\s*"([0-9a-f]{64})"\}'
)


def _extract_manifests(page_html: str) -> list[tuple[str, str]]:
    """Manifest зашифрованных chart-датасетов из SSR-HTML (path, key).

    RSC-payload экранирует кавычки (\\") — нормализуем перед поиском.
    """
    if "manifest" not in page_html:
        return []
    text = page_html.replace('\\"', '"')
    seen: list[tuple[str, str]] = []
    for path, key in _MANIFEST_RE.findall(text):
        if (path, key) not in seen:
            seen.append((path, key))
    return seen


def _decrypt_manifest_blob(key_hex: str, blob: bytes):
    """Расшифровка файла манифеста ровно по клиентской схеме AA:
    AES-256-GCM (ключ hex из манифеста, IV — SHA-256(ключ)[:12]) -> gzip -> JSON."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes.fromhex(key_hex)
    iv = hashlib.sha256(key).digest()[:12]
    plain = AESGCM(key).decrypt(iv, blob, None)
    return json.loads(gzip.decompress(plain).decode("utf-8"))


def _dataset_pricing(entry: dict) -> dict | None:
    """Цены варианта датасета -> нормализованный блок pricing или None.

    cacheHitDiscountPercent у AA в датасете — доля (0.8 = 80%),
    нормируем в проценты; битые значения отсекает normalized_pricing.
    """
    inp = _number_or_none(entry.get("price1mInputTokens"))
    out = _number_or_none(entry.get("price1mOutputTokens"))
    if inp is None or out is None:
        return None
    discount = _number_or_none(entry.get("cacheHitDiscountPercent"))
    if discount is not None and discount <= 1:
        discount = discount * 100
    return normalized_pricing(
        {"input": inp, "output": out, "cache_discount": discount}
    )


def _progress_map_from_dataset(obj) -> dict[str, dict] | None:
    """Датасет -> {release slug: {progress_index, pricing}} сильнейшего варианта.

    None — форма не похожа на датасет моделей (нет dict с models,
    где записи несут ключ progressIndex): provider-offers отсекается здесь.
    """
    if not isinstance(obj, dict):
        return None
    models = obj.get("models")
    if not isinstance(models, list) or not models:
        return None
    if not any(isinstance(m, dict) and "progressIndex" in m for m in models):
        return None
    best: dict[str, dict] = {}
    for entry in models:
        if not isinstance(entry, dict):
            continue
        slug = ((entry.get("release") or {}).get("slug") or "")
        value = _number_or_none(entry.get("progressIndex"))
        if not slug or value is None:
            continue
        current = best.get(slug)
        if current is None or value > current["progress_index"]:
            best[slug] = {
                "progress_index": float(value),
                "pricing": _dataset_pricing(entry),
            }
    return best


def _load_progress_map_from_manifests(
    manifests: list[tuple[str, str]] | None, timeout: float
) -> dict[str, dict]:
    """Карта Progress по известным manifest; fail-soft (WARNING и {})."""
    if not manifests:
        print("WARNING: Progress: manifest в странице не найден — progress=null", file=sys.stderr)
        return {}
    problems: list[str] = []
    for path, key in manifests:
        try:
            blob = _fetch_bytes(AA_BASE_URL + path, timeout)
            obj = _decrypt_manifest_blob(key, blob)
        except Exception as exc:  # noqa: BLE001 - fail-soft по дизайну D1
            problems.append(f"{path}: {exc}")
            continue
        pmap = _progress_map_from_dataset(obj)
        if pmap is None:
            problems.append(f"{path}: не датасет моделей")
            continue
        print(f"progress dataset: {path} ({len(pmap)} релизов с Progress)")
        return pmap
    print(
        "WARNING: Progress недоступен, progress=null у свежих записей: "
        + "; ".join(problems),
        file=sys.stderr,
    )
    return {}


def _load_progress_map(page_html: str | None, timeout: float) -> dict[str, dict]:
    """Карта Progress по manifest из HTML страницы; fail-soft.

    Любой сбой (нет manifest, сеть, крипто, форма) — WARNING и {}:
    вспомогательное поле не останавливает основной sync.
    """
    if not page_html:
        print("WARNING: Progress: нет страницы для manifest — progress=null", file=sys.stderr)
        return {}
    return _load_progress_map_from_manifests(_extract_manifests(page_html), timeout)


def _apply_progress(entry: dict, slug: str, progress_map: dict) -> None:
    """Проставить поля Progress записи из карты (null при отсутствии релиза)."""
    info = progress_map.get(slug)
    if info is None:
        entry["progress_index"] = None
        entry["progress_index_version"] = None
    else:
        entry["progress_index"] = info["progress_index"]
        entry["progress_index_version"] = PROGRESS_INDEX_VERSION


def _progress_only_entry(slug: str, pmap_entry: dict, version: str | None = None) -> dict:
    """Запись известной модели без полного вектора, но с Progress."""
    record = {
        "effort_used": None,
        "aa_index": None,
        "evaluations": {},
        "progress_index": pmap_entry["progress_index"],
        "progress_index_version": PROGRESS_INDEX_VERSION,
        "aa_index_version": version or EXPECTED_AA_INDEX_VERSION,
    }
    if pmap_entry.get("pricing") is not None:
        record["pricing"] = pmap_entry["pricing"]
    return record


def strip_text(page_html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", page_html)
    return re.sub(r"\s+", " ", html.unescape(text))


def parse_display_name(page_html: str) -> str:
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

def _check_segment(segment: str, slug: str, patterns: dict) -> None:
    """Неоднозначность внутри выбранного effort-сегмента: одна счётная
    метрика с двумя разными значениями в одном блоке — сигнал смены
    формата страницы. (AA легитимно приводит старые и новые версии
    бенчмарков рядом — паттерны закрепляют нужную версию.)"""
    for key in patterns:
        values = set(re.findall(patterns[key], segment))
        if len(values) > 1:
            raise ValueError(
                f"{slug}: неоднозначная подоценка {key} в блоке effort "
                f"(значения {sorted(values)})"
            )


def _pick_aa_version(text: str) -> str | None:
    """Версия Intelligence Index в тексте: доминирующий (мажоритарный)
    вариант; страницы AA упоминают исторические версии рядом с текущей
    (чейнджлог «v5.0.2 → v5.1»), поэтому любое единичное упоминание
    закреплённой версии корзину не выбирает. При равенстве частот —
    закреплённая версия, иначе первая по порядку встреча среди лидеров."""
    versions = re.findall(r"Intelligence Index v(\d+(?:\.\d+)*)", text)
    if not versions:
        return None
    counts: dict[str, int] = {}
    for version in versions:
        counts[version] = counts.get(version, 0) + 1
    top = max(counts.values())
    leaders = {v for v, c in counts.items() if c == top}
    if EXPECTED_AA_INDEX_VERSION in leaders:
        return EXPECTED_AA_INDEX_VERSION
    for version in versions:
        if version in leaders:
            return version
    return versions[0]


def _collect_evaluations(text: str, patterns: dict) -> tuple[dict, list[str]]:
    """(оценки, отсутствующие ключи) из текста блока/страницы по паттернам корзины."""
    evaluations, missing = {}, []
    for key in patterns:
        m = re.search(patterns[key], text)
        if not m:
            missing.append(key)
        else:
            evaluations[key] = float(m.group(1))
    return evaluations, missing


def _resolve_aa_index(text: str, effort: str | None) -> int | None:
    """Официальный индекс: сначала по effort-метке, затем generic."""
    if effort and effort != "headline":
        m = re.search(rf"scores (\d+) \({effort}\)", text, re.IGNORECASE)
        if m:
            return int(m.group(1))
    m = re.search(
        r"scores (\d+) on the Artificial Analysis Intelligence Index", text
    )
    return int(m.group(1)) if m else None


def _parse_segment(segment: str, effort: str, patterns: dict) -> tuple[dict, list[str]]:
    """(частичная запись, список отсутствующих ключей) одного сегмента."""
    evaluations, missing = _collect_evaluations(segment, patterns)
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


def _with_pricing(entry: dict, text: str) -> dict:
    """Дополнить запись модели блоком `pricing`, если страница его отдала.

    Цена не участвует в валидности вектора оценок: нет цен — запись как раньше.
    """
    pricing = parse_pricing(text)
    if pricing is not None:
        entry["pricing"] = pricing
    return entry


def _page_is_deprecated(text: str) -> bool:
    """Явный признак deprecated в начале очищенного текста страницы:
    баннер «This model is deprecated» или Unknown-индекс в сводке.
    Якорение к началу обязательно — в хвостах страниц AA упоминает
    чужие модели, в том числе deprecated."""
    head = text[:4000].lower()
    return (
        "this model is deprecated" in head
        or "unknown out of 4 units for intelligence" in head
    )


def parse_model_page(text: str, slug: str) -> dict:
    """Снапшот-запись одной модели из очищенного текста страницы.

    Effort-осведомлённо: индекс и все подоценки берутся из одного
    сегмента старшего доступного effort; неполный старший сегмент —
    ошибка, значения разных effort не смешиваются (D1 ревью).
    Поднимает ValueError с именем slug и поля при любой отсутствующей
    или неоднозначной величине — вызывающий трактует как невалидный ответ.
    Паттерны выбираются по корзине фактической версии страницы;
    версии без корзины — ошибка с именем версии (гейт принятия версии).
    """
    version = _pick_aa_version(text)
    patterns = (
        _patterns_for_version(version)
        if version is not None
        else PATTERNS_BY_VERSION[EXPECTED_AA_INDEX_VERSION]
    )
    if patterns is None:
        raise ValueError(
            f"{slug}: нет корзины версии AA {version} — "
            f"sync остановлен до ревью новой версии"
        )
    markers = [
        (m.start(), (m.group(1) or m.group(2)).lower())
        for m in EFFORT_MARKER_RE.finditer(text)
    ]
    if not markers:
        return _parse_headline(text, slug, patterns, version)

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
    first_missing: list[str] | None = None
    for effort, segment in top:
        parsed, missing = _parse_segment(segment, effort, patterns)
        if first_missing is None:
            first_missing = missing
        if not missing and (
            best is None or len(segment) < len(best_segment)
        ):
            best, best_segment = parsed, segment
    if best is None:
        effort_name = top[0][0]
        raise ValueError(
            f"{slug}: неполный вектор старшего effort {effort_name}: "
            f"отсутствуют {first_missing}"
        )

    entry = best
    _check_segment(best_segment, slug, patterns)
    if entry["aa_index"] is None:
        # Индекс иногда напечатан до блока effort («scores 65 (max)»);
        # метка effort делает этот поиск однозначным. Generic-fallback
        # (первое «scores … Index» страницы) — legacy-семантика страниц
        # без effort-индекса (напр. Kimi K3): сегментные generic-совпадения
        # из хвостов страниц не используем.
        entry["aa_index"] = _resolve_aa_index(text, entry["effort_used"])
        if entry["aa_index"] is None:
            raise ValueError(f"{slug}: не найден официальный индекс AA")
    # Версию записи определяет страница целиком (доминирующая версия
    # текста), а не упоминания внутри выбранного effort-сегмента.
    if version is not None:
        entry["aa_index_version"] = version
    elif entry["aa_index_version"] is None:
        raise ValueError(f"{slug}: не найдена версия Intelligence Index")
    return _with_pricing(entry, text)


def _parse_headline(text: str, slug: str, patterns: dict, version: str | None = None) -> dict:
    """Legacy-путь страницы без объявлений effort (один блок)."""
    evaluations, missing = _collect_evaluations(text, patterns)
    if missing:
        raise ValueError(f"{slug}: не найдена подоценка {missing[0]}")

    m = EFFORT_MARKER_RE.search(text)
    effort_used = (m.group(1) or m.group(2)).lower() if m else "headline"

    aa_index = _resolve_aa_index(text, effort_used)
    if aa_index is None:
        raise ValueError(f"{slug}: не найден официальный индекс AA")

    aa_index_version = version or _pick_aa_version(text)
    if aa_index_version is None:
        raise ValueError(f"{slug}: не найдена версия Intelligence Index")

    return _with_pricing({
        "effort_used": effort_used,
        "aa_index": aa_index,
        "aa_index_version": aa_index_version,
        "evaluations": evaluations,
    }, text)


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
            entry.get("evaluations", {}),
            entry.get("aa_index"),
            entry.get("aa_index_version"),
        ):
            problems.append(f"{slug}: {problem}")
    if len(versions) != 1 or not aa_version_is_current(
        next(iter(versions), None), EXPECTED_AA_INDEX_VERSION
    ):
        problems.append(
            f"версия индекса AA: ожидалась {EXPECTED_AA_INDEX_VERSION} "
            f"(или её патч-вариант той же корзины, подтверждённый методикой AA), "
            f"получено {sorted(map(str, versions))} — остановитесь и "
            f"обновите EXPECTED_AA_INDEX_VERSION и карту официальных весов "
            f"после ревью изменений AA"
        )
    if problems:
        raise ValueError("\n".join(problems))
    models = {}
    for slug, entry in entries.items():
        record = {
            "effort_used": entry["effort_used"],
            "aa_index": entry["aa_index"],
            "evaluations": entry["evaluations"],
            **progress_fields(entry),
        }
        pricing = normalized_pricing(entry.get("pricing"))
        if pricing is not None:
            record["pricing"] = pricing
        models[slug] = record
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
    if not path.is_file():
        return ""
    return file_sha256(path)


def _registry_key(entries: list[dict]) -> list[tuple[str, str, str]]:
    return sorted(
        (e["id"], e.get("name", ""), e.get("added", "")) for e in entries
    )


def _is_gone_code(code: int) -> bool:
    return code in (404, 410)


def _is_retryable_code(code: int) -> bool:
    return code == 429 or code >= 500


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
    if _registry_key(current) == _registry_key(entries):
        return "unchanged"
    text = format_registry(entries)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return "written"




def _candidate_fields(entry: dict) -> dict:
    """Проекция записи снимка/истории в поля кандидата заморозки."""
    fields = {
        "effort_used": entry.get("effort_used"),
        "aa_index": entry.get("aa_index"),
        "evaluations": entry.get("evaluations", {}),
    }
    if entry.get("pricing") is not None:
        fields["pricing"] = entry["pricing"]
    if entry.get("frozen_personal") is not None:
        fields["frozen_personal"] = entry["frozen_personal"]
    _pf = progress_fields(entry)
    if _pf["progress_index"] is not None:
        fields.update(_pf)
    return fields


def _frozen_candidate_valid(fields: dict, version: str | None) -> bool:
    """Замороженная запись пригодна только валидная (D6 ревью):
    типы/диапазоны подоценок корзины своей версии и целочисленный индекс."""
    if not isinstance(fields.get("aa_index"), int):
        return False
    return not validate_evaluations(
        fields.get("evaluations") or {}, fields["aa_index"], version
    )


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
            _candidate_fields(entry),
            entry.get("last_seen_at") or (prev_snapshot or {}).get("fetched_at"),
            record_aa_version(entry, (prev_snapshot or {}).get("aa_index_version")),
        ))
    if slug in history_last_seen:
        seen = history_last_seen[slug]
        candidates.append((
            _candidate_fields(seen),
            seen.get("last_seen_at"),
            seen.get("aa_index_version"),
        ))
    for fields, last_seen_at, version in candidates:
        if _frozen_candidate_valid(fields, version):
            frozen = {
                **fields,
                "frozen": True,
                "last_seen_at": last_seen_at,
                "aa_index_version": version,
            }
            stamp = _number_or_none(fields.get("frozen_personal"))
            if stamp is not None:
                frozen["frozen_personal"] = stamp
            else:
                frozen.pop("frozen_personal", None)
                computed, _, _ = personal_and_categories(
                    fields.get("evaluations") or {}, fields.get("aa_index"), version
                )
                if computed is not None:
                    frozen["frozen_personal"] = computed
            return frozen
    return None


def _resolve_gone(gone, prev_snapshot, history_path):
    """(замороженные записи, [(slug, сообщение)] неразрешённых) для HTTP 404/410.

    История читается только ради slug, у которых нет валидной записи
    в прошлом снимке (`only=`).
    """
    prev_models = (prev_snapshot or {}).get("models") or {}
    def _prev_valid(slug: str) -> bool:
        entry = prev_models.get(slug)
        if entry is None:
            return False
        version = record_aa_version(entry, (prev_snapshot or {}).get("aa_index_version"))
        return _frozen_candidate_valid(_candidate_fields(entry), version)
    needed = {slug for slug in gone if not _prev_valid(slug)}
    history_last_seen = (
        load_history_last_seen(history_path, only=needed) if needed else {}
    )
    frozen_entries: dict[str, dict] = {}
    unresolved: list[tuple[str, str]] = []
    for slug in gone:
        frozen = _frozen_entry(slug, prev_snapshot, history_last_seen)
        if frozen is None:
            unresolved.append((
                slug,
                f"{slug}: нет последнего полного значения "
                f"(страница недоступна, deprecated или неполна)",
            ))
        else:
            frozen_entries[slug] = frozen
    return frozen_entries, unresolved


def _entry_failure_verdict(entry: dict) -> str | None:
    """Классификация распарсенной страницы кандидата: None — полная
    валидная запись текущей версии (можно добавлять); deprecated — не
    текущая версия (старая корзина или неподтверждённый патч);
    incomplete — текущая версия, но набор невалиден."""
    if not aa_version_is_current(
        entry.get("aa_index_version"), EXPECTED_AA_INDEX_VERSION
    ):
        return VERDICT_DEPRECATED
    if validate_evaluations(
        entry.get("evaluations", {}),
        entry.get("aa_index"),
        entry.get("aa_index_version"),
    ):
        return VERDICT_INCOMPLETE
    return None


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
            if _is_gone_code(exc.code) or attempt == 2 or not _is_retryable_code(exc.code):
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


def _read_json_state(path: Path) -> tuple[str, object, str]:
    """Толерантное чтение JSON-состояния: ("ok", data, "") |
    ("missing", None, "") | ("invalid", None, текст_ошибки).
    Политику молчания/предупреждений держит вызывающий загрузчик."""
    try:
        return "ok", json.loads(path.read_text(encoding="utf-8")), ""
    except FileNotFoundError:
        return "missing", None, ""
    except (OSError, json.JSONDecodeError) as exc:
        return "invalid", None, str(exc)


def _load_candidates(path: Path) -> dict:
    """Состояние кандидатов discovery: {slug: {checked_at, verdict,
    attempts, aa_index_version?}}.

    Legacy-записи терпимы: поле lastmod отбрасывается при чтении,
    отсутствующая/битая дата трактуется вызывающим как истёкший срок.
    Отсутствующий/битый файл — пустой словарь молча; не-объект — WARNING.
    """
    status, data, _err = _read_json_state(path)
    if status != "ok":
        return {}
    if not isinstance(data, dict):
        print(f"WARNING: {path} не объект — состояние кандидатов сброшено", file=sys.stderr)
        return {}
    return {
        k: {kk: vv for kk, vv in v.items() if kk != "lastmod"}
        for k, v in data.items()
        if isinstance(v, dict)
    }


def _attempts_of(rec: dict) -> int:
    """Счётчик подряд идущих неудачных проверок; legacy без поля — 0."""
    try:
        return max(0, int(rec.get("attempts") or 0))
    except (TypeError, ValueError):
        return 0


def _failure_record(verdict: str, today: str, prev_rec: dict) -> dict:
    """Запись неудачной проверки кандидата: attempts растёт при
    incomplete/deprecated и сохраняется при error."""
    inc = 0 if verdict == VERDICT_ERROR else 1
    return {
        "verdict": verdict,
        "checked_at": today,
        "attempts": _attempts_of(prev_rec) + inc,
    }


def _recheck_interval_days(verdict: str, attempts: int) -> int:
    """Интервал до следующей проверки по лестнице вердикта:
    incomplete 7/30/90 дней, deprecated 30/90; неизвестный вердикт
    трактуется как incomplete."""
    ladder = _RECHECK_INTERVALS.get(verdict, _RECHECK_INTERVALS[VERDICT_INCOMPLETE])
    return ladder[min(max(attempts, 1), len(ladder)) - 1]


def _load_ignored(path: Path) -> set[str]:
    """Исключённые slug из aa_ignored.json (JSON-массив строк): синк файл
    только читает, ведёт его владелец. Отсутствующий или битый файл —
    пустой набор + WARNING: молчаливая потеря списка возвращает
    исключённые модели в discovery."""
    status, data, err = _read_json_state(path)
    if status == "missing":
        print(f"WARNING: {path} отсутствует — список исключённых пуст", file=sys.stderr)
        return set()
    if status == "invalid":
        print(f"WARNING: {path} нечитаем ({err}) — список исключённых пуст", file=sys.stderr)
        return set()
    if not isinstance(data, list):
        print(f"WARNING: {path} не массив — список исключённых пуст", file=sys.stderr)
        return set()
    return {s for s in data if isinstance(s, str) and s}


def _candidate_checked_date(rec: dict) -> date | None:
    raw = str(rec.get("checked_at") or "")[:10]
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


def _candidate_due(rec: dict, today_date: date) -> bool:
    """Срок перепроверки кандидата наступил: сетевые ошибки — на
    следующий день после проверки, остальные — по интервалу вердикта
    и счётчику неудач; deprecated с версией не текущего пина должный
    сразу (версия хранится в записи, пробуждение не зависит от того,
    в каком запуске пин сменился)."""
    checked = _candidate_checked_date(rec)
    if checked is None:
        return True
    verdict = str(rec.get("verdict") or "")
    if verdict == VERDICT_ERROR:
        return checked < today_date
    if verdict == VERDICT_DEPRECATED and not aa_version_is_current(
        rec.get("aa_index_version"), EXPECTED_AA_INDEX_VERSION
    ):
        return True
    interval = _recheck_interval_days(verdict, _attempts_of(rec))
    return checked <= today_date - timedelta(days=interval)


def _candidate_verdict(exc: Exception) -> str:
    """Сетевая ошибка кандидата — 'error' (повтор в следующий запуск),
    всё остальное (парсинг/неполнота) — 'incomplete'."""
    if isinstance(exc, urllib.error.HTTPError):
        return VERDICT_ERROR if _is_retryable_code(exc.code) else VERDICT_INCOMPLETE
    if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError)):
        return VERDICT_ERROR
    return VERDICT_INCOMPLETE


def _snapshot_check_age_hours(
    snapshot: dict | None, now: datetime | None = None
) -> float | None:
    """Возраст последней успешной проверки снимка в часах или None.

    Берётся `checked_at` (дата проверки даже без изменений данных),
    при его отсутствии — `fetched_at` (fallback projection `section_meta`).
    Непарсируемые/отсутствующие метки и метка из будущего дают None:
    гейт свежести fail-open и должен пропустить sync дальше, а не
    запирать его навсегда на битых данных.
    """
    if not snapshot:
        return None
    raw = snapshot.get("checked_at") or snapshot.get("fetched_at")
    if not raw:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    age = ((now or datetime.now(timezone.utc)) - stamp).total_seconds() / 3600.0
    return age if age >= 0 else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Синхронизация снапшота AA")
    parser.add_argument("--snapshot", type=Path, default=SNAPSHOT_PATH)
    parser.add_argument("--history", type=Path, default=HISTORY_PATH)
    parser.add_argument(
        "--candidates", type=Path,
        default=SNAPSHOT_PATH.parent / "aa_candidates.json",
        help="файл состояния кандидатов discovery",
    )
    parser.add_argument(
        "--ignored", type=Path, default=None,
        help="файл исключённых slug discovery (по умолчанию aa_ignored.json "
             "рядом со снимком)",
    )
    parser.add_argument("--models", type=Path, default=None,
                        help="путь к реестру (по умолчанию elo.MODELS_PATH)")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--no-discover", action="store_true",
                        help="не обнаруживать новые модели AA по sitemap")
    parser.add_argument(
        "--skip-if-unchanged",
        action="store_true",
        help="не перезаписывать снапшот, если модели и версия индекса те же",
    )
    parser.add_argument(
        "--min-check-interval-hours",
        type=float,
        default=0.0,
        help="плановая попытка workflow: не ходить в сеть, если последняя "
        "успешная проверка (checked_at снимка) была младше N часов; "
        "код 0, файлы не трогаются (0 — гейт выключен)",
    )
    parser.add_argument(
        "--accept-mass-freeze",
        action="store_true",
        help="принять массовую волну новых заморозок (ручной переходный "
        "запуск при смене версии AA; ежедневный workflow флаг не ставит)",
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
    # Гейт свежести плановой попытки: workflow запускается ежечасно
    # (GitHub может задержать или потерять конкретный тик), но настоящая
    # проверка — не чаще раза в порог часов с последней успешной.
    # Свежая попытка выходит кодом 0 до сети и до любых записей файлов:
    # шаг коммита workflow тогда просто не находит изменений.
    if args.min_check_interval_hours > 0:
        age_hours = _snapshot_check_age_hours(prev_snapshot)
        if age_hours is not None and age_hours < args.min_check_interval_hours:
            print(
                f"пропуск по свежести проверки: последняя была "
                f"{age_hours:.1f} ч назад (< {args.min_check_interval_hours:g} ч), "
                f"сеть не запрашивалась"
            )
            return 0
    prev_models = (prev_snapshot or {}).get("models") or {}
    # Уже замороженные в прошлом снимке slug: их повторная заморозка —
    # стабильный статус, а не событие (предохранитель считает новые).
    already_frozen = {
        slug
        for slug, rec in prev_models.items()
        if isinstance(rec, dict) and rec.get("frozen")
    }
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
    deprecated_slugs: list[str] = []
    grandfather_slugs: list[str] = []
    display_names: dict[str, str] = {}
    stats = {"requests": 0, "retries": 0}
    first_manifests: list[tuple[str, str]] | None = None
    deferred_parse: list[tuple[str, str]] = []
    progress_only_slugs: list[str] = []
    pin_just_raised = (
        (prev_snapshot or {}).get("aa_index_version") is not None
        and (prev_snapshot or {}).get("aa_index_version") != EXPECTED_AA_INDEX_VERSION
    )
    def _record_error(slug_: str, exc_) -> None:
        errors.append(f"{slug_}: {exc_}")
        print(f"ERROR {slug_}: {exc_}", file=sys.stderr)

    def _abort_if_errors() -> bool:
        if not errors:
            return False
        print(
            f"ERROR: снапшот не записан, ошибок: {len(errors)} "
            "(существующий файл не тронут)",
            file=sys.stderr,
        )
        return True

    # Гейт патч-версии: версия той же минорной линии, но не пин, принимается
    # один раз за запуск после сверки методики AA; неподтверждённая версия
    # (и повторные встречи с ней) — False без повторных запросов методики.
    alias_checked: set[str] = set()
    alias_rejected: set[str] = set()

    def _gate_alias_version(version: str | None) -> bool:
        if (
            version is None
            or version == EXPECTED_AA_INDEX_VERSION
            or version in alias_checked
        ):
            return True
        if not is_patch_variant_of(version, EXPECTED_AA_INDEX_VERSION):
            return True
        if version in alias_rejected:
            return False
        if _methodology_matches_pinned(_fetch_methodology_weights(args.timeout)):
            alias_checked.add(version)
            print(
                f"ok: патч-версия AA {version} принята автоматически — "
                f"состав и веса методики AA совпали с корзиной "
                f"{EXPECTED_AA_INDEX_VERSION}"
            )
            return True
        alias_rejected.add(version)
        print(
            f"ERROR: патч-версия AA {version} методикой AA не подтверждена "
            f"(состав или веса отличаются от корзины "
            f"{EXPECTED_AA_INDEX_VERSION}) — sync остановлен до ревью",
            file=sys.stderr,
        )
        return False

    for slug in slugs:
        try:
            page_html = _fetch_page_resilient(slug, args.timeout, stats)
        except urllib.error.HTTPError as exc:
            if _is_gone_code(exc.code):
                gone.append(slug)
                print(f"gone {slug}: HTTP {exc.code} — кандидат на заморозку", file=sys.stderr)
            else:
                _record_error(slug, exc)
            continue
        except Exception as exc:  # noqa: BLE001 - сетевая ошибка = невалиден источник
            _record_error(slug, exc)
            continue
        if first_manifests is None:
            _manifests = _extract_manifests(page_html)
            if _manifests:
                first_manifests = _manifests
        page_text = strip_text(page_html)
        if not _gate_alias_version(_pick_aa_version(page_text)):
            return 1
        try:
            entry = parse_model_page(page_text, slug)
        except Exception as exc:  # noqa: BLE001 - парс-ошибка: deprecated/grandfather или fatal
            if "нет корзины версии" in str(exc):
                # Гейт реестра корзин — не grandfather: версия AA без принятой
                # корзины останавливает sync, а не замораживает модели.
                _record_error(slug, exc)
            elif _page_is_deprecated(page_text):
                deprecated_slugs.append(slug)
                gone.append(slug)
                print(
                    f"WARNING {slug}: страница deprecated/Unknown — "
                    f"заморозка по последнему полному значению ({exc})",
                    file=sys.stderr,
                )
            elif pin_just_raised:
                grandfather_slugs.append(slug)
                gone.append(slug)
                print(
                    f"WARNING {slug}: неполный вектор новой версии при поднятом pin — "
                    f"grandfather-заморозка ({exc})",
                    file=sys.stderr,
                )
            else:
                # Решение отложено до карты Progress: с Progress slug
                # станет Progress-only записью, без — обычной ошибкой.
                deferred_parse.append((slug, str(exc)))
            continue
        try:
            _warn_pricing(slug, entry, page_text)
            briefcase_raw = None
            if official_weights(entry.get("aa_index_version")) is not None:
                briefcase_raw = briefcase_norm_unclipped(
                    entry["aa_index"], entry["evaluations"], entry["aa_index_version"]
                )
        except Exception as exc:  # noqa: BLE001 - success-путь остаётся per-slug ошибкой
            _record_error(slug, exc)
            continue
        entries[slug] = entry
        display_names[slug] = parse_display_name(page_html)
        print(f"ok {slug}: aa={entry['aa_index']} effort={entry['effort_used']}")
        if briefcase_raw is not None and not 0 <= briefcase_raw <= 100:
            print(
                f"WARNING {slug}: briefcase_norm {briefcase_raw:.1f} вне 0..100 (клемп)",
                file=sys.stderr,
            )
    freeze_slugs = deprecated_slugs + grandfather_slugs
    # Предохранитель ловит внезапную массовую поломку формата: в счёт идут
    # только новые заморозки. Уже замороженная когорта (стабильный статус
    # deprecated у AA) ежедневный синк не блокирует; массовую волну при
    # смене версии AA владелец принимает явным флагом.
    new_freeze_slugs = [s for s in freeze_slugs if s not in already_frozen]
    if (
        new_freeze_slugs
        and len(new_freeze_slugs) > len(known_ids) * DEPRECATED_MASS_FRACTION
    ):
        if args.accept_mass_freeze:
            print(
                f"WARNING: массовая заморозка {len(new_freeze_slugs)} из "
                f"{len(known_ids)} известных моделей принята флагом "
                f"--accept-mass-freeze (всего замороженных: {len(freeze_slugs)})",
                file=sys.stderr,
            )
        else:
            errors.append(
                f"массовая недоступность как deprecated/grandfather: "
                f"{sorted(new_freeze_slugs)}"
            )
            print(
                f"ERROR: заморожено по deprecated/grandfather "
                f"{len(new_freeze_slugs)} из {len(known_ids)} известных "
                f"моделей (всего замороженных: {len(freeze_slugs)}) — похоже "
                f"на поломку формата, sync остановлен",
                file=sys.stderr,
            )
    if errors:
        # Обречённый прогон: Progress не качаем, deferred — обычные ошибки.
        for _slug, _exc_text in deferred_parse:
            _record_error(_slug, _exc_text)
        _abort_if_errors()
        return 1
    progress_map = _load_progress_map_from_manifests(first_manifests, args.timeout)
    for _slug, _exc_text in deferred_parse:
        if _slug in progress_map:
            progress_only_slugs.append(_slug)
            print(f"progress-only {_slug}: нет полного вектора, Progress сохранён")
        else:
            _record_error(_slug, _exc_text)
    if _abort_if_errors():
        return 1
    if not entries and not progress_only_slugs:
        print(
            "ERROR: снапшот не записан, ни одна модель не получена с источника "
            f"(ушедших: {len(gone)})",
            file=sys.stderr,
        )
        return 1

    # Обнаружение новых моделей AA (best-effort: ошибки кандидатов не фатальны).
    # Состояние кандидатов — вердикт, дата проверки и счётчик неудач:
    # отбор и интервалы перепроверки идут по датам и attempts (у модельных
    # страниц AA в sitemap нет lastmod). Невиданные slug и должные
    # кандидаты делят суммарный лимит DISCOVERY_PER_RUN за запуск.
    ignored_path = args.ignored or (args.snapshot.parent / "aa_ignored.json")
    ignored_slugs = _load_ignored(ignored_path)
    new_reg_entries: list[dict] = []
    candidates_state = _load_candidates(args.candidates)
    candidates_before = dict(candidates_state)
    candidates_checked = 0
    candidates_waiting = 0
    disc_counts = {v: 0 for v in CANDIDATE_VERDICTS}
    disc_parse_failures = 0
    if not args.no_discover:
        try:
            sitemap = parse_sitemap_slugs(fetch_sitemap(args.timeout), excluded=ignored_slugs)
            stats["requests"] += 1
        except Exception as exc:  # noqa: BLE001
            print(f"WARNING: sitemap недоступен, обнаружение пропущено: {exc}", file=sys.stderr)
            sitemap = {}
        if not sitemap:
            print("WARNING: sitemap пуст — обнаружение пропущено", file=sys.stderr)
        else:
            candidates_state = {
                slug: rec for slug, rec in candidates_state.items()
                if slug in sitemap
            }
        today_date = date.fromisoformat(today)

        def _is_unknown(slug: str) -> bool:
            return slug not in known_ids and slug not in prev_models

        unseen = sorted(
            slug for slug in sitemap
            if _is_unknown(slug) and slug not in candidates_state
        )
        due = sorted(
            (
                slug for slug in sitemap
                if _is_unknown(slug)
                and slug in candidates_state
                and _candidate_due(candidates_state[slug], today_date)
            ),
            key=lambda s: (
                _candidate_checked_date(candidates_state[s]) or date.min,
                s,
            ),
        )
        queued = (unseen + due)[:DISCOVERY_PER_RUN]
        candidates_waiting = len(unseen) + len(due) - len(queued)
        skipped: list[str] = []
        for slug in queued:
            candidates_checked += 1
            prev_rec = candidates_state.get(slug) or {}
            try:
                stats["requests"] += 1
                page_html = fetch_page(slug, args.timeout)
            except Exception as exc:  # noqa: BLE001 - fetch недоступен: пропуск
                verdict = _candidate_verdict(exc)
                disc_counts[verdict] += 1
                candidates_state[slug] = _failure_record(verdict, today, prev_rec)
                skipped.append(f"{slug}: {exc}")
                continue
            try:
                page_text = strip_text(page_html)
                if not _gate_alias_version(_pick_aa_version(page_text)):
                    raise ValueError(
                        f"{slug}: патч-версия индекса AA методикой не подтверждена"
                    )
                entry = parse_model_page(page_text, slug)
                _warn_pricing(slug, entry, page_text)
            except Exception as exc:  # noqa: BLE001 - страница не распарсилась: пропуск
                disc_parse_failures += 1
                verdict = _candidate_verdict(exc)
                disc_counts[verdict] += 1
                candidates_state[slug] = _failure_record(verdict, today, prev_rec)
                skipped.append(f"{slug}: {exc}")
                continue
            failure = _entry_failure_verdict(entry)
            if failure is not None:
                disc_counts[failure] += 1
                rec = _failure_record(failure, today, prev_rec)
                if failure == VERDICT_DEPRECATED:
                    rec["aa_index_version"] = entry.get("aa_index_version")
                candidates_state[slug] = rec
                skipped.append(slug)
                continue
            candidates_state.pop(slug, None)
            entries[slug] = entry
            name = parse_display_name(page_html) or slug
            display_names[slug] = name
            new_reg_entries.append({"id": slug, "name": name, "added": today})
            print(f"new {slug}: добавлена в реестр и снапшот")
        if skipped:
            print(
                f"WARNING: slug без полного набора подоценок пропущены "
                f"({len(skipped)}): {' '.join(skipped)}",
                file=sys.stderr,
            )
    # Формат строки — контракт с sync-external.yml (grep/sed по checked=
    # и parse_failures=); менять только вместе с workflow.
    print(
        f"discovery: checked={candidates_checked} waiting={candidates_waiting} "
        f"incomplete={disc_counts[VERDICT_INCOMPLETE]} "
        f"deprecated={disc_counts[VERDICT_DEPRECATED]} "
        f"error={disc_counts[VERDICT_ERROR]} parse_failures={disc_parse_failures}"
    )
    frozen_entries: dict[str, dict] = {}
    if gone:
        frozen_entries, unresolved = _resolve_gone(
            gone, prev_snapshot, args.history
        )
        still_unresolved: list[str] = []
        for slug, problem in unresolved:
            if slug in progress_map:
                progress_only_slugs.append(slug)
                print(f"progress-only {slug}: нет последнего полного значения, Progress сохранён")
            else:
                still_unresolved.append(problem)
        if still_unresolved:
            for problem in still_unresolved:
                print(f"ERROR {problem}", file=sys.stderr)
            print(
                "ERROR: снапшот не записан, есть slug без последнего значения "
                "(существующий файл не тронут)",
                file=sys.stderr,
            )
            return 1

    # Единая точка применения Progress — после всех слияний, до сборки
    # снапшота: live/candidate — из карты (null при отсутствии релиза),
    # frozen — из карты при наличии, иначе прежнее значение сохраняется.
    for _slug, _entry in entries.items():
        _apply_progress(_entry, _slug, progress_map)
    for _slug, _fentry in frozen_entries.items():
        if _slug in progress_map:
            _apply_progress(_fentry, _slug, progress_map)
        else:
            _fentry.setdefault("progress_index", None)
            _fentry.setdefault("progress_index_version", None)

    fetched_at = datetime.now(timezone.utc).isoformat()
    # checked_at — момент последней успешной проверки AA (конец этого
    # прогона). Пишется в снимок при каждом успешном sync, включая
    # неизменённый (`--skip-if-unchanged`): отличает «проверено сегодня,
    # AA молчит» от «синхронизация мертва» на доске. В сравнении
    # неизменности (snapshot_unchanged), истории и дайджесте не участвует —
    # см. external_rating.external_digest (без checked_at) и D-check ниже.
    checked_at = fetched_at
    try:
        payload = build_snapshot(entries, fetched_at)
    except ValueError as exc:
        print(f"ERROR: невалидный снапшот:\n{exc}", file=sys.stderr)
        return 1
    payload["checked_at"] = checked_at
    fetched_models = {
        slug: payload["models"][slug] for slug in entries
    }
    payload["models"].update(frozen_entries)
    for slug in progress_only_slugs:
        if slug not in payload["models"] and slug in progress_map:
            payload["models"][slug] = _progress_only_entry(
                slug, progress_map[slug], payload["aa_index_version"]
            )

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
    registry_changed = _registry_key(updated_entries) != _registry_key(reg_entries)
    # Новые для владельца модели этого прогона: записи, которых не было
    # ни в реестре на старте, ни в прошлом снимке (orphan-adoption уже
    # известного снимку slug новой моделью не считается). Строка
    # `new_models:` — контракт с sync-external.yml (Telegram о результате
    # прогона); её отсутствие в логе = гейт свежести или падение синка.
    added_slugs = sorted(
        {e["id"] for e in updated_entries} - known_ids - set(prev_models)
    )
    new_models_line = f"new_models: {len(added_slugs)}:" + (
        f" {','.join(added_slugs)}" if added_slugs else ""
    )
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
        # Оценки те же — обновляем только checked_at (дата последней
        # проверки): доска показывает «проверено», история и fetched_at
        # не трогаются, индекс не пересобирается дайджестом (см. D-check).
        prev_checked = (prev_snapshot or {}).get("checked_at")
        if prev_checked != checked_at:
            prev_payload = dict(prev_snapshot or {})
            prev_payload["checked_at"] = checked_at
            write_json_atomic(args.snapshot, prev_payload, sort_keys=True, trailing_newline=True, mkdir=True)
            print(f"дата проверки обновлена: checked_at {checked_at} ({stats_line})")
        if registry_changed or candidates_changed:
            print(f"без изменений оценок: снимок не перезаписан ({stats_line})")
        else:
            print(f"без изменений: снимок не перезаписан ({stats_line})")
        print(new_models_line)
        return 0

    write_json_atomic(args.snapshot, payload, sort_keys=True, trailing_newline=True, mkdir=True)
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
    print(new_models_line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())