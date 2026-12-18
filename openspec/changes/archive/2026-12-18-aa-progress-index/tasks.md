# Tasks

## 1. Получение Progress в синке

- [x] 1.1 Добавить `cryptography` в `pyproject.toml`/`uv.lock` через uv; проверка: `uv run python -c "from cryptography.hazmat.primitives.ciphers.aead import AESGCM"` проходит, `uv run python tools/test_external.py` зелёный.
- [x] 1.2 В `tools/sync_aa.py`: извлечение manifest из сырого HTML fetched-страницы, AES-256-GCM + gzip расшифровка, выбор файла по форме JSON (`models` с `progressIndex`); любой сбой — WARNING и пустая карта. Проверка: юнит-тест на синтетическом зашифрованном блобе в `tools/test_external.py` (корректный блоб расшифровывается, providers-образный JSON отклоняется, битый ключ — fail-soft без исключения наружу).
- [x] 1.3 Карта Progress: сильнейший вариант по `release.slug`; запись `progress_index`/`progress_index_version` в live-записи и перенос в замороженные через candidate fields. Проверка: тесты в `tools/test_external.py` — live entry получает float сильнейшего варианта, при недоступном датасете замороженная сохраняет прошлое значение, релиз вне датасета получает null.
- [x] 1.4 Progress-only путь известной модели после неудачных попыток записи/заморозки (pricing из датасета при полных полях цены, иначе null); кандидаты без полного вектора по-прежнему не добавляются. Проверка: тест с неполной страницей + картой Progress — запись создана, sync не падает; кандидат без полного вектора в реестр не попал.
- [x] 1.5 Denylist не-модельных slug sitemap в обнаружении кандидатов (список сверить с фактическим sitemap). Проверка: тест на фикстуре sitemap — `caching` и подобные не попадают в `aa_candidates.json`.

## 2. Секция external и правило «≈» по эре

- [x] 2.1 В `build_external_section`: проброс `progress_index`/`progress_index_version`, вычисление `display_fixed` (personal_fixed или чужая эра). Проверка: тесты секции в `tools/test_external.py` — Progress-only запись (personal null, progress числовой), пересчитанная чужая эра даёт `display_fixed=true`, своя эра — false.
- [x] 2.2 Проверить, что fetch-часть истории снимков учитывает поля Progress (изменение только Progress дописывает историю). Проверка: тест истории в `tools/test_external.py` или `tools/test_data_cache.py` на фикстуре.

## 3. Доска и страница модели

- [x] 3.1 Пул доски: Progress-only строки после оценённых по убыванию Progress, место «—»; медали только среди записей текущей эры. Проверка: тесты выбора в `tools/test_data_cache.py` — замороженная чужая эра с высшим баллом медали не получает, следующая текущая получает 🥇.
- [x] 3.2 Колонка Progress и сортировка по ней в обе стороны (null в конец) на сервере; все места форматирования балла переключить с `personal_fixed` на `display_fixed`; подпись замороженной чужой эры «ушла из AA · AA vX». Проверка: тесты рендера/выбора в `tools/test_data_cache.py` и ручной grep, что «headline» пользователю не выводится.
- [x] 3.3 Страница модели: блок Progress при наличии, Progress-only объяснение отсутствия Personal, скрытие `headline`; раздел Progress и правило «≈» по эре в `/methodology` и предложение в блоке «Как считается». Проверка: рендер-тесты в `tools/test_data_cache.py`/`tools/test_export.py` на фикстурах с Progress-only и cross-era записями.

## 4. Статическое зеркало

- [x] 4.1 Экспорт Progress-полей и `display_fixed` в остров моделей; колонка Progress, клиентская сортировка по ней, порядок по умолчанию и подписи в `tools/static/js/mirror.js` с паритетом консоли. Проверка: `uv run python tools/test_export.py` — колонка, сортировка офлайн, Progress-only строка и «≈» чужой эры в слепке.

## 5. Данные, документация и проверка

- [x] 5.1 Добавить в `data/models.yaml` пять slug владельца (gpt-5-2, glm-5, kimi-k2-7-code, claude-sonnet-4-6, claude-4-5-sonnet); проверка: `uv run python tools/elo.py --check` проходит, реестр парсится, записи без снимка не ломают генерацию индекса. Живая публикация значений — после принятия корзины AA v5.1 отдельным изменением.
- [x] 5.2 `docs/personal-index.md`: раздел Progress Index v1 (источник, fail-soft, сильнейший вариант, Progress-only), правка дрейфа «9 подоценок» в затронутых местах; пункт в `[Unreleased]` changelog одной строкой для пользователей. Проверка: `uv run python scripts/check-version.py` — exit 0.
- [x] 5.3 Полный набор проверок репозитория: `uv run python tools/test_external.py`, `test_data_cache.py`, `test_export.py`, `test_perf.py`, `uv run python tools/elo.py --check`, `openspec validate --all` — все зелёные.

## Workflow follow-up

- Архивировать change всегда с синхронизацией дельт в основные спеки перед переносом в архив.
- После архивации проверить, что спеки основных capabilities содержат новые требования Progress.
