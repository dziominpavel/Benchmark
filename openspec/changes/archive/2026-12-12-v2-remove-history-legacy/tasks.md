# Tasks

## 1. Консоль: роуты истории и вердиктов

- [x] 1.1 В `tools/server.py` удалить роуты `/history`, `/history/results`, `/export/history.csv`, `/export/history.json`, `/verdict`, `/verdict/void`, `/answer_flags`, `/task/<task_id>` (GET) и `/task/<task_id>/md`; удалить `HISTORY_TEMPLATE`, `TASK_TEMPLATE` и их компиляции. Проверка: `grep '@app.route' tools/server.py` не находит удалённых роутов; smoke-тест на 404.
- [x] 1.2 Вычистить из `server.py` импорты, оставшиеся без использований после 1.1 (`record_verdict`, `void_matchup` для роутов, `load_answer_flags`, `save_answer_flags`, `get_answer_matrix`, хелперы ленты истории). Проверка: `uv run python -c "import server"` OK, grep по каждому имени — только определение/архивные вызовы.
- [x] 1.3 В `SETTINGS_TEMPLATE` и роуте `/settings`: удалить форму матрицы ответов (`flagsForm`, `flags-table`), карточку `recommendation-queue` с пагинацией и якорные ссылки на них; контекст роута перестаёт считать матрицу/очередь/покрытие. Проверка: `/settings` не содержит «Наличие ответов» и «Очередь рекомендаций»; плашки «Модели» и «Таски» работают (тесты настроек зелёные).
- [x] 1.4 В `tools/templates/shell.html` убрать ссылку «История» и ветку `history` в определении активного раздела. Проверка: главная не содержит `href="/history"`; 404-smoke на `/history`, `/history/results`, `/export/history.csv`, `/task/T-001`.

## 2. Зеркало и клиентский слой

- [x] 2.1 В `tools/export_web.py` удалить запись `/history` из PAGE_MAP, `_build_history` целиком (с `_HISTORY_ROW_RE`, `HISTORY_PAGE_SIZE`, `HISTORY_WARN_RECORDS`), где уместно — страницы задач и очереди (`queue_files`, цикл записи, task_ids в PAGE_MAP), запись `history/index.html` и предупреждение о пороге истории. Проверка: экспорт во временный `--out` не создаёт `history/`, `task/`, `settings/queue-*`.
- [x] 2.2 В `tools/static/js/mirror.js` удалить `initHistory` целиком (`HISTORY_PAGE_SIZE`, `paginationItems` и прочие только-историйные хелперы без оставшихся вызовов), вызов в инициаторе. Проверка: `node --check tools/static/js/mirror.js` OK; `grep initHistory` пуст.

## 3. Код записи, скиллы, документация

- [x] 3.1 Удалить файл `tools/record_verdict.py` (функции `elo.record_verdict`/`void_matchup` остаются в `elo.py`). Проверка: `grep -rn record_verdict tools/ --include=*.py` не находит CLI-вызовов вне `elo.py` и удалённого файла.
- [x] 3.2 Удалить скиллы `benchmark-run-a`, `benchmark-run-b`, `benchmark-judge`, `benchmark-batch-judge` в `.opencode/skills`, `.cursor/skills`, `.devin/skills`, `.dsh/skills` и файл `docs/judge-prompt.md`. Проверка: `ls` по копиям не находит каталогов; `grep -rn judge-prompt docs AGENTS.md` — только исторические упоминания вне кода.
- [x] 3.3 `docs/app-*.md`: раздел 11 актуализировать (шаг 4 готов, дальше только публикация шага 5); убрать упоминания роутов `/history` как живых. CHANGELOG: пункт в `[Unreleased]` (**Изменено**). Проверка: `python scripts/check-version.py` exit 0.

## 4. Тесты

- [x] 4.1 `test_data_cache.py`: удалить тесты истории (wave3 history *, live-search history *, wave4 task page/links, wave5 history title/chart-links про историю, history row grid *, history caption divider, verdict context/integration), убрать `/history` из smoke-списка, добавить проверки 404 на `/history`, `/history/results`, `/export/history.csv`, `/task/T-001`.
- [x] 4.2 `test_export.py`: удалить тесты истории слепка (voided, threshold warning), страниц задач и queue-страниц; состав сборки — без `history/`, `task/`, `settings/queue-*`.
- [x] 4.3 `test_perf.py`: удалить кейсы `/history` и `/history/results`; синтетический журнал и `elo.run_check` кейс сохранить. Проверка: все три набора зелёные.

## 5. Интеграционная проверка

- [x] 5.1 Полный набор: `test_external`, `test_data_cache`, `test_export`, `test_elo`, `test_analytics`, `test_trends`, `test_migrate_journal`, `test_pairing`, `test_perf` (BENCH_PERF_FACTOR=2) — все зелёные.
- [x] 5.2 Ручной экспорт зеркала во временный `--out`; хэши `data/index.json` и `data/external/aa_snapshot.json` до/после совпадают; `git status` показывает только файлы из proposal; данные (`data/matchups/journal.jsonl`) не изменены.
- [x] 5.3 `tools/elo.py --check` exit 0, `openspec validate --all` exit 0.

## Workflow follow-up

- После ревью и apply — архивировать change стандартным openspec-archive (синк delta: семь capability будут удалены из главных спек).
- Шаг 5 (публикация MVP V2: push, витрина) — отдельным изменением/действием владельца.
- Полная зачистка ELO-кода (`elo.py` replay, хелперы, журнал в данных) — за пределами фазы 2, при необходимости отдельным change.
