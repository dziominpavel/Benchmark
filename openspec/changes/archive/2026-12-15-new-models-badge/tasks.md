# Tasks

## 1. Расчёт новизны в `tools/server.py`

- [x] 1.1 Константа `NEW_MODEL_DAYS = 1` рядом с `SNAPSHOT_STALE_DAYS` и чистый хелпер `_is_new_model(added, fetched_at)`: даты по срезам `[:10]` через `_valid_iso_date`, условие `0 <= (дата снимка − added).days < NEW_MODEL_DAYS`, пустые/невалидные даты — `False`; проверка — юнит-случаи хелпера (тот же день, день вне окна при окне 1, пустой `added`, отсутствующий `fetched_at`, `added` в будущем) проходят в составе тестового прогона.
- [x] 1.2 Флаг `is_new` на строках в `rating_selection()` (рядом с построением из `index_data["models"]` и доступным `fetched_at` секции external); проверка — фикстуры `tools/test_export.py` или `tools/test_external.py` подтверждают флаг только у модели с `added` в день снимка, `uv run python tools/test_export.py` зелёный.

## 2. Рендер бейджа на доске

- [x] 2.1 Спан «новое» классами `offer-badge offer-badge-new` в ячейке имени модели шаблона строки доски при `is_new`; проверка — в собранном экспорте фикстуры бейдж есть ровно у строк из п. 1.2 и отсутствует у остальных, проверки целостности зеркала в `test_export.py` проходят.
- [x] 2.2 Живая консоль: открыть главную локально на текущих данных и подтвердить, что бейджей нет (последняя волна `added` старше дня снимка) либо есть только у моделей дня снимка, вёрстка строк не ломается; проверка — визуальный осмотр главной страницы.

## 3. Интеграционная проверка и changelog

- [x] 3.1 Полный контур проверок зелёный: `uv run python tools/test_external.py`, `tools/test_data_cache.py`, `tools/test_export.py`, `uv run python tools/elo.py --check`, `openspec validate --all`, `python scripts/check-version.py` (exit 0 по каждой).
- [x] 3.2 Строка в пользовательский блок changelog `[Unreleased]` по формату проекта (категория **Добавлено**, одна строка ≤140 символов, без бэктиков): бейдж «новое» у моделей, добавленных в день снимка AA; проверка — `scripts/check-version.py` exit 0.

## Workflow follow-up

- Архивировать change после приёмки реализации владельцем.
- Проверить результат архивации (`openspec validate --all`).
