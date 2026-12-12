#!/usr/bin/env python3
"""
record_verdict.py — единственная точка записи вердиктов в журнал.

LEGACY V1 (change benchmark-v2-personal-index, design §8): ручной контур
вердиктов — кандидат на удаление после фазы 2 замены внешним рейтингом AA.

Хранилище — `data/matchups/journal.jsonl`: одна строка = одно событие.
Запись — append под межпроцессным lock (см. elo.journal_lock), чтение/
проверка — `python tools/elo.py --check`.

Использование:
    # Вердикт с явными реальными id моделей:
    python tools/record_verdict.py --task T-001 \
        --model-a devin-swe-1-7-max --model-b opencode-mimo-v2-5-free \
        --winner b

    # Матч задним числом (date — YYYY-MM-DD; по умолчанию — сегодня):
    python tools/record_verdict.py --task T-001 \
        --model-a devin-swe-1-7-max --model-b opencode-mimo-v2-5-free \
        --winner b --date 2026-09-04

    # Аннулировать ошибочный вердикт: в журнал дозаписывается
    # tombstone-событие, исходная строка не удаляется:
    python tools/record_verdict.py --void T-001/001 --reason "ошибка записи"

    # Без регенерации index.json (для пакетной записи):
    python tools/record_verdict.py --task T-001 \
        --model-a devin-swe-1-7-max --model-b opencode-mimo-v2-5-free \
        --winner b --no-index

Зависимости: только stdlib + elo.py.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent))

from elo import record_verdict, void_matchup, REPO_ROOT


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Запись вердиктов в журнал data/matchups/journal.jsonl "
            "(append; проверка — python tools/elo.py --check)"
        )
    )
    parser.add_argument("--task", help="ID задачи вида T-NNN")
    parser.add_argument("--model-a", dest="model_a",
                        help="Модель A: реальный id из models.yaml")
    parser.add_argument("--model-b", dest="model_b",
                        help="Модель B: реальный id из models.yaml")
    parser.add_argument("--winner", choices=["a", "b", "draw"],
                        help="Победитель: a | b | draw")
    parser.add_argument("--date",
                        help="Дата вердикта YYYY-MM-DD (по умолчанию — сегодня)")
    parser.add_argument("--void", metavar="MATCHUP_ID",
                        help="Аннулировать вердикт <task>/<NNN> "
                             "(tombstone-событие в журнале)")
    parser.add_argument("--reason", default="", help="Причина аннулирования")
    parser.add_argument("--no-index", action="store_true",
                        help="Не перегенерировать index.json")
    args = parser.parse_args()

    try:
        if args.void:
            result = void_matchup(args.void, args.reason)
            print(f"✓ Вердикт {args.void} аннулирован: "
                  f"tombstone-событие {result['matchup_id']} → {result['path']}")
            return 0

        if not args.task:
            parser.error("--task обязателен для записи вердикта")
        if not args.model_a or not args.model_b:
            parser.error("--model-a и --model-b обязательны для записи вердикта")
        if not args.winner:
            parser.error("--winner обязателен для записи вердикта")

        result = record_verdict(
            task=args.task,
            model_a=args.model_a,
            model_b=args.model_b,
            winner=args.winner,
            verdict_date=args.date,
            regenerate_index=not args.no_index,
        )
        v = result["verdict"]
        print(f"✓ Вердикт записан: {result['matchup_id']} → {result['path']}")
        print(f"  seq={v['seq']}  recorded_at={v['recorded_at']}")
        for side, mid in (("A", v["model_a_id"]), ("B", v["model_b_id"])):
            snap = v["elo"][mid]
            print(f"  {side}: {mid}  ELO {snap['before']} → {snap['after']} "
                  f"({snap['delta']:+d})")
        return 0
    except ValueError as e:
        print(f"Ошибка: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
