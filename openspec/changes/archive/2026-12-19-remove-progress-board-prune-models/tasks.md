# Tasks

## 1. Аудит дерева и вырезка данных

- [x] 1.1 Сверить уже лежащие в дереве правки (код колонки, тесты, данные 24 замороженных) с поверхностями design; недостающее добрать в группах 2–4. Проверка: `git diff --stat` плюс grep по `data-sort-col="progress"`, `value="progress:desc"`, `ext_progress`, `"pg"` в tools — совпадений на доске/в экспорте нет, в профиле модели Progress остался.
- [x] 1.2 Вырезать пять Progress-only slug (gpt-5-2, glm-5, kimi-k2-7-code, claude-sonnet-4-6, claude-4-5-sonnet) из `data/models.yaml` и `data/external/aa_snapshot.json`, перегенерировать `data/index.json` через `uv run python tools/elo.py`. Проверка: `uv run python tools/elo.py --check` exit 0; slug отсутствуют в реестре, снапшоте и индексе; всего моделей 77, все с Personal.
- [x] 1.3 Подтвердить аудитом, что 24 замороженных slug списка владельца отсутствуют в индексе, а пять текущих моделей списка (mistral-large-4, solar-mini-4-5, inkling-2-mini, reflection-beam, nemotron-3-5-super-vl) в системе остались. Проверка: подсчёт по `data/index.json` — первые 0 вхождений, вторые 5 на месте.

## 2. Доска и страница методики (консоль)

- [x] 2.1 Довести снятие колонки в `tools/server.py` и реестра сортировки в `tools/external_rating.py`: нет заголовка, ячейки, `data-progress`, пункта селекта и ключа `progress`; `?sort=progress` деградирует в порядок по умолчанию. Проверка: `test_progress_board_and_profile` и `test_mobile_rating_card_grid` в `tools/test_data_cache.py` зелёные, рендер `/` без `sort=progress` в ссылках сортировки.
- [x] 2.2 Убрать раздел о Progress из шаблона методики и предложение о колонке из блока доски, объяснение «≈» сохранить. Проверка: GET `/methodology` не содержит заголовка раздела Progress и содержит объяснение знака «≈»; ассерты в `test_data_cache.py` зелёные.

## 3. Экспорт и зеркало

- [x] 3.1 Довести экспорт и зеркало (`tools/export_web.py`, `tools/static/js/mirror.js`): остров без `pg`, мета без `progress`/`pg`, порядок по умолчанию без Progress, мобильная сетка перенумерована. Проверка: перевёрнутые ассерты в тесте экспортной колонки цены/острова (`tools/test_export.py`) зелёные.
- [x] 3.2 Собрать слепок в scratch и проверить в браузере (`file:///.../index.html`): колонки Progress нет, `?sort=progress` показывает порядок по умолчанию, строки не ломают мобильную карточку на 360px. Проверка: DOM-пробы по `tr[data-model-id]` и отсутствие `th[data-sort-col="progress"]`.

## 4. Документация и changelog

- [x] 4.1 Переписать раздел Progress в `docs/personal-index.md`: доска колонку не показывает, данные собираются и показываются на странице модели. Проверка: grep «доска показывает Progress» пуст, раздел описывает снапшот и профиль.
- [x] 4.2 Привести `[Unreleased]` в `CHANGELOG.md` к итоговой дельте: пользовательский пункт о колонке Progress заменить фактическим результатом (колонка снята до релиза, архивные строки убраны), инженерную строку aa-progress-index исправить. Проверка: `uv run python scripts/check-version.py` exit 0.

## 5. Полная проверка

- [x] 5.1 Прогнать `uv run python tools/test_external.py`, `uv run python tools/test_data_cache.py`, `uv run python tools/test_export.py`, `uv run python tools/elo.py --check`, `openspec validate --all` в корне Benchmark. Проверка: все exit 0.
- [x] 5.2 Прогнать `uv run python tools/test_perf.py` последним. Проверка: exit 0 на повторном прогоне либо отклонение объяснено baseline-замером вне диффа.

## Workflow follow-up

- Архивировать change с синхронизацией дельт в основные спеки (правило проекта: всегда с синхронизацией) и проверить `openspec validate --all` после архивации.
- Коммит, пуш и публикация — только по явной команде владельца, отдельными разрешениями; в scope этого change не входят.
