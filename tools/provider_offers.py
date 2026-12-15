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

PROVIDERS = ("vercel", "openrouter", "kilo", "opencode", "nous")
PROVIDER_LABELS = {
    "vercel": "Vercel AI Gateway",
    "openrouter": "OpenRouter",
    "kilo": "Kilo Code",
    "opencode": "OpenCode Zen",
    "nous": "Nous Portal",
}
PROVIDER_ENDPOINTS = {
    "vercel": "https://ai-gateway.vercel.sh/v1/models",
    "openrouter": "https://openrouter.ai/api/v1/models",
    "kilo": "https://ai-gateway.kilo.ai/api/v1/models",
    "opencode": "https://opencode.ai/zen/v1/models",
    "nous": "https://inference-api.nousresearch.com/v1/models",
}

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


PARSERS = {
    "vercel": parse_vercel,
    "openrouter": parse_openrouter,
    "kilo": parse_kilo,
    "opencode": parse_opencode,
    "nous": parse_nous,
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
            "name": best["name"],
            "id": best["id"],
            "url": best["url"],
            "best_provider": best["provider"],
            "best_blended": best["blended"],
            "best_input": best["input"],
            "best_output": best["output"],
            "best_cache_read": best["cache_read"],
            "is_free": is_free,
            "discount_pct": discount if (discount is not None and discount > 0) else None,
            "drop_pct": drop if (drop is not None and drop > 0) else None,
            "is_offer": is_offer,
            "is_new": weekly is not None and key not in weekly_keys,
            "providers": by_provider,
        })
    rows.sort(key=lambda r: (r["best_blended"], str(r["name"]).lower()))
    return rows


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
