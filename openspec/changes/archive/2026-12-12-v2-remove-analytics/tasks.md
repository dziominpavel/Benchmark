# Tasks

## 1. Консоль: роут аналитики и навигация

- [x] 1.1 В `tools/server.py` удалить роут `/stats` (`stats_page`), роут `/stats/models/resolve`, `STATS_TEMPLATE` и его компиляцию, а также помощники и контекст, используемые только страницей аналитики (подбор/разрешение моделей, пресеты периода, пять карточек); неиспользуемые импорты этих хелперов из `render_helpers` в `server.py` убрать. Хелперы в `render_helpers` и их тесты (`test_analytics.py`) не трогать. Проверка: `grep` не находит `/stats` в `server.py`; `GET /stats` и `/stats/models/resolve` отдают 404 (smoke-тест).
- [x] 1.2 В `tools/templates/shell.html` убрать ссылку «Аналитика» из шапки и ветку активного раздела `stats`. Проверка: главная страница не содержит «Аналитика» в навигации и `href="/stats"`; мобильная шапка сохраняет доступ к трём разделам.

## 2. Зеркало без страницы аналитики

- [x] 2.1 В `tools/export_web.py` убрать запись `/stats` из `PAGE_MAP`, сбор базовых и постраничных (`opp_page`) страниц аналитики и вставку острова `mirror-stats-data`; неиспользуемые только-аналитические помощники удалить. Проверка: экспорт во временный `--out` не создаёт `stats/index.html`, остальные страницы собираются как раньше.
- [x] 2.2 В `tools/static/js/mirror.js` удалить обработчик страницы аналитики целиком (пересборка карточки «Рейтинг», легенда неразличимых мест, постраничность карточки, чтение острова `mirror-stats-data`); интерактив главной и истории не менять. Проверка: `node --check tools/static/js/mirror.js` OK; `grep mirror-stats-data` в `mirror.js` и `export_web.py` пуст.

## 3. Тесты и документация

- [x] 3.1 `test_data_cache.py`: удалить wave6-`stats`-тесты страницы; в smoke добавить проверки 404 на `/stats` и отсутствия «Аналитика» в шапке. `test_export.py`: удалить зеркальный тест аналитики, добавить проверку отсутствия `stats/index.html` в сборке. `test_analytics.py` не трогать. Проверка: `uv run python tools/test_data_cache.py` и `tools/test_export.py` зелёные.
- [x] 3.2 `docs/app-overview.md`, `docs/app-guide.md`, `docs/app-reference.md`: раздел 11 актуализировать (главная без ELO — готово, аналитика удалена, дальше «История» и legacy-контур), упоминания страницы аналитики в целевом описании V2 убрать. Проверка: `grep -n "Аналитик" docs/app-*.md` находит только исторические отметки раздела 11.
- [x] 3.3 CHANGELOG: пункт в `[Unreleased]` (**Изменено**) — страница «Аналитика» удалена из консоли и зеркала. Проверка: `python scripts/check-version.py` exit 0.

## 4. Интеграционная проверка

- [x] 4.1 Полный набор: `test_external`, `test_data_cache`, `test_export`, `test_elo`, `test_analytics`, `test_trends`, `test_migrate_journal`, `test_pairing`, `test_perf` (BENCH_PERF_FACTOR=2) — все зелёные.
- [x] 4.2 Ручной экспорт зеркала во временный `--out` проходит; хэши `data/index.json` и `data/external/aa_snapshot.json` до/после совпадают; `git status` показывает только файлы из proposal.
- [x] 4.3 `tools/elo.py --check` exit 0, `openspec validate --all` exit 0.

## Workflow follow-up

- После ревью и apply — архивировать change стандартным openspec-archive (синк delta-спек в главные).
- Шаг 4 (удаление «Истории» и legacy-контура) и шаг 5 (публикация) — отдельными изменениями.
