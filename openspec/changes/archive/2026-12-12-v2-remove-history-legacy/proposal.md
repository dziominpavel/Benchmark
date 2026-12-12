# Proposal: Удаление «Истории» и legacy-контура (V2 фаза 2, шаг 4)

## Why

После шагов 2–3 приложение V2 живёт на внешнем рейтинге AA, но
вкладка «История» (лента вердиктов), запись вердиктов из UI,
очередь рекомендаций и матрица ответов в настройках остаются как
полноценные ELO-экраны V1, а семь главных спек (`elo-engine`,
`matchup-management`, `pairing-algorithm`, `run-progress`,
`benchmark-workflow`, `answer-coverage`, `answer-management`)
нормативно описывают удалённый по смыслу ручной контур. Шаг 4
завершает переход: пользовательская поверхность и спецификации
старого контура уходят, данные остаются в git под тегом
`elo-v1-final`.

## What Changes

- Консоль: роуты `/history`, `/history/results` (фрагмент живого
  поиска), `/export/history.csv|json`, `/verdict`, `/verdict/void`
  и `/answer_flags` удаляются; `HISTORY_TEMPLATE` уходит. Переход
  по адресам отдаёт 404.
- Настройки: секция «Наличие ответов» (матрица флагов) и секция
  «Очередь рекомендаций» удаляются вместе с якорной навигацией к
  ним; страница настроек остаётся с секциями «Модели», «Таски»,
  «Справочники».
- Страница задачи `/task/<id>` (шапка с прогрессом и список
  вердиктов) удаляется вместе с роутом `/task/<id>/md`;
  добавление/редактирование/активация/текущая таска в настройках
  сохраняются.
- Шапка консоли: ссылка «История» убирается (остаются «Рейтинг» и
  «Настройки»).
- Зеркало: страница истории не собирается (PAGE_MAP, `_build_history`,
  предупреждение о пороге истории), клиентский интерактив истории
  (`initHistory`) удаляется; страниц очереди и задач в слепке больше нет.
- Спеки: семь capability уходят целиком (`retire_capabilities`),
  `data-storage` теряет требования о журнале, `leaderboard-ui`,
  `console-shell` и `static-mirror` подрезаны под оставшуюся
  поверхность (история, очередь, матрица, экспорт истории,
  автодополнение селектов).
- Код записи вердиктов: `tools/record_verdict.py` удаляется;
  скиллы `benchmark-run-a`, `benchmark-run-b`, `benchmark-judge`,
  `benchmark-batch-judge` удаляются во всех копиях (`.opencode`,
  `.cursor`, `.devin`, `.dsh`); `docs/judge-prompt.md` удаляется.
- Сознательное ограничение шага (вариант «интерфейс и спеки»):
  `tools/elo.py` (генератор `index.json`, включая replay журнала),
  журнал вердиктов, хелперы `render_helpers` и тесты
  `test_elo`/`test_pairing`/`test_trends`/`test_migrate_journal`/
  `test_analytics` остаются как архивная инфраструктура — индекс
  по-прежнему генерирует `elo.py`. Полная кодовая зачистка — вне
  этого change.
- Тесты поверхности истории/очереди/записи удаляются из
  `test_data_cache.py`, `test_export.py`, `test_perf.py`
  (кейсы истории), добавляются smoke-проверки 404.
- `docs/app-*.md`: раздел 11 актуализируется (шаг 4 готов; дальше
  только публикация шага 5); CHANGELOG — пункт в `[Unreleased]`.

## Capabilities

### Modified Capabilities

- `leaderboard-ui`: удаляются требования страницы истории, живого
  поиска истории, очереди рекомендаций, экспорта истории,
  страницы задачи и автодополнения селектов; «Страница настроек»,
  «Якорная навигация в настройках», «Ссылки экспорта на страницах»,
  фильтр и подпись модели подрезаны под оставшуюся поверхность.
- `console-shell`: верхняя навигация без «Истории»; мобильная
  оболочка с двумя разделами.
- `static-mirror`: состав зеркала без истории, задач и очереди;
  клиентский интерактив без истории; предупреждение о пороге
  истории снято.
- `data-storage`: удалены требования о формате и целостности
  журнала и миграциях журнала (индекс и кэш остаются).

### Removed Capabilities

- `elo-engine`, `matchup-management`, `pairing-algorithm`,
  `run-progress`, `benchmark-workflow`, `answer-coverage`,
  `answer-management` — главные спеки удаляются целиком
  (`retire_capabilities: true`).

### New Capabilities

Нет.

## Impact

- `tools/server.py`: роуты истории/вердиктов/флагов/страницы задачи,
  `HISTORY_TEMPLATE`, `TASK_TEMPLATE` и их компиляции; секции
  матрицы и очереди в `SETTINGS_TEMPLATE`; неиспользуемые импорты
  (`record_verdict`, `void_matchup` для роутов, `load_answer_flags`,
  `save_answer_flags`, `get_answer_matrix`, хелперы ленты истории).
  Функции рекомендаций/покрытия, используемые только очередью,
  остаются в модуле (архивная инфраструктура шага; тесты
  `test_pairing` их покрывают).
- `tools/record_verdict.py` — файл удаляется; `elo.record_verdict`
  как функция остаётся до полной зачистки.
- `tools/export_web.py`: запись `/history` в PAGE_MAP,
  `_build_history`, `_HISTORY_ROW_RE`, `HISTORY_WARN_RECORDS` и
  предупреждение о пороге истории.
- `tools/static/js/mirror.js`: `initHistory` и только-историйные
  хелперы (`paginationItems` после удаления аналитики использовался
  только историей).
- `tools/templates/shell.html`: ссылка «История» и ветка `history`
  в определении активного раздела.
- Скиллы: каталоги `benchmark-run-a`, `benchmark-run-b`,
  `benchmark-judge`, `benchmark-batch-judge` в `.opencode/.cursor/
  .devin/.dsh` (в `.devin` нет batch-judge) и `docs/judge-prompt.md`.
  `AGENTS.md` (протокол координатора бенчмарка) этим change не
  трогается.
- Данные не меняются: журнал, `index.json`, снапшот AA — как были;
  `elo.py` продолжает генерировать индекс.
