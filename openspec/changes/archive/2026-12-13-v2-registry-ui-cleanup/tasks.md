# Tasks

## 1. Sync AA — владелец реестра

- [x] 1.1 В `tools/sync_aa.py`: slug = id записи реестра (без `aa_map.yaml`); обнаружение новых моделей AA со страницы списка, добавление в реестр только при полном валидном наборе из 9 подоценок и закреплённой версии индекса; обновление `name` из страницы AA; пропуск неполных — предупреждением в stderr; записи не удаляются. Проверка: `test_external` зелёный на сценариях авто-добавления, пропуска неполной и обновления имени; sync наживо не переписывает `models.yaml` без изменений.
- [x] 1.2 Удалить `data/external/aa_map.yaml` и `load_aa_map` из `external_rating.py`; `external_digest()` — только по снапшоту; `build_external_section` без карты. Проверка: grep `aa_map` по `tools/` пуст (кроме исторических комментариев при наличии), `test_external` зелёный.
- [x] 1.3 Пересобрать `data/models.yaml`: 15 записей (id = AA slug, name, added), старые убрать. Проверка: `uv run python tools/elo.py --check` exit 0 после перегенерации; `models.yaml` содержит ровно метрики снапшота.

## 2. Генератор и индекс без provider/harness/developer/status

- [x] 2.1 В `tools/elo.py`: `load_models_yaml` читает минимальные поля; `generate_index` пишет в `models.<id>` только `name` и `added`; `is_index_stale` сравнивает те же поля. Проверка: сгенерированный `index.json` не содержит `provider`/`harness`/`developer`/`status` в записях моделей.
- [x] 2.2 Удалить `tools/register_model.py`, `tools/archive_model.py`, `tools/lookups.py`, `data/lookups.yaml`; почистить импорты в `server.py`/`elo.py`/`data_cache.py`. Проверка: `grep -rn "lookups\|register_model\|archive_model" tools/*.py` (без тестов) — только исторические упоминания; импорт всех модулей OK.
- [x] 2.3 В `tools/data_cache.py`: контрольные файлы — только `models.yaml` (+ внешний дайджест). Проверка: `test_data_cache` (ключ) зелёный.

## 3. Консоль без настроек, провайдеров и фасетов

- [x] 3.1 В `tools/server.py`: удалить роуты `/settings`, `/add`, `/add_model`, `/edit/<id>`, `/lookups/*` и шаблоны SETTINGS/ADD/EDIT; панель фильтра и сегмент «Показывать» удалить, оставить поиск; доска — только оценённые строки (Personal не null), сортировка по баллу; сводка «Моделей: N · Обновлено: дата». Проверка: `/settings`, `/add` — 404; главная содержит только оценённые строки.
- [x] 3.2 Подписи моделей убрать (под именем пусто); профиль: имя, внешний рейтинг, «Добавлена», место по баллу, без кнопки «Изменить» и archived-пилюли. Проверка: `/model/<slug>` без «Изменить» и без provider/harness в разметке.
- [x] 3.3 В `tools/templates/shell.html`: навигация только «Рейтинг» + тема; крошки без ссылок на настройки. Проверка: grep «Настройки» по shell пуст.
- [x] 3.4 Блок «Как считается итоговый балл»: `<details>` под легендой на главной — таблица 9 бенчмарков (название, описание простым языком, вес, категория, ссылка AA), объяснение Briefcase-residual, текущее число моделей. Проверка: главная содержит `<details>` со ссылками artificialanalysis.ai.

## 4. Зеркало без настроек и фасетов

- [x] 4.1 В `tools/export_web.py`: не строить `settings/index.html`; остров моделей — ключи `n` и `x` (без `c/d/p/h`). Проверка: экспорт не содержит `settings/`, остров без ключей c/d/p/h.
- [x] 4.2 В `tools/static/js/mirror.js`: удалить фасеты и пересчёт доступности чипов; остаются живой поиск и сортировка; блок «Как считается» — статичный `<details>` в разметке. Проверка: `node --check tools/static/js/mirror.js` OK, grep по provider/harness/d/p-ключам в mirror.js пуст.

## 5. Вёрстка главной

- [x] 5.1 В `tools/static/css/console.css`: убрать `.rating-card { grid-area: rating }` и мёртвые правила `.sidebar`; единый фон `.personal-col`/`.personal-cell`; числовые колонки `tabular-nums`; проход по отступам сводка→легенда→блок→поиск→таблица и адаптиву ≤900px. Проверка: главная в браузере — карточка рейтинга во всю ширину основной колонки, таблица не разъезжается на 360px.

## 6. Тесты

- [x] 6.1 `test_data_cache.py`: фикстуры на реестре из AA-записей (id=slug); удалить сценарии настроек/добавления/фасетов/подписей; главная — только оценённые; профиль без «Изменить».
- [x] 6.2 `test_export.py`: без страницы настроек в слепке; остров без c/d/p/h; блок «Как считается» присутствует.
- [x] 6.3 `test_external.py`: sync без карты (slug из реестра + обнаружение), digest только снапшот, авто-добавление и обновление имени.
- [x] 6.4 `test_perf.py`: сетап на новом реестре; бюджеты прежние. Проверка: `BENCH_PERF_FACTOR=2 uv run python tools/test_perf.py` зелёный.

## 7. Документация и интеграционная проверка

- [x] 7.1 `docs/app-overview.md`/`app-guide.md`/`app-reference.md`: реестр = AA-модели, sync ведёт реестр, настроек нет, доска только оценённые; `docs/personal-index.md` — при необходимости (карта удалена). CHANGELOG: пункт в `[Unreleased]`.
- [x] 7.2 Полный набор: `test_external`, `test_data_cache`, `test_export`, `test_perf` — зелёные; `tools/elo.py --check` exit 0; ручной экспорт не меняет хэши `data/index.json` и снапшота.
- [x] 7.3 `openspec validate --all` exit 0, `python scripts/check-version.py` exit 0.

## Workflow follow-up

- После ревью и apply — архивировать change стандартным openspec-archive (синк шести capability).
- Шаг 5 (публикация витрины) — по команде владельца после его ревью кода.
