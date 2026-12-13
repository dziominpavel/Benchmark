# Tasks

## 1. Палитра лабораторий и данные диаграмм

- [x] 1.1 Добавить в `tools/server.py` функцию цвета лаборатории по префиксу имени модели (Claude/GPT/Gemini/Kimi/Qwen/Grok/DeepSeek/MiniMax/Mistral/GLM/Solar, иначе fallback) и CSS-переменные `--lab-*` обеих тем в `tools/static/css/console.css` с тёмным вариантом OpenAI; проверка: юнит-примеры префиксов в новом тесте `tools/test_data_cache.py` проходят (`uv run python tools/test_data_cache.py`).
- [x] 1.2 Добавить билдер столбчатой диаграммы поверх `pool`: top-12 по каждой из четырёх метрик (Personal/Coding/Knowledge/General), сортировка по убыванию, ничья — по месту, затем по id, высота — балл по шкале 0–100, значение внутри — округлённое целое, точное — в `aria-label`/`title`; проверка: тест билдера на tmp-фикстуре с ничьей на границе top-12 в `tools/test_data_cache.py` проходит.
- [x] 1.3 Добавить билдер scatter поверх `pool`: только модели с `ext_price > 0`, лог-ось цены, линейная ось Personal, Pareto-фронтир (строгий running-max по возрастанию цены), медианный квадрант, подписи фронта и лидера, `None` при пустом множестве цен; проверка: тесты геометрии (фронт из трёх точек, медиана, пустой pricing → `None`) в `tools/test_data_cache.py` проходят.

## 2. Главная доска: шаблон и удаление ленты

- [x] 2.1 В `INDEX_TEMPLATE` заменить figure ленты на figure столбчатой диаграммы с переключателем метрики (четыре серверных набора столбцов, виден активный) и, при наличии данных, figure scatter; проверка: главная страница тестового клиента содержит 12 столбцов Personal и не содержит `data-strip-figure` (`uv run python tools/test_data_cache.py`).
- [x] 2.2 Удалить часть `strip` из `finish_context`, select «На ленте», sentinel и sticky-механику ленты из шаблона; проверка: `grep -rn "finish-strip\|data-strip" tools/server.py` пуст, герой лидера рендерится как раньше (тест главной в `tools/test_data_cache.py`).

## 3. Взаимодействия и стили

- [x] 3.1 Переписать `initStrip` в `tools/static/js/finish.js` в `initCharts`: hover/focus столбца или точки подсвечивает строку таблицы и наоборот по `data-finish-id`, переключатель метрики показывает нужный набор столбцов без перезагрузки; проверка: ручная проверка в браузере на консоли и свежем экспорте зеркала (подсветка в обе стороны, переключение метрики).
- [x] 3.2 Добавить в `console.css` стили столбцов (цвет лаборатории, число внутри, диагональные подписи, приглушение замороженных), scatter (сетка, Pareto-пунктир, квадрант, подписи) и мобильную прокрутку столбцов; удалить CSS `.finish-strip*`; проверка: визуальная проверка обеих тем на главной и в зеркале, `uv run python tools/test_perf.py` в бюджете.

## 4. Тесты, зеркало и документация

- [x] 4.1 Обновить тесты ленты в `tools/test_data_cache.py` и `tools/test_export.py` на проверки диаграмм: top-12 и переключатель, отсутствие scatter без цен и наличие с ценами на фикстуре, приглушение frozen, паритет зеркала; проверка: `uv run python tools/test_data_cache.py` и `uv run python tools/test_export.py` зелёны.
- [x] 4.2 Описать новые диаграммы главной в `docs/app-guide.md` и `docs/app-reference.md`, добавить пользовательский пункт в `[Unreleased]` блок `CHANGELOG.md` по правилам `docs/versioning.md`; проверка: `uv run python scripts/check-version.py` exit 0.

## 5. Интеграционная проверка

- [x] 5.1 Прогнать `uv run python tools/test_external.py`, `uv run python tools/test_data_cache.py`, `uv run python tools/test_export.py`, `uv run python tools/elo.py --check` и `openspec validate --all`; проверка: все команды exit 0.
- [x] 5.2 Экспортировать зеркало и проверить главную в обеих темах визуально (столбцы, переключатель, отсутствие scatter при текущих пустых ценах, замороженные приглушены); проверка: скриншоты консоли и зеркала просмотрены, лента отсутствует.

## Workflow follow-up

- После приёмки владельцем заархивировать change штатным `openspec archive` и синхронизировать спеки.
