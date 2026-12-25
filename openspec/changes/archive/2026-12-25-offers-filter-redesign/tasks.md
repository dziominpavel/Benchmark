# Tasks

## 1. Серверный контракт и разметка дока

- [x] 1.1 `tools/server.py`: `offers_page()` — `request.args.getlist("provider")` с дедупликацией и отсевом неизвестных ключей, объединение по выбранным шлюзам, `facets` со счётчиками всех трёх режимов и всех шлюзов, `active_filters` и `reset_url` (режим и сортировка сохраняются). Проверка: `tools/test_data_cache.py::test_offers_filter_dock`.
- [x] 1.2 `tools/server.py`: `_offers_sort_state()` сохраняет повторяющиеся `provider` через `args.lists()`; `OFFERS_TEMPLATE` — док из двух рядов, скрытая при JS кнопка «Применить» (`<noscript>`), строка активных фильтров. Проверка: ассёрты на `provider=openrouter&amp;provider=vercel` в `sort_url`, на сегменты/чипы/сброс.

## 2. Клиентский слой и стили

- [x] 2.1 `tools/static/js/offers.js`: снять mirror-only guard; мультивыбор `getProviders`/`setProviders`, режимные `syncCounts` из `data-offers-facets`, `renderActiveChips`, `syncUrl` через `replaceState`, дебаунс поиска; смена режима при неполном пуле в DOM уходит на GET; `initSort` в слепке без явного `?sort=` берёт дефолт режима. Проверка: браузерная проба обеих поверхностей, консоль без ошибок.
- [x] 2.2 `tools/static/css/console.css`: секция `.offers-controls` — док на существующих токенах, `:has(input:checked)` для сегментов/чипов/тумблеров, мобильная раскладка; кнопка «Применить» видна только без JS. Проверка: `test_mobile_rating_card_grid` и визуальная проба.

## 3. Парность, бюджеты, документация

- [x] 3.1 `tools/test_export.py`: расширить `_mirror_offer_keys` объединением шлюзов, добавить состояния с несколькими `provider` и маркеры `offers.js`; `tools/test_perf.py`: кейс `/offers` с двумя шлюзами. Проверка: все три сюиты зелёные.
- [x] 3.2 OpenSpec: proposal, design, tasks и дельты `provider-offers` / `static-mirror`; `openspec validate --all` зелёный.
- [x] 3.3 `CHANGELOG.md`: один пользовательский пункт в `[Unreleased]` без бампа версии; `scripts/check-version.py` exit 0.

## Workflow follow-up

- Архивация change — только отдельной командой владельца, всегда с синхронизацией дельт в основные спеки.
- Коммит и push — только по явной команде владельца.
