# Benchmark

Личный автоматический рейтинг LLM-моделей (V2) под стек владельца.
Главный результат — **Итоговый балл** (0–100) на модель и его разбивка по
категориям; основа — публичные оценки Artificial Analysis (AA) и Arena WebDev.

Ручного прогона, судей и попарных вердиктов в V2 нет: данные обновляются
автоматически ежедневными workflow. Исторический контур V1 сохранён в git
под тегом `elo-v1-final`, его журнал вердиктов кодом не читается.

## Как устроено

- **Источник оценок** — `data/external/aa_snapshot.json` (индекс AA и
  подоценки каждой модели), `data/external/arena_webdev_snapshot.json`
  (Elo Arena WebDev) и их истории `*.jsonl`. Снапшоты и карта соответствий
  `arena_webdev_map.yaml` обновляются workflow `.github/workflows/sync-external.yml`
  (`tools/sync_aa.py`, `tools/sync_arena.py`, `tools/external_rating.py`).
- **Цены и шлюзы** — `data/external/offers_snapshot.json` и
  `data/external/gateway_registry.json`, обновляются workflow `sync-offers.yml`
  (`tools/sync_offers.py`, `tools/provider_offers.py`).
- **Реестр и кэш** — `data/models.yaml` (модели, которые ведёт sync) и
  `data/index.json` (производный кэш для консоли и зеркала).
- **Движок индекса** — `tools/elo.py` (имя историческое): пересобирает
  `data/index.json` из снапшотов AA/Arena и реестра; `--check` проверяет
  актуальность без записи.
- **Консоль** — `tools/server.py`: локальный веб-сервер с доской, страницей
  модели, сравнением, методикой, ценами и разделами «Провайдеры».
- **Зеркало** — `tools/export_web.py`: статический слепок консоли
  (read-only, относительные ссылки), который и публикуется на витрине.

## Страницы консоли

| Маршрут | Что показывает |
|---------|----------------|
| `/` | Доска: место, модель, Итоговый балл и категории стека |
| `/model/<id>` | Состав Итогового балла: вклад каждого бенчмарка и категории |
| `/compare` | Сравнение моделей |
| `/methodology` | Веса и методика расчёта |
| `/offers`, `/providers`, `/routers` | Цены предложений, шлюзы и пополнение |
| `/changelog` | История релизов |

## Запуск

Зависимости описаны в `pyproject.toml`, окружение — `.venv`, создаётся
через `uv sync` (требуется [uv](https://docs.astral.sh/uv/)). Далее команды
запускаются через `uv run` (сам активирует `.venv`) или напрямую
`.venv\Scripts\python.exe`.

```bash
# Веб-сервер (по умолчанию http://localhost:5000; при занятом порте — следующий свободный)
uv run python tools/server.py
# Windows: start.bat (создаст .venv при первом запуске и откроет браузер), stop.bat — остановка

# Пересобрать индекс / проверить его актуальность
uv run python tools/elo.py
uv run python tools/elo.py --check

# Статический слепок консоли для витрины (каталог вывода должен быть пуст)
uv run python tools/export_web.py --out <каталог>
```

## Проверки

```bash
uv run python tools/test_external.py      # расчёт балла, снапшот, история, заморозка, дайджест
uv run python tools/test_data_cache.py    # консоль и мемо-слой
uv run python tools/test_export.py        # статическое зеркало
uv run python tools/test_offers.py        # цены и шлюзы
uv run python tools/test_perf.py          # нагрузочные бюджеты (BENCH_PERF_FACTOR=1 — строгий замер)
uv run python scripts/check-version.py    # сверка версии и changelog
openspec validate --all                    # валидация спек и изменений
```

## Структура

```
Benchmark/
├── AGENTS.md              # Инструкции для агента: проверки, git, версии и changelog
├── README.md              # Этот файл
├── CHANGELOG.md           # Пользовательская сводка и инженерные детали релизов
├── start.bat / stop.bat   # Запуск и остановка сервера в Windows
│
├── data/
│   ├── models.yaml        # Реестр моделей AA
│   ├── index.json         # Кэш Итогового балла (генерируется tools/elo.py)
│   ├── external/          # Снапшоты и истории AA, Arena, предложений; реестр шлюзов
│   ├── answers/           # Архив ответов V1 (кодом не читается)
│   ├── matchups/          # Архив вердиктов V1 (кодом не читается)
│   └── logs/              # server.log, server.pid
│
├── docs/                  # Обзор, гайд, справочник, математика индекса, правила версий
├── scripts/               # check-version.py, release_notes.py, sync_skill_commands.py
├── tools/                 # Сервер, экспорт, движок индекса, синк и тесты
├── .github/workflows/     # ci.yml, sync-external.yml, sync-offers.yml, github-release.yml
└── openspec/
    ├── config.yaml        # Контекст и правила OpenSpec
    ├── specs/             # Нормативные спеки по факту кода
    └── changes/           # Активные изменения и архив принятых
```

## Разработка через OpenSpec

Скиллы OpenSpec ставятся в `.agents/skills/` через `openspec update` и
доступны агентам в OpenCode, Hermes, Devin и других средах. Для `/`-команд
в OpenCode есть генератор обёрток из того же источника:

```bash
uv run python scripts/sync_skill_commands.py           # после openspec update
uv run python scripts/sync_skill_commands.py --check   # проверить синхронность
uv run python scripts/sync_skill_commands.py --global  # команды для всех проектов
```

## Документация

- [docs/app-overview.md](docs/app-overview.md) — обзор приложения (тезисно)
- [docs/app-guide.md](docs/app-guide.md) — подробное руководство
- [docs/app-reference.md](docs/app-reference.md) — справочник
- [docs/personal-index.md](docs/personal-index.md) — математика Итогового балла
- [docs/versioning.md](docs/versioning.md) — версии и changelog
- [openspec/specs/](openspec/specs/) — нормативные спеки
- [AGENTS.md](AGENTS.md) — инструкции для агента
