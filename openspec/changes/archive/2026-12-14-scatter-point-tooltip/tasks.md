# Tasks

## 1. Серверная часть: scatter без подписей, данные для карточки

- [x] 1.1 В `scatter_context` (`tools/server.py`) удалить постоянные подписи точек (стаггеринг и текстовые элементы фронта/лидера) и добавить каждой точке данные карточки: `data-name`, `data-score`, `data-price`, `data-lab`, `data-lab-label` (экранирование как у прочих атрибутов); проверка: в SVG нет `scatter-label`, а `data-name/data-score/data-price` присутствуют — ассерты в `test_aa_style_charts_context` (`tools/test_data_cache.py`).
- [x] 1.2 В шаблоне главной добавить контейнер карточки в figure scatter (`data-scatter-tip`, скрыт по умолчанию) и обновить `test_aa_style_home_page`: контейнер есть при ценах, `scatter-label` в HTML нет; проверка: `uv run python tools/test_data_cache.py` зелён в части этих тестов.

## 2. Карточка точки и акцент наведения

- [x] 2.1 В `tools/static/css/console.css` добавить стили карточки (полупрозрачная подложка с blur, левая граница цветом лаборатории, стрелка, строки имя/лаборатория/балл/цена, вариант `is-below`), увеличение активной точки и приглушение остальных при hover, отключение переходов в `prefers-reduced-motion` и Canvas-токены в `forced-colors`; проверка: визуальный просмотр карточки на средней и верхней точках в браузере (обе темы).
- [x] 2.2 В `initCharts` (`tools/static/js/finish.js`) реализовать показ/скрытие карточки: заполнение из `data-*` точки DOM-узлами, позиционирование от координат viewBox с зажимом по горизонтали и переворотом у верхнего края, скрытие по `pointerout`/`focusout`/смене активной модели (хук в `setActive`)/Escape/`resize` с затуханием 180 мс; проверка: `node --check tools/static/js/finish.js` и браузерная проба (hover средней точки — карточка сверху, лидера у верха — карточка снизу, уход на строку другой модели скрывает карточку).

## 3. Зеркало, тесты и документация

- [x] 3.1 Обновить `test_export_aa_charts_mirror` (`tools/test_export.py`): в слепке есть `data-scatter-tip`, нет `scatter-label`, в `finish.js` слепка есть показ карточки; проверка: `uv run python tools/test_export.py` зелён.
- [x] 3.2 Описать карточку точки в `docs/app-guide.md` и добавить пользовательский пункт с инженерными деталями в `[Unreleased]` блок `CHANGELOG.md` по правилам `docs/versioning.md`; проверка: `uv run python scripts/check-version.py` exit 0.

## 4. Интеграционная проверка

- [x] 4.1 Прогнать `uv run python tools/test_external.py`, `uv run python tools/test_data_cache.py`, `uv run python tools/test_export.py`, `uv run python tools/elo.py --check` и `openspec validate --all`; проверка: все команды exit 0.
- [x] 4.2 Экспортировать зеркало и проверить scatter в обеих темах визуально (чистое полотно без подписей, карточка по наведению, точка увеличена, остальные приглушены); проверка: скриншоты зеркала просмотрены.

## Workflow follow-up

- После приёмки владельцем заархивировать change штатным `openspec archive` (с синком спек) и синхронизировать дерево.
