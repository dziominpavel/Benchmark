#!/usr/bin/env python3
"""Ежедневная синхронизация предложений шлюзов-агрегаторов моделей.

Публичные JSON-каталоги пяти шлюзов → `data/external/offers_snapshot.json`
и append-only `data/external/offers_history.jsonl` (capability provider-offers).
Сбой одного шлюза не затирает его прошлый блок; блок с нулём записей после
парсинга считается сбоем; если не обновился ни один шлюз — код выхода 1.
"""
import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import provider_offers  # noqa: E402

USER_AGENT = "BenchmarkOffersSync/1.0"


def fetch_json(url: str, timeout: float = 40.0):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", errors="ignore"))


def _real_fetch(timeout: float):
    def fetch(provider_key: str, url: str):
        return fetch_json(url, timeout)
    return fetch


def _payload_data(payload) -> list:
    if isinstance(payload, dict) and isinstance(payload.get("data"), list):
        return payload["data"]
    if isinstance(payload, list):
        return payload
    raise ValueError("неожиданная форма каталога: нет списка data")


def _providers_data(blocks: dict) -> dict:
    """Только модели по шлюзам (без fetched_at) — база сравнения неизменности."""
    data = {}
    for key, block in (blocks or {}).items():
        models = block.get("models") if isinstance(block, dict) else block
        data[key] = models if isinstance(models, list) else []
    return data


def sync(*, fetch_fn=None, providers=None, snapshot_path=None,
         history_path=None, skip_if_unchanged: bool = False,
         now: datetime | None = None, timeout: float = 40.0) -> int:
    """Один проход синхронизации. Возвращает код выхода (0 — ок, 1 — всё упало)."""
    fetch_fn = fetch_fn or _real_fetch(timeout)
    now = now or datetime.now(timezone.utc)
    now_iso = now.isoformat()
    requested = list(providers or provider_offers.PROVIDERS)

    previous = provider_offers.load_snapshot(snapshot_path)
    previous_blocks = (previous or {}).get("providers") or {}

    # Шлюзы вне этого запуска сохраняются как есть.
    blocks = {k: v for k, v in previous_blocks.items() if k not in requested}
    updated = False
    for provider_key in requested:
        url = provider_offers.PROVIDER_ENDPOINTS[provider_key]
        try:
            payload = fetch_fn(provider_key, url)
            records = provider_offers.PARSERS[provider_key](_payload_data(payload))
            if not records:
                raise ValueError("пустой каталог после парсинга")
        except Exception as exc:  # noqa: BLE001 — сбой шлюза не должен ронять синк
            print(f"WARNING {provider_key}: синхронизация не удалась ({exc})",
                  file=sys.stderr)
            if provider_key in previous_blocks:
                blocks[provider_key] = previous_blocks[provider_key]
            continue
        blocks[provider_key] = {"fetched_at": now_iso, "models": records}
        updated = True

    if not updated:
        print("ERROR: ни один шлюз не обновился — снапшот не записан",
              file=sys.stderr)
        return 1

    new_data = _providers_data(blocks)
    if skip_if_unchanged and new_data == _providers_data(previous_blocks):
        return 0

    snap_path = Path(snapshot_path or provider_offers.SNAPSHOT_PATH)
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {"fetched_at": now_iso, "providers": blocks}
    snap_path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )

    hist_path = Path(history_path or provider_offers.HISTORY_PATH)
    history = provider_offers.load_history(hist_path)
    last_data = _providers_data(history[-1].get("providers")) if history else None
    if new_data != last_data:
        hist_path.parent.mkdir(parents=True, exist_ok=True)
        entry = {
            "fetched_at": now_iso,
            "providers": {k: {"models": v} for k, v in new_data.items()},
        }
        with hist_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Синхронизация каталогов шлюзов предложений моделей")
    parser.add_argument("--skip-if-unchanged", action="store_true",
                        help="не перезаписывать снапшот, если данные не изменились")
    parser.add_argument("--providers",
                        help="запятая: подмножество шлюзов (по умолчанию все из PROVIDERS)")
    parser.add_argument("--timeout", type=float, default=40.0)
    args = parser.parse_args(argv)
    providers = None
    if args.providers:
        providers = [p.strip() for p in args.providers.split(",") if p.strip()]
        bad = [p for p in providers if p not in provider_offers.PROVIDERS]
        if bad:
            parser.error(f"неизвестные шлюзы: {', '.join(bad)}")
    code = sync(providers=providers,
                skip_if_unchanged=args.skip_if_unchanged,
                timeout=args.timeout)
    if code == 0:
        snapshot = provider_offers.load_snapshot() or {}
        counts = {
            key: len(block.get("models", []))
            for key, block in (snapshot.get("providers") or {}).items()
        }
        print("Синк предложений завершён:", counts)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
