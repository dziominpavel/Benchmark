"""Предложения шлюзов-агрегаторов моделей: нормализация каталогов, blended-цены,
группировка модели по шлюзам и детектор бесплатных/скидочных предложений.

Чистая логика поверх снапшота (`data/external/offers_snapshot.json`) и истории
(`data/external/offers_history.jsonl`); запись файлов — в `sync_offers.py`.
Цены в снапшоте уже USD/1M; blended считается при чтении той же формулой 7:2:1,
что и цена главной доски (`PRICE_BLEND_WEIGHTS`), но цена кэша здесь — явный
`cache_read` источника, а не скидка от цены входа.
"""
import json
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from external_rating import PRICE_BLEND_WEIGHTS  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent.parent
EXTERNAL_DIR = BASE_DIR / "data" / "external"
SNAPSHOT_PATH = EXTERNAL_DIR / "offers_snapshot.json"
HISTORY_PATH = EXTERNAL_DIR / "offers_history.jsonl"
SUBSCRIPTIONS_PATH = EXTERNAL_DIR / "subscription_offers.json"
GATEWAY_REGISTRY_PATH = EXTERNAL_DIR / "gateway_registry.json"

PROVIDERS = ("vercel", "openrouter", "kilo", "opencode", "nous", "requesty", "deepinfra", "novita")
PROVIDER_LABELS = {
    "vercel": "Vercel AI Gateway",
    "openrouter": "OpenRouter",
    "kilo": "Kilo Code",
    "opencode": "OpenCode Zen",
    "nous": "Nous Portal",
    "requesty": "Requesty",
    "deepinfra": "DeepInfra",
    "novita": "Novita AI",
}
PROVIDER_ENDPOINTS = {
    "vercel": "https://ai-gateway.vercel.sh/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "kilo": "https://ai-gateway.kilo.ai/api/v1/models",
    "opencode": "https://opencode.ai/zen/v1/models",
    "nous": "https://inference-api.nousresearch.com/v1/models",
    "requesty": "https://router.requesty.ai/v1/models",
    "deepinfra": "https://api.deepinfra.com/v1/openai/models",
    "novita": "https://api.novita.ai/openai/v1/models",
}

# Алиасы «ключ группы шлюзов → slug модели главной доски» (change
# offers-board-modes-gateways, D3): явный курируемый список поверх прямого
# совпадения group_key == slug. Автоматическое сходство имён не используется:
# запись добавляется только когда имя и провайдер группы однозначно указывают
# на модель доски. Словарь обязан быть инъективным (две группы не ведут в
# один slug) — это пинит тест в test_offers.py.
BOARD_ALIASES = {
    "claude-haiku-4-5": "claude-4-5-haiku",
    "mistral-5-flash": "mistral-5-0-flash",
    "mistral-5-nano": "mistral-5-0-nano",
    "amazon-ergo-1-0": "amazon-ergo",
    "hy4": "tencent-hy4",
    "hy4-flash": "tencent-hy4-flash",
    "beam": "reflection-beam",
}

# Псевдо-записи самих роутеров (бесплатный/авто-роутер шлюза): не модели,
# групп не порождают ни в одном режиме (D4). Сид — по аудиту живого
# снапшота; прочие авто-роутеры с отрицательной ценой отсекаются раньше,
# валидацией цен в парсерах.
PSEUDO_ROUTER_RECORDS = frozenset({
    ("openrouter", "openrouter/free"),
    ("kilo", "kilo-auto/free"),
    ("kilo", "openrouter/free"),
})

# Минимальный процент скидки/снижения, с которого запись считается предложением.
# Эпсилон — чтобы ровно 10% не терялось из-за float-представления.
OFFER_DISCOUNT_MIN = 10.0
_EPS = 1e-9
_WEEK = timedelta(days=7)


