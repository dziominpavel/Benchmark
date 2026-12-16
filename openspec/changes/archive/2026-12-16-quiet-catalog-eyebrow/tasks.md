# Tasks

## 1. Рестайл строки каталога и тест

- [x] 1.1 В `tools/templates/shell.html` заменить глиф `<span>←</span>`
  в ссылке `.brand-catalog` на inline SVG `arrow-left` класса
  `brand-catalog-icon` с `aria-hidden="true"` (viewBox 24, stroke
  currentColor стилями); текст «Мои приложения» и маркер `__catalog__`
  не менять. Проверка: поиск `brand-catalog-icon` по
  `tools/templates/` даёт ровно одно вхождение, глифа `←` там нет.
- [x] 1.2 В `tools/static/css/console.css`: `.brand-block` gap 2 → 6 px;
  `.brand-catalog` — `inline-flex`, `align-items: center`, gap 6 px,
  `--fs-xs`, `text-transform: uppercase`, `letter-spacing: .06em`,
  `line-height: 1.3`, `white-space: nowrap`; добавить правило
  `.brand-catalog-icon` (12 px, `fill: none`, stroke currentColor,
  round caps); мобильное правило строки при ≤600 px упростить
  (базовый `--fs-xs` уже задан), при ≤400 px добавить letter-spacing
  .02em, иконку 10 px и gap 4 px. Проверка: поиск `brand-catalog-icon`
  и `uppercase` по `console.css` непуст, старые значения (`--fs-sm`
  у `.brand-catalog`, gap 2 px у `.brand-block`) отсутствуют;
  визуально — в п. 2.1.
- [x] 1.3 В `tools/test_export.py` (тест двух режимов 1.1) добавить:
  в read-only есть `brand-catalog-icon`, в обычном рендере иконки
  и ссылки нет. Проверка: `uv run python tools/test_export.py`
  завершается зелёным целиком.

## 2. Проверка вживую и регрессия

- [x] 2.1 Собрать слепок в tmp-каталог и открыть главную при ширинах
  1280, 360 и 320 px в обеих темах: строка-сегмент в eyebrow-форме
  над брендом с видимым зазором, в одну строку (высота rect ссылки
  ≤ ~20 px), без горизонтального переполнения
  (`scrollWidth <= innerWidth`) и без наезда на навигацию; видна
  при ≤520 px; логотип и вордмарк прежние. При переполнении на 320 px
  применить лестницу design D4 (крайняя ступень — снять `nowrap`),
  текст и шрифт ниже `--fs-xs` не резать. Проверка: метрики и
  скриншоты шапки в браузере по чеклисту.
- [x] 2.2 Прогнать `uv run python tools/test_data_cache.py` и
  `uv run python scripts/check-version.py` — зелёные; рабочие
  `data/models.yaml` и `data/index.json` не изменились (Проверка:
  `git status --porcelain` по ним пуст).
- [x] 2.3 `openspec validate --all` — код 0 (change с `skip_specs`
  валиден, main-спеки не тронуты).

## Workflow follow-up

- Архивировать change после ревью реализации (delta-спек нет —
  `skip_specs`, синхронизировать нечего).
- Коммит и пуш — только по явной команде владельца (правила репозитория).
