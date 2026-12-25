# Tasks

## 1. Даты свежести AA и синхронизация

- [x] 1.1 `tools/sync_aa.py`: добавить `checked_at`; при неизменённых данных с `--skip-if-unchanged` обновлять только `checked_at`, не трогая `fetched_at` и историю. Проверка: `test_external.py` (сценарий неизменённого sync) и живой прогон на `data/external/aa_snapshot.json`.
- [x] 1.2 `tools/external_rating.py`: исключить `checked_at` из `external_digest` и дайджеста истории, прокинуть `checked_at` в `section_meta` и секцию `external` с фолбэком на `fetched_at`. Проверка: `test_external.py`, `test_data_cache.py` (`test_data_key_external_digest`), пересборка `data/index.json` без роста истории.
- [x] 1.3 `.github/workflows/sync-external.yml`: расписание `42 4,10,16,22 * * *` (07:42/13:42/19:42/01:42 Минска), лёгкий коммит при изменении только `checked_at` без пересборки индекса. Проверка: YAML-тесты `test_external.py` и ревью workflow.
- [x] 1.4 `tools/server.py`, `tools/export_web.py`: красный баннер от `checked_at` (>8 дней), янтарная приписка от `fetched_at` (≥4 дней), даты «Данные AA» и «проверка» в шапке/методике, удаление технической даты «Обновлено» из сводки. Проверка: `test_data_cache.py` (`test_snapshot_staleness`, `test_summary_line`).

## 2. Страница предложений: имена, ссылки, канонизация

- [x] 2.1 `tools/provider_offers.py`: `NAME_PRIORITY`, `canonical_name()`, `clean_model_name()`, подпись группы по приоритету источников с сохранением цены/шлюза/ссылки от лучшего по каталогу. Проверка: `test_offers.py::test_canonical_name` и прогон по живому снапшоту (Qwen-группы).
- [x] 2.2 `tools/server.py`, `tools/static/css/console.css`: единый жёлтый формат `.offer-model-link`/`.offer-model-name`, стрелка `↗` только у ссылки, легенда в заголовке «Модель», русское склонение «ещё N провайдеров», ссылки в свёрнутом списке провайдеров. Проверка: `test_data_cache.py::test_offers_model_links`, браузерный скриншот `/offers`.

## 3. Фильтры и скрытие моделей на `/offers`

- [x] 3.1 `tools/server.py`: `offers_page()` отдаёт весь пул режима в DOM, несовпавшие строки помечает `hidden`, считает `shown` и рендерит пустое состояние/обёртку таблицы для JS. Проверка: `test_data_cache.py::test_offers_search_clear_keeps_pool`, `test_export.py::test_offers_modes_mirror`.
- [x] 3.2 `tools/static/js/offers.js`: управление видимостью таблицы и `data-offers-empty`, снятие фильтров без перезагрузки. Проверка: браузерная проверка `/offers?mode=all&q=Qwen 3.8` → очистка → «Показано 607 из 607», `test_data_cache.py`.
- [x] 3.3 `tools/server.py`, `tools/static/css/console.css`: включить кнопку скрытия `data-hide-offer`, строку `#offers-hidden-line` и переключатель `#offers-show-hidden` в живой консоли (убрать `read_only()` и mirror-only CSS). Проверка: `test_data_cache.py::test_offers_hide_controls_live`, браузерный цикл скрытия/возврата/перезагрузки.
- [x] 3.4 Спеки `provider-offers` и `static-mirror` обновлены: скрытие на `/offers` работает в обеих поверхностях; запрет панели/скрытия в живой консоли относится к главной доске. Проверка: `openspec validate --all`.
- [x] 3.5 `CHANGELOG.md` и `docs/personal-index.md` обновлены под фактическое поведение. Проверка: `uv run python scripts/check-version.py` exit 0 (пользовательский блок ≤140 символов на пункт, без backticks).
- [x] 3.6 Итоговая проверка: `test_external.py`, `test_data_cache.py`, `test_export.py`, `test_offers.py`, `test_perf.py`, `check-version.py`, `openspec validate --all` — все зелёные; браузерная проверка `/offers`.

## Workflow follow-up

- Изменение оформлено ретроспективно; архивировать после синхронизации дельт в основные спеки.
- Коммит и push не делать без явного указания владельца.