def _per_1m(value, *, per_token: bool) -> float | None:
    """Цена источника → USD/1M; нечисло/отрицательное/не конечное — None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str):
        try:
            num = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    if not math.isfinite(num) or num < 0:
        return None
    return num * 1_000_000 if per_token else num


def blended_from_prices(input_price: float, output_price: float,
                        cache_read: float | None) -> float:
    """Blended $/1M по пропорции 7:2:1; нет цены кэша — кэш по цене входа."""
    cache = input_price if cache_read is None else cache_read
    w_cache, w_in, w_out = PRICE_BLEND_WEIGHTS
    return (w_cache * cache + w_in * input_price + w_out * output_price) / (
        w_cache + w_in + w_out
    )


def record_blended(record: dict) -> float:
    return blended_from_prices(
        record["input"], record["output"], record.get("cache_read")
    )


def record_list_blended(record: dict) -> float | None:
    """Blended от list-цен источника (если отданы), иначе None."""
    list_input = record.get("list_input")
    list_output = record.get("list_output")
    if list_input is None or list_output is None:
        return None
    return blended_from_prices(list_input, list_output, record.get("list_cache_read"))


def _record(model_id, name, input_price, output_price, cache_read,
            list_input=None, list_output=None, list_cache_read=None, url=None):
    if input_price is None or output_price is None:
        return None
    return {
        "id": str(model_id),
        "name": str(name or model_id),
        "input": input_price,
        "output": output_price,
        "cache_read": cache_read,
        "list_input": list_input,
        "list_output": list_output,
        "list_cache_read": list_cache_read,
        "url": url,
    }


def _is_text_output(modalities) -> bool:
    return "text" in (modalities or [])


def parse_vercel(data) -> list[dict]:
    """Каталог Vercel AI Gateway: `type == language`, цены за токен строками.

    Отдельные `-batch`/`-fast` id — тиры, не базовый доступ: отбрасываются;
    вложенные `fast`/`regional` в `pricing` игнорируются (читаются верхние ключи).
    """
    records = []
    if not isinstance(data, list):
        return records
    for m in data:
        if not isinstance(m, dict) or m.get("type") != "language":
            continue
        model_id = m.get("id")
        if not isinstance(model_id, str) or model_id.endswith(("-batch", "-fast")):
            continue
        pricing = m.get("pricing") or {}
        rec = _record(
            model_id,
            m.get("name"),
            _per_1m(pricing.get("input"), per_token=True),
            _per_1m(pricing.get("output"), per_token=True),
            _per_1m(pricing.get("input_cache_read"), per_token=True),
            url=f"https://vercel.com/ai-gateway/models/{model_id}",
        )
        if rec is not None:
            records.append(rec)
    return records


def _parse_openai_catalog(data, *, url_template=None, with_original=False):
    """Каталоги OpenRouter-формы (OpenRouter, Kilo Code, Nous Portal):
    `architecture.output_modalities`, `pricing.prompt/completion/input_cache_read`
    за токен строками. `overrides` цен намеренно не читаются."""
    records = []
    if not isinstance(data, list):
        return records
    known_ids = {m.get("id") for m in data
                 if isinstance(m, dict) and isinstance(m.get("id"), str)}
    for m in data:
        if not isinstance(m, dict):
            continue
        architecture = m.get("architecture") or {}
        if not _is_text_output(architecture.get("output_modalities")):
            continue
        model_id = m.get("id")
        if not isinstance(model_id, str):
            continue
        # Batch-варианты — тарифный тир, не базовая модель. Fast-вариация
        # отсекается только когда базовая модель есть в том же каталоге
        # (модели с собственным именем …-fast без базы — настоящие модели).
        if model_id.endswith((":batch", "-batch")):
            continue
        if (model_id.endswith(":fast") or model_id.endswith("-fast")) \
                and model_id[:-len("-fast")] in known_ids:
            continue
        pricing = m.get("pricing") or {}
        list_input = list_output = list_cache = None
        if with_original and isinstance(pricing.get("original"), dict):
            original = pricing["original"]
            list_input = _per_1m(original.get("prompt"), per_token=True)
            list_output = _per_1m(original.get("completion"), per_token=True)
            list_cache = _per_1m(original.get("input_cache_read"), per_token=True)
        url = url_template.format(id=model_id) if url_template else None
        rec = _record(
            model_id,
            m.get("name"),
            _per_1m(pricing.get("prompt"), per_token=True),
            _per_1m(pricing.get("completion"), per_token=True),
            _per_1m(pricing.get("input_cache_read"), per_token=True),
            list_input=list_input,
            list_output=list_output,
            list_cache_read=list_cache,
            url=url,
        )
        if rec is not None:
            records.append(rec)
    return records


def parse_openrouter(data) -> list[dict]:
    return _parse_openai_catalog(data, url_template="https://openrouter.ai/{id}")


def parse_kilo(data) -> list[dict]:
    # Записи auto-роутеров Kilo отдают prompt "-1" — _per_1m их отсекает как невалидные.
    return _parse_openai_catalog(data)


def parse_nous(data) -> list[dict]:
    return _parse_openai_catalog(data, with_original=True)


def parse_opencode(data) -> list[dict]:
    """Каталог OpenCode Zen: `cost.text.*.price` уже в USD/1M (числа, не строки);
    текстовый выход — `modalities.output == ["text"]` (отсекает decision и прочие)."""
    records = []
    if not isinstance(data, list):
        return records
    for m in data:
        if not isinstance(m, dict):
            continue
        modalities = m.get("modalities") or {}
        if not _is_text_output(modalities.get("output")):
            continue
        model_id = m.get("id")
        if not isinstance(model_id, str):
            continue
        text_cost = (m.get("cost") or {}).get("text") or {}
        input_block = text_cost.get("input") or {}
        output_block = text_cost.get("output") or {}
        cache_block = input_block.get("cache") or {}
        rec = _record(
            model_id,
            m.get("name"),
            _per_1m(input_block.get("price"), per_token=False),
            _per_1m(output_block.get("price"), per_token=False),
            _per_1m(cache_block.get("read"), per_token=False),
        )
        if rec is not None:
            records.append(rec)
    return records


def _requesty_base_id(model_id: str) -> str:
    """Базовый id Requesty без регионального суффикса `@us-east-1` и т. п."""
    return re.sub(r"@[^/]+$", "", model_id)


def parse_requesty(data) -> list[dict]:
    """Каталог Requesty: публичный, без ключа; цены за токен в тирах
    `pricing` (берётся тир с наименьшим порогом) или верхнеуровневыми
    полями. Одна модель повторяется у разных апстримов и в региональных
    вариантах — на группу остаётся самый дешёвый вариант с базовым id
    без региона. Текстовый выход — `api == "chat"` и
    `supports_output_text is True`."""
    records_by_key: dict[str, dict] = {}
    if not isinstance(data, list):
        return []
    known_bases = {
        _requesty_base_id(m["id"]) for m in data
        if isinstance(m, dict) and isinstance(m.get("id"), str)
    }
    for m in data:
        if not isinstance(m, dict):
            continue
        if m.get("api") != "chat" or m.get("supports_output_text") is not True:
            continue
        model_id = m.get("id")
        if not isinstance(model_id, str):
            continue
        base_id = _requesty_base_id(model_id)
        if base_id.endswith((":batch", "-batch")):
            continue
        is_fast = base_id.endswith((":fast", "-fast"))
        if is_fast:
            stem = base_id[:-len("-fast")] if base_id.endswith("-fast") \
                else base_id[:-len(":fast")]
            if stem in known_bases:
                continue
        tiers = m.get("pricing") if isinstance(m.get("pricing"), list) else []
        tier = None
        dict_tiers = [t for t in tiers if isinstance(t, dict)]
        if dict_tiers:
            tier = min(dict_tiers,
                       key=lambda t: t.get("prompt_tokens_threshold") or 0)
        src = tier or m
        rec = _record(
            base_id,
            m.get("model_canonical_name") or base_id,
            _per_1m(src.get("input_price"), per_token=True),
            _per_1m(src.get("output_price"), per_token=True),
            _per_1m(src.get("cached_price"), per_token=True),
        )
        if rec is None:
            continue
        key = group_key(base_id)
        prev = records_by_key.get(key)
        if prev is None or record_blended(rec) < record_blended(prev):
            records_by_key[key] = rec
    return list(records_by_key.values())


def parse_deepinfra(data) -> list[dict]:
    """Каталог DeepInfra: публичный; цены — `metadata.pricing` уже в
    USD/1M (НЕ умножать); текстовые чат-модели помечены тегом `chat`
    в `metadata.tags` (эмбеддинги/TTS/картинки тега не имеют)."""
    records = []
    if not isinstance(data, list):
        return records
    for m in data:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str):
            continue
        metadata = m.get("metadata") or {}
        if "chat" not in (metadata.get("tags") or []):
            continue
        pricing = metadata.get("pricing") or {}
        rec = _record(
            m["id"],
            m["id"].rsplit("/", 1)[-1],
            _per_1m(pricing.get("input_tokens"), per_token=False),
            _per_1m(pricing.get("output_tokens"), per_token=False),
            _per_1m(pricing.get("cache_read_tokens"), per_token=False),
        )
        if rec is not None:
            records.append(rec)
    return records


def parse_novita(data) -> list[dict]:
    """Каталог Novita AI: публичный; цены уже в USD/1M
    (`pricing.*.price_per_m_decimal`), `origin_*` — list-цена источника
    (скидка видна напрямую). Текстовый выход — `output_modalities`
    содержит text; записи без prompt-цены отсекаются как невалидные."""
    records = []
    if not isinstance(data, list):
        return records
    known_ids = {m.get("id") for m in data
                 if isinstance(m, dict) and isinstance(m.get("id"), str)}

    def dec(block, key):
        return _per_1m((block or {}).get(key), per_token=False)

    for m in data:
        if not isinstance(m, dict):
            continue
        if not _is_text_output(m.get("output_modalities")):
            continue
        model_id = m.get("id")
        if not isinstance(model_id, str):
            continue
        if model_id.endswith((":batch", "-batch")):
            continue
        if model_id.endswith((":fast", "-fast")):
            stem = model_id[:-len("-fast")] if model_id.endswith("-fast") \
                else model_id[:-len(":fast")]
            if stem in known_ids:
                continue
        pricing = m.get("pricing") or {}
        prompt = pricing.get("prompt") or {}
        completion = pricing.get("completion") or {}
        cache = pricing.get("input_cache_read") or {}
        rec = _record(
            model_id,
            m.get("display_name") or m.get("title"),
            dec(prompt, "price_per_m_decimal"),
            dec(completion, "price_per_m_decimal"),
            dec(cache, "price_per_m_decimal"),
            list_input=dec(prompt, "origin_price_per_m_decimal"),
            list_output=dec(completion, "origin_price_per_m_decimal"),
            list_cache_read=dec(cache, "origin_price_per_m_decimal"),
        )
        if rec is not None:
            records.append(rec)
    return records


PARSERS = {
    "vercel": parse_vercel,
    "openrouter": parse_openrouter,
    "kilo": parse_kilo,
    "opencode": parse_opencode,
    "nous": parse_nous,
    "requesty": parse_requesty,
    "deepinfra": parse_deepinfra,
    "novita": parse_novita,
}


def group_key(model_id: str) -> str:
    """Ключ группировки одной модели по шлюзам: id после последнего `/`,
    бесплатный суффикс срезан, регистр и разделители унифицированы."""
    tail = str(model_id).rsplit("/", 1)[-1]
    if tail.endswith(":free"):
        tail = tail[:-len(":free")]
    elif tail.endswith("-free"):
        tail = tail[:-len("-free")]
    tail = re.sub(r"[^a-z0-9]+", "-", tail.lower()).strip("-")
    return tail


def _parse_dt(value) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _block_models(block) -> list:
    if isinstance(block, dict):
        models = block.get("models")
        return models if isinstance(models, list) else []
    return block if isinstance(block, list) else []


def _provider_blended_map(providers: dict) -> dict[tuple[str, str], float]:
    """(ключ группы, шлюз) → blended по снимку; битые записи пропускаются."""
    result = {}
    for provider_key, block in (providers or {}).items():
        for record in _block_models(block):
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                continue
            try:
                result[(group_key(record["id"]), provider_key)] = record_blended(record)
            except (KeyError, TypeError):
                continue
    return result


def _weekly_entry(history: list, now: datetime) -> dict | None:
    """Ближайшая строка истории не младше 7 дней от `now` (или None)."""
    cutoff = now - _WEEK
    best = None
    best_dt = None
    for entry in history or []:
        if not isinstance(entry, dict):
            continue
        fetched = _parse_dt(entry.get("fetched_at"))
        if fetched is None or fetched > cutoff:
            continue
        if best_dt is None or fetched > best_dt:
            best, best_dt = entry, fetched
    return best


# Приоритет источника подписи группы: человекочитаемые имена Vercel/OpenRouter
# не зависят от того, кто сейчас дешевле (цена и ссылка остаются от лучшего).
NAME_PRIORITY = (
    "vercel", "openrouter", "novita", "kilo", "opencode", "nous",
    "requesty", "deepinfra",
)
# «Qwen: Qwen4 Max» → «Qwen4 Max»: убираем дублирующий префикс бренда
# у Kilo/OpenRouter/Nous, не трогая «Google: Gemma ...» (бренд ≠ модель).
_BRAND_PREFIX_RE = re.compile(r"^([A-Za-z0-9.]+):\s+(?=\1)", re.I)


def clean_model_name(name: str) -> str:
    """Каноническое написание подписи: без повтора бренда после двоеточия."""
    return _BRAND_PREFIX_RE.sub("", str(name or "").strip())


def canonical_name(by_provider: dict) -> str:
    """Имя группы по приоритету NAME_PRIORITY, с фолбэком на лучшего по цене."""
    for pkey in NAME_PRIORITY:
        entry = by_provider.get(pkey)
        if isinstance(entry, dict) and entry.get("name"):
            return clean_model_name(entry["name"])
    fallback = min(by_provider.values(), key=lambda e: e["blended"])
    return clean_model_name(fallback.get("name") or fallback.get("id"))


def build_groups(snapshot, history=None, now: datetime | None = None) -> list[dict]:
    """Строки страницы из снапшота: группировка, blended, бейджи предложений."""
    if not isinstance(snapshot, dict):
        return []
    now = now or datetime.now(timezone.utc)
    providers = snapshot.get("providers") or {}

    weekly = _weekly_entry(history or [], now)
    weekly_blended = _provider_blended_map(weekly.get("providers") or {}) if weekly else {}
    weekly_keys = {key for (key, _provider) in weekly_blended}

    groups: dict[str, dict[str, dict]] = {}
    ordered = [p for p in PROVIDERS if p in providers]
    ordered += sorted(p for p in providers if p not in PROVIDERS)
    for provider_key in ordered:
        for record in _block_models(providers.get(provider_key)):
            if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                continue
            if (provider_key, record["id"]) in PSEUDO_ROUTER_RECORDS:
                continue
            try:
                blended = record_blended(record)
            except (KeyError, TypeError):
                continue
            entry = {
                "provider": provider_key,
                "id": record["id"],
                "name": record.get("name") or record["id"],
                "url": record.get("url"),
                "input": record.get("input"),
                "output": record.get("output"),
                "cache_read": record.get("cache_read"),
                "blended": blended,
                "list_blended": record_list_blended(record),
            }
            groups.setdefault(group_key(record["id"]), {})[provider_key] = entry

    rows = []
    for key, by_provider in groups.items():
        best = min(by_provider.values(), key=lambda e: e["blended"])
        discount = None
        if best["list_blended"] and best["list_blended"] > 0:
            discount = (1.0 - best["blended"] / best["list_blended"]) * 100.0
        drop = None
        previous = weekly_blended.get((key, best["provider"]))
        if previous and previous > 0:
            drop = (previous - best["blended"]) / previous * 100.0
        is_free = best["blended"] == 0
        is_offer = (
            is_free
            or (discount is not None and discount >= OFFER_DISCOUNT_MIN - _EPS)
            or (drop is not None and drop >= OFFER_DISCOUNT_MIN - _EPS)
        )
        rows.append({
            "key": key,
            # Подпись — каноническая (не плавает за лучшей ценой); цена,
            # best_provider и url по-прежнему от лучшего по каталогу.
            "name": canonical_name(by_provider),
            "id": best["id"],
            "url": best["url"],
            "best_provider": best["provider"],
            "best_blended": best["blended"],
            "best_input": best["input"],
            "best_output": best["output"],
            "best_cache_read": best["cache_read"],
            "paid_blended": min(
                (e["blended"] for e in by_provider.values() if e["blended"] > 0),
                default=None,
            ),
            "is_free": is_free,
            "discount_pct": discount if (discount is not None and discount > 0) else None,
            "drop_pct": drop if (drop is not None and drop > 0) else None,
            "is_offer": is_offer,
            "is_new": weekly is not None and key not in weekly_keys,
            "providers": by_provider,
        })
    rows.sort(key=lambda r: (r["best_blended"], str(r["name"]).lower()))
    return rows


def board_slug_for_key(key: str, board_slugs) -> str | None:
    """Slug доски для ключа группы: алиас, иначе прямое совпадение, иначе None."""
    alias = BOARD_ALIASES.get(key)
    if alias is not None:
        return alias if alias in board_slugs else None
    return key if key in board_slugs else None


def annotate_board(rows: list[dict], board_by_slug: dict) -> list[dict]:
    """Проставить каждой группе её модель доски (или None).

    `board_by_slug`: slug → {"personal": float|None, "rank": int|None,
    "price": float|None} — проекция пула доски от вызывающей стороны
    (сервер), модуль остаётся чистым от серверного индекса.
    """
    slugs = set(board_by_slug)
    for row in rows:
        slug = board_slug_for_key(row["key"], slugs)
        row["board_slug"] = slug
        info = board_by_slug.get(slug) if slug else None
        row["board_personal"] = info.get("personal") if info else None
        row["board_rank"] = info.get("rank") if info else None
        row["board_price"] = info.get("price") if info else None
    return rows


def effective_best(row: dict, fees: dict) -> tuple[dict, float]:
    """Лучший маршрут с комиссией пополнения: (запись, эффективная blended).

    Комиссия — процент наценки к покупке кредитов (`fee_pct` реестра
    шлюзов); провайдер без заданной комиссии считается без наценки.
    """
    def effective(entry):
        fee = fees.get(entry["provider"]) or 0.0
        return entry["blended"] * (1.0 + float(fee) / 100.0)

    best = min(row["providers"].values(), key=effective)
    return best, effective(best)


def load_snapshot(path=None) -> dict | None:
    """Снапшот предложений или None (файла нет / битый JSON)."""
    try:
        data = json.loads(Path(path or SNAPSHOT_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def load_history(path=None) -> list[dict]:
    """Строки append-only истории (битые строки пропускаются)."""
    try:
        lines = Path(path or HISTORY_PATH).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    entries = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def load_subscription_offers(path=None) -> list[dict]:
    try:
        data = json.loads(Path(path or SUBSCRIPTIONS_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def active_subscription_offers(entries, today: date | None = None) -> list[dict]:
    """Записи подписок, не просроченные на `today` (мусорные даты пропускаются)."""
    today = today or date.today()
    active = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        valid_until = entry.get("valid_until")
        if valid_until:
            try:
                until = date.fromisoformat(str(valid_until))
            except ValueError:
                continue
            if until < today:
                continue
        active.append(entry)
    return active


def load_gateway_registry(path=None) -> list[dict]:
    """Курируемый реестр шлюзов или [] (файла нет / битый JSON / не список).

    Синк этот файл не пишет (как и `load_subscription_offers`): записи —
    словари с key/label/url/class; не-словарные элементы отбрасываются.
    """
    try:
        data = json.loads(Path(path or GATEWAY_REGISTRY_PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [e for e in data if isinstance(e, dict)]


def gateway_fees(entries) -> dict:
    """key шлюза → fee_pct (только заданные числа; None/отсутствие — пропуск)."""
    fees = {}
    for entry in entries or []:
        fee = entry.get("fee_pct")
        if isinstance(fee, bool) or not isinstance(fee, (int, float)):
            continue
        if math.isfinite(float(fee)):
            fees[entry.get("key")] = float(fee)
    return fees
