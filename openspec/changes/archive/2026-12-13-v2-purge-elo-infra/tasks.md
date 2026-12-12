# Tasks

## 1. Генератор индекса без журнала

- [x] 1.1 В `tools/elo.py`: переписать `generate_index()` под схему v3 (только `version`, `updated`, `external_digest`, `models` без ELO-полей, `external`); `is_index_stale` без дайджеста журнала; `run_check` — только актуальность индекса; CLI-печать без счётчиков вердиктов. Проверка: `uv run python tools/elo.py` перегенерирует `data/index.json` без `elo_history`/`matchups_*`/`tasks`, `--check` exit 0.
- [x] 1.2 Удалить из `tools/elo.py` replay, журнал, запись вердиктов, покрытие/матрицу/флаги, настройки/таски и ELO-математику (список — design §2); почистить импорты и константы путей журнала/тасков. Проверка: `grep -n "journal\|matchup\|DEFAULT_ELO\|load_settings\|known_tasks" tools/elo.py` пуст (кроме исторических комментариев при наличии).
- [x] 1.3 В `tools/data_cache.py`: убрать `_JournalDigest` и дайджест журнала из `data_key()` и `control_file_paths()` (остаются models/lookups + external последним); в `tools/server.py` `ensure_index` перестаёт использовать `data_key()[0]`. Проверка: `python tools/test_data_cache.py` (часть про ключ) зелёная после правок группы 4.

## 2. Сервер без архивных функций и тасков

- [x] 2.1 В `tools/server.py` удалить архивные функции без вызовов (рекомендации, покрытие, матрица, прогресс, pair-scan, rematch, task-model-games, `valid_queue_page`) и их memo-обёртки; почистить импорты. Проверка: `uv run python -c "import server"` OK, grep по именам не находит определений.
- [x] 2.2 Настройки без тасков: удалить карточку «Таски» и якорь `#tasks` из `SETTINGS_TEMPLATE`, вычисления `tasks_list`/`active_tasks_count`/`known_tasks_count` из роута, POST-стаб `/settings`; удалить роуты `/add_task`, `/edit_task/<id>`, `/task/<id>/toggle`, `/task/<id>/current`, шаблоны ADD_TASK/EDIT_TASK и компиляции; удалить `tools/register_task.py`. Проверка: `/settings` без «Таски», адреса тасков — 404.
- [x] 2.3 В `tools/render_helpers.py` удалить ELO/история/аналитика-хелперы без вызовов (design §5), в `tools/export_web.py` убрать ключи `e`/`g` из острова моделей; удалить `tools/migrate_journal.py`. Проверка: grep по удалённым именам в `tools/*.py` (без тестов) пуст.

## 3. Данные

- [x] 3.1 Удалить `data/settings.yaml` и каталог `data/tasks/` из репозитория; перегенерировать `data/index.json` новым генератором. Проверка: `git status data/` показывает только эти удаления и `index.json`; журнал вердиктов на диске не тронут.

## 4. Тесты

- [x] 4.1 Удалить файлы `tools/test_elo.py`, `tools/test_pairing.py`, `tools/test_trends.py`, `tools/test_migrate_journal.py`, `tools/test_analytics.py`.
- [x] 4.2 `test_data_cache.py` и `test_export.py`: фикстуры без журнала/флагов/настроек тасков; переписать тесты ключа кэша и ELO-ассертов индекса под схему v3; остров без `e`/`g`.
- [x] 4.3 `test_perf.py`: сетап без синтетических вердиктов (реестр моделей), кейсы записи вердикта и журнала заменены замером `generate_index()`; бюджеты прежние. Проверка: `BENCH_PERF_FACTOR=2 uv run python tools/test_perf.py` зелёный.

## 5. Документация и интеграционная проверка

- [x] 5.1 `docs/app-*.md`: раздел 11 — фаза 2 завершена, остался шаг 5 (публикация); убрать журнал как источник индекса. `docs/personal-index.md` — при необходимости те же правки. CHANGELOG: пункт в `[Unreleased]` (**Изменено**).
- [x] 5.2 Полный оставшийся набор: `test_external`, `test_data_cache`, `test_export`, `test_perf` — зелёные; ручной экспорт зеркала не меняет хэши `data/index.json` и снапшота.
- [x] 5.3 `tools/elo.py --check` exit 0 (повторная генерация идемпотентна, кроме `updated`), `openspec validate --all` exit 0, `python scripts/check-version.py` exit 0.

## Workflow follow-up

- После ревью и apply — архивировать change стандартным openspec-archive (синк: `task-management` удаляется из главных спек).
- Шаг 5 (публикация MVP V2: push, витрина) — последней, по явной команде владельца.
