# Tasks

## 1. Разметка строки и иконка

- [x] 1.1 В шаблоне главной доски (`tools/server.py`, ячейка `.model-cell`,
  строки ~845–852) сделать flex-ряд: кнопка `.compare-btn` первым элементом
  слота, блок названия вторым. В кнопку — inline-SVG весов
  (`aria-hidden="true"`, `stroke="currentColor"`, ~22 px, viewBox 24);
  `title` кнопки равен её `aria-label` «Сравнивать остальные модели с
  <имя>». Текст «Сравнить», спан `.compare-check` и элемент
  `.compare-ref-label` удалить; подсказку замороженной модели оставить в
  блоке названия. Проверка: рендер `/` тестовым клиентом — в разметке строки
  svg внутри `[data-compare]`, `title` совпадает с `aria-label`, подстрок
  `>Сравнить<` и `compare-ref-label` нет.
- [x] 1.2 Добавить проверки разметки контрола на живой консоли в
  `tools/test_data_cache.py` (иконка, `aria-label`/`title` по модели,
  отсутствие текста кнопки и подписи «Эталона»); новую функцию теста
  зарегистрировать в списке `if __name__ == "__main__"`. Проверка:
  `uv run python tools/test_data_cache.py` зелёный, тест фактически
  выполняется (не молча пропущен).

## 2. Стили, JS и слепок

- [x] 2.1 В `tools/static/css/console.css` задать слот: ряд ячейки модели —
  flex с `align-items: center`, кнопка `flex: 0 0 44px`, высота 44 px,
  иконка по центру, убрать `margin-top`; блок названия — `flex: 1;
  min-width: 0`. Удалить правила `.compare-check` и `.compare-ref-label`
  после grep всех продусеров классов по `tools/` (шаблоны, CSS, JS);
  гейтинг `html.finish-ready` и нажатое состояние не менять. Проверка:
  grep по `tools/server.py`, `tools/templates`, `tools/static/css`,
  `tools/static/js` не находит `compare-check`/`compare-ref-label`
  (кроме негативных assert'ов тестов).
- [x] 2.2 В `tools/static/js/finish.js` удалить переключение подписи
  «Эталон» в `setReference` (блок с `.compare-ref-label`, строки ~268–270);
  `aria-pressed`, плашку, разности и возврат фокуса не трогать. Проверка:
  клик по иконке в браузере ставит/снимает эталон, плашка и разности
  работают, ошибок в консоли нет, grep `compare-ref-label` в `finish.js`
  пуст.
- [x] 2.3 Те же проверки разметки контрола на статическом слепке в
  `tools/test_export.py` (экспорт во временный каталог: svg, `aria-label`/
  `title`, нет «Сравнить»-текста и `.compare-ref-label`); функцию
  зарегистрировать в `if __name__ == "__main__"`. Проверка:
  `uv run python tools/test_export.py` зелёный.

## 3. Интеграционная проверка поверхностей

- [x] 3.1 Собрать слепок в scratch (`uv run python tools/export_web.py
  --out C:/Users/<...>/scratch/...`), открыть `file:///.../index.html` и
  живую доску; на десктопной и мобильной (~390 px) ширине снять
  `getBoundingClientRect().x` кнопок и названий по нескольким строкам и
  кликнуть иконку/повторно. Проверка: все x иконок равны между собой,
  названия выровнены, эталон ставится и снимается, на мобильной карточке
  название не упирается в итоговый балл; скриншоты до/после — в отчёте.
- [x] 3.2 Прогнать проверки Benchmark целиком по затронутым поверхностям:
  `uv run python tools/test_data_cache.py`,
  `uv run python tools/test_export.py`, `uv run python tools/elo.py
  --check`. Проверка: все команды зелёные, `data/index.json` не изменился.
- [x] 3.3 Добавить пункт в `CHANGELOG.md`: пользовательский буллет в блоке
  над первым `###` секции `[Unreleased]` (контрол сравнения стал иконкой
  перед названием модели) и инженерную деталь под `### Изменено`.
  Проверка: `python scripts/check-version.py` exit 0.

## Workflow follow-up

- После реализации и проверки — архивация change со синком дельты
  `leaderboard-ui` в main-спеку (`openspec archive
  compare-icon-before-model-name --yes`, затем `openspec validate --all`);
  порядок архивации относительно `v2-finish-redesign-p2` любой (дельта
  ADDED независима), но чужие незакоммиченные правки в дереве не подмешивать.
- Коммит и публикация слепка — только по явному указанию; стейджить пути
  change по имени.
