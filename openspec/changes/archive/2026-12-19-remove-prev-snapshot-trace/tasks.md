# Tasks

Реализация уже внесена в рабочее дерево незакоммиченным прямым фиксом;
apply-фаза аудитит каждый пункт против диска и чинит расхождения.

## 1. Сервер: расчёт и шаблоны

- [x] 1.1 Удалить `previous_scores` с мемо-кэшем (`_PREV_CACHE`), импорты
  `HISTORY_PATH`/`iter_history_records` и все вызовы (доска, профиль).
  Проверка: grep по `tools/` не находит
  `previous_scores|_PREV_CACHE|prev_personal|prev_deltas|prev_date|prev_model`
  (кроме absence-ассертов тестов и нерелевантного `prev_models` в
  `sync_aa.py`); `py_compile tools/server.py` чист.
- [x] 1.2 Убрать параметр `prev` у макроса `score_bar` со всех вызовов,
  включая категорийные ячейки с `none`. Проверка: grep `score_bar(` по
  `tools/` и `tools/templates/*.html` — все вызовы двухаргументные;
  рендер главной в `test_data_cache` зелёный.
- [x] 1.3 Убрать из шаблонов доски и профиля черты, легенды «Черта —
  балл на …», текстовые дельты и скрытую подпись предыдущего балла.
  Проверка: absence-ассерты `prev-tick`/`prev-legend`/`prev-caption`/
  `Без изменений с` зелёные в `test_data_cache`
  (`test_aa_style_home_page`, `test_wave4_profile`).

## 2. CSS и страница сравнения

- [x] 2.1 Удалить мёртвые правила `.prev-legend` и `.has-reference .prev-*`,
  сохранить `.prev-tick` и `.compare-table .prev-tick`. Проверка: grep
  `prev-legend|prev-caption` по `tools/` пуст (кроме тестовых иголок);
  баланс `{`/`}` в `console.css` изменился ровно на удалённые правила;
  `compare.js` по-прежнему создаёт `prev-tick`.
- [x] 2.2 Засечка сравнения не затронута: парная полоса A на странице
  сравнения несёт засечку значения B. Проверка:
  `test_compare_page_and_island` в `test_data_cache` зелёный.

## 3. Тесты и зеркало

- [x] 3.1 Убрать фикстуру истории из `test_perf` (пути, патчи
  `HISTORY_PATH`, очистку `_PREV_CACHE`). Проверка:
  `uv run python tools/test_perf.py` — ALL PERF TESTS PASSED; гонять
  последним, при холодном старте — повторный прогон.
- [x] 3.2 Absence-ассерты слепка: `prev-tick`/`prev-legend`/`prev-caption`
  отсутствуют в зеркальной доске и профиле. Проверка:
  `uv run python tools/test_export.py` — ALL EXPORT TESTS PASSED,
  `check_output` без ошибок.

## 4. Документация и финальные проверки

- [x] 4.1 Changelog: пункт в пользовательском блоке `[Unreleased]`
  (≤140 символов, без backticks) и инженерная строка под
  `### Изменено`. Проверка: `uv run python scripts/check-version.py`
  exit 0.
- [x] 4.2 Полная проверка: `test_external`, `elo.py --check`,
  `openspec validate --all` — exit 0; `git status` показывает только
  файлы change, `data/` не изменена.

## Workflow follow-up

- Архивация change с синхронизацией дельты в
  `openspec/specs/leaderboard-ui/spec.md` — отдельной командой владельца
  после проверки.
- Коммит и публикация витрины — только по явной команде владельца.
