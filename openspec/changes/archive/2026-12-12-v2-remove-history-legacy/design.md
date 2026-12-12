# Design: Удаление «Истории» и legacy-контура (V2 фаза 2, шаг 4)

## Контекст

Шаги 2–3 убрали ELO с доски, профиля и аналитики. Остались:
вкладка «История» (`/history` + фрагмент `/history/results`),
экспорт истории, запись вердиктов (`/verdict`, `/verdict/void`,
`record_verdict.py` CLI), матрица ответов и очередь рекомендаций
в настройках (`/answer_flags`, секция `recommendation-queue`),
страница задачи с вердиктами (`/task/<id>`), скиллы прогонов и
судьи в четырёх копиях, `docs/judge-prompt.md` и семь главных спек
старого контура.

Вариант глубины зачистки (решение владельца на уровне шага):
**интерфейс и спеки** — `elo.py` остаётся генератором `index.json`
(replay журнала внутри), журнал и хелперы `render_helpers` с
тестами `test_elo`/`test_pairing`/`test_trends`/
`test_migrate_journal`/`test_analytics` сохраняются как архивная
инфраструктура. Полное удаление ELO-кода — вне шага; спеки при
этом контракт кода-архива не описывают (capability удалены).

## Решения

### 1. Роуты консоли: срезы целиком

Удаляются маршруты `/history`, `/history/results`,
`/export/history.csv`, `/export/history.json`, `/verdict`,
`/verdict/void`, `/answer_flags`, `/task/<task_id>` (GET) и
`/task/<task_id>/md`. Шаблоны `HISTORY_TEMPLATE` и `TASK_TEMPLATE`
уходят вместе с компиляцией. Импорты, оставшиеся без использований
(`record_verdict`, `void_matchup` из `elo`; `load_answer_flags`,
`save_answer_flags`, `get_answer_matrix`; хелперы ленты истории из
`render_helpers`), вычищаются точечно с проверкой grep по файлу.

Остаются: `/`, `/model/<id>`, `/export/rating.*`, `/settings`
(GET/POST), `/add`, `/add_model`, `/edit/<id>`, `/add_task`,
`/edit_task/<id>`, `/task/<id>/toggle`, `/task/<id>/current`,
`/lookups/*`. Тоггл и «текущая» таска живут из настроек и
страницей задачи не пользуются.

### 2. Настройки без матрицы и очереди

Из `SETTINGS_TEMPLATE` удаляются форма матрицы ответов
(`flagsForm`, таблица `flags-table`) и карточка
`recommendation-queue` (таблица очереди + пагинация `queue_page`),
якорные ссылки на них. Контекст роута `/settings` перестаёт
считать матрицу, очередь и покрытие; `queue_page` параметр
игнорируется. Плашки «Модели» (со счётчиками и раскрывающимися
списками) и «Таски» не меняются, блок «Фильтр» настроек
продолжает влиять на списки моделей.

Функцииserver.py для очереди (`build_recommendation_queue`-семейство,
`memo_run_progress` и т.п.), если после удаления секций остались
без вызовов, в этом шаге НЕ удаляются (архивная инфраструктура;
их покрывает `test_pairing.py`). Удаляются только вызовы из
роута настроек и шаблона.

### 3. Зеркало без истории, задач и очереди

`export_web.py`: запись `/history` в PAGE_MAP, `_build_history`
целиком (вместе с `_HISTORY_ROW_RE`, `HISTORY_PAGE_SIZE`,
`HISTORY_WARN_RECORDS`), запись `history/index.html`, страницы
задач (`task/<tid>/index.html` — вместе с записью task_ids в
PAGE_MAP только если после удаления страницы задачи запись станет
неиспользуемой; модельные страницы не трогаем) и страницы
очереди (`queue_files` в PAGE_MAP и цикл записи queue-страниц;
`settings/index.html` остаётся единственной страницей настроек).
Предупреждение о пороге истории в финале экспорта удаляется.

`mirror.js`: `initHistory` удаляется целиком вместе с
`HISTORY_PAGE_SIZE` и хелперами, которые после шагов 3–4 остались
без вызовов (`paginationItems` — только история). Инициализация
главной (`initRating`) и настроек (`initSettings`) не меняется;
`initSettings` после удаления очереди/матрицы сохраняет только
работающие контролы настроек.

