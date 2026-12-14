# Tasks

## 1. Мобильная сетка карточки строки

- [x] 1.1 В блоке `@media (max-width: 1023px)` для `.rating-card` в `tools/static/css/console.css`: шаблон строки — `repeat(4, minmax(0, 1fr))`; `td.personal-cell` — колонка 4, строка 1; добавить явное размещение цены `td.num-cell:nth-child(7)` — колонка 4, строка 2; названию (`.model-cell .edit-link`) и тексту цены — `overflow-wrap: anywhere`. Проверка: `git diff` показывает только этот блок CSS; шаблон `tools/server.py` и `tools/static/js/mirror.js` не изменены.
- [x] 1.2 Парные проверки в `tools/test_data_cache.py` и `tools/test_export.py`: отдаваемый/экспортируемый CSS содержит размещение седьмой ячейки и четырёхколоночный шаблон мобильной сетки (новые тест-функции обязательно внесены в списки `__main__` обоих файлов). Проверка: `uv run python tools/test_data_cache.py` и `uv run python tools/test_export.py` зелёны.

## 2. Браузерная проверка на слепке

- [x] 2.1 Собрать слепок во временный каталог (`uv run python tools/export_web.py --out <scratch>`), открыть на ширинах 320/360/390/430px (CDP device metrics, дождаться `html.finish-ready`): пересечений фрагментов названия с `[data-score-text]` нет ни в одной строке; `grid-template-columns` каждой строки — ровно 4 трека; правый край балла совпадает у строк с ценой и без цены (в т.ч. Muse Wonder Full); скриншот на 390px без наезда. Проверка: замеры скриптом по DOM, а не визуально.
- [x] 2.2 Прогон проверок проекта: `uv run python tools/test_data_cache.py`, `uv run python tools/test_export.py` и `openspec validate fix-mobile-leaderboard-grid --type change --strict` — все зелёны.

## 3. Changelog

- [x] 3.1 В `CHANGELOG.md` в `[Unreleased]`: пользовательский буллет над первым `###` (видимое исправление мобильной доски: числа не наезжают на названия и не сдвигаются у моделей без цены), инженерная деталь — подменной `### Исправлено`. Проверка: `uv run python scripts/check-version.py` завершается с exit 0; версию проекта не менять.

## Workflow follow-up

- После ревью владельца: архивировать change (`openspec archive fix-mobile-leaderboard-grid --yes`), затем `openspec validate --all`.
- Коммит и публикация витрины — только по явному указанию владельца, отдельными шагами.