### 4. Спеки: семь retire + точечные MODIFIED

- Полностью (`retire_capabilities: true`, REMOVED всех требований):
  `elo-engine`, `matchup-management`, `pairing-algorithm`,
  `run-progress`, `benchmark-workflow`, `answer-coverage`,
  `answer-management`. При архивации главные спеки этих capability
  удаляются.
- `data-storage`: REMOVED — «Формат журнала journal.jsonl»,
  «Целостность журнала», «Миграция в единый журнал», «Миграция
  recorded_at», «Ключ задач в сводке (известный дефект)».
  Требования про `index.json` и кэш не меняются (код не менялся).
- `leaderboard-ui`: REMOVED 12 требований (страница истории ×4,
  очередь, экспорт истории, страница задачи ×3, счётчик заголовка
  истории, раскладка ленты, автодополнение селектов). MODIFIED:
  «Главная страница (layout)», «Страница настроек» (матричный
  абзац и сценарии матрицы/очереди переписаны в проверки
  отсутствия — валидатор запрещает выкидывать сценарии),
  «Якорная навигация в настройках» (три секции),
  «Ссылки экспорта на страницах», «Фильтр по разработчику...»,
  «Подпись разработчика...» (списки страниц без истории/
  аналитики/матрицы).
- `console-shell`: MODIFIED «Верхняя навигация» и «Оболочка на
  мобильных экранах» (История убрана из ссылок и сценариев).
- `static-mirror`: MODIFIED «Состав и адресация зеркала» (без
  истории, задач и очереди), «Клиентский интерактив зеркала»
  (сценарии истории → проверки отсутствия),
  «Предупреждения о порогах объёма» (без истории).
- `task-management`, `model-registry`, `external-rating` не
  меняются (живые поверхности настроек и доски).

### 5. Скиллы и judge-prompt

Удаляются каталоги `benchmark-run-a`, `benchmark-run-b`,
`benchmark-judge`, `benchmark-batch-judge` в `.opencode/skills`,
`.cursor/skills`, `.devin/skills`, `.dsh/skills` (в `.devin` нет
batch-judge) и файл `docs/judge-prompt.md`. `AGENTS.md` не
трогаем: это протокол координатора и правила репозитория;
его актуализация — отдельное решение владельца после шага 5.

### 6. Тесты

- `test_data_cache.py`: удаляются тесты истории (wave3 history
  filters/row/anchor/controls, live-search history *, history row
  grid markup/css, history caption divider, wave5 history title,
  verdict context/actions и integration scenario про void,
  task page verdicts), smoke-список роутов без `/history`.
  Добавляются проверки 404: `/history`, `/history/results`,
  `/export/history.csv`, `/task/T-001`.
- `test_export.py`: удаляются тест истории слепка (voided),
  тест страниц задач, queue-страницы; состав сборки без
  `history/`, `task/`, `settings/queue-*`.
- `test_perf.py`: кейсы `/history` и фрагмента удаляются
  (синтетический журнал для perf-генерации индекса остаётся —
  `elo.run_check` кейс не меняется).
- Остаются как есть: `test_elo`, `test_pairing`, `test_trends`,
  `test_migrate_journal`, `test_analytics`, `test_external`.

### 7. Документация и changelog

`docs/app-*.md`: раздел 11 — шаг 4 готов, дальше только шаг 5
(публикация); целевые описания уже описывают приложение без
истории (проверка поиском остаточных упоминаний роутов `/history`
как живых). CHANGELOG [Unreleased] (**Изменено**): вкладка
«История» и ручной контур вердиктов удалены из консоли и зеркала.

## Проверка

- Полный набор: `test_external`, `test_data_cache`, `test_export`,
  `test_elo`, `test_analytics`, `test_trends`,
  `test_migrate_journal`, `test_pairing`, `test_perf`
  (BENCH_PERF_FACTOR=2) — зелёные.
- Smoke: `/` без «История» в шапке; `/history`, `/verdict` (GET —
  405/404 по факту маршрута), `/task/T-001` — 404.
- Экспорт зеркала во временный `--out`: нет `history/`, `task/`,
  `settings/queue-*`; хэши `data/index.json` и снапшота неизменны.
- `openspec validate --all`, `scripts/check-version.py`,
  `tools/elo.py --check` — exit 0.
