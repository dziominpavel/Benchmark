# data-storage Specification

## Purpose
Гибридное хранение MVP: файлы — source of truth (коммитятся в git),
`index.json` — генерируемый кэш для просмотра рейтинга без сервера.

## Requirements
### Requirement: Корень данных — data/
Все файлы данных SHALL храниться под директорией `data/` в корне репозитория: `data/models.yaml`, `data/lookups.yaml`, `data/judges.yaml`, `data/settings.yaml`, `data/answer_flags.yaml`, `data/index.json`, `data/tasks/`, `data/answers/`, `data/matchups/` (включая `data/matchups/journal.jsonl`), `data/logs/`. Код SHALL находиться в `tools/`, лаунчеры (`start.bat`, `stop.bat`, `launch.vbs`) — в корне. Файлы данных вне `data/` MUST NOT использоваться.

#### Scenario: Структура корня
- **WHEN** пользователь открывает корень репозитория
- **THEN** все данные прогонов находятся в `data/`
- **AND** в корне нет `tasks/`, `answers/`, `matchups/`, `models.yaml`, `settings.yaml`, `index.json`

### Requirement: Source of truth — файлы
Исходные данные SHALL храниться в файлах: `data/models.yaml` (реестр), `data/lookups.yaml` (справочники агентов и компаний), `data/tasks/T-NNN-<slug>/task.md` (задачи), `data/answers/T-NNN/modelA.md` / `modelB.md` (только два транзитных слота текущего судейства; каталог `data/answers/` игнорируется git), `data/matchups/journal.jsonl` (журнал вердиктов: одна JSON-строка на событие), `data/settings.yaml` (настройки: статусы тасок и текущая таска), `data/answer_flags.yaml` (ручной учёт наличия ответов, см. `answer-coverage`). Файлы `data/answers/<task>/<model-id>.md` или `data/answers/<task>/<harness>/<provider>/<name>/*.md` MAY существовать локально для ручного архива, но система MUST NOT читать их как источник ответа: для судейства текст копируется в слот. `data/matchups/general/` и `data/matchups/<non-T-NNN>/` MUST NOT использоваться. `data/answers/<task>/slots.json` MUST NOT использоваться. Файлы реестра, задач, журнала, настроек, флагов и `data/index.json` SHALL коммититься в git; `data/answers/` MUST NOT коммититься.

#### Scenario: Ответ не попадает в git
- **WHEN** модель пишет ответ
- **THEN** файл `data/answers/T-NNN/modelA.md` или `modelB.md` существует локально
- **AND** `git status --short` не показывает изменений в `data/answers/`
- **AND** не создаётся `data/answers/T-NNN/slots.json`

#### Scenario: Git diff вердикта
- **WHEN** записывается новый вердикт
- **THEN** git diff показывает одну добавленную строку в `data/matchups/journal.jsonl`
- **AND** `data/matchups/general/` не появляется
- **AND** директории `data/matchups/T-NNN/` не создаются

#### Scenario: Git diff настроек
- **WHEN** пользователь сохраняет настройки через `/settings`
- **THEN** git diff показывает изменённый `data/settings.yaml`
- **AND** в нём нет ключа `general`

#### Scenario: Git diff справочников
- **WHEN** координатор добавляет значение в секции «Справочники»
- **THEN** git diff показывает изменённый `data/lookups.yaml`

### Requirement: Кэш — index.json

`data/index.json` SHALL содержать: `version` (=2), `updated` (YYYY-MM-DD), `matchups_digest` (sha256 содержимого журнала), `external_digest` (sha256 канонических байтов снапшота AA и таблицы соответствий), `models` (имя, провайдер, агент, дата регистрации `added`, статус, ELO, games/wins/losses/draws), `tasks` (сводка: `slug`, `title`, `matchups_count` без списка ответов), `matchups_summary` (счётчики событий журнала: `total`, `applied`, `voided`, `tombstone`, `skipped`), `elo_history`, `voided_history`, секцию `external`. Секция-список `matchups_index` MUST NOT присутствовать (её роль выполняют агрегаты `matchups_summary` и полный журнал `data/matchups/journal.jsonl`). Поле `tasks.<id>.answers` MUST NOT присутствовать (авто-учёт ответов удалён, источник — `data/answer_flags.yaml`). `elo_history` SHALL содержать одну запись на применённый матч с полями `matchup`, `seq`, `date`, `recorded_at`, `model_a_id`, `model_b_id`, `winner`, `elo_a` (before/after/delta), `elo_b` (before/after/delta); поле `after_matchup` MUST NOT присутствовать (дубликат `matchup`, никем не читается). `voided_history` SHALL содержать одну запись на аннулированный вердикт с полями `matchup`, `seq`, `task`, `model_a_id`, `model_b_id`, `winner`, `date`, `recorded_at`, `elo_a`/`elo_b` (снэпшот исходной записи) и `void` (причина, `date`, `recorded_at`, `matchup` tombstone-события); при отсутствии аннулированных вердиктов секция SHALL быть пустым списком. Файл SHALL коммититься в git для просмотра рейтинга без запуска сервера.

#### Scenario: Структура index.json

- **WHEN** `data/index.json` сгенерирован
- **THEN** он содержит секции: `version`, `updated`, `matchups_digest`, `external_digest`, `models`, `tasks`, `matchups_summary`, `elo_history`, `voided_history`, `external`
- **AND** каждая запись `models.<id>` содержит `added`, скопированный из `data/models.yaml` (пустая строка, если в реестре поля нет)
- **AND** каждая запись `models.<id>` содержит `developer`, `provider` и `harness`, скопированные из `data/models.yaml` (пустая строка, если поле не задано)
- **AND** `elo_history[0]` содержит `elo_a` и `elo_b`
- **AND** секция `matchups_index` отсутствует
- **AND** `tasks.T-001` не содержит поля `answers`
- **AND** `matchups_summary` содержит `total`/`applied`/`voided`/`tombstone`/`skipped`
- **AND** `voided_history` присутствует (пустой список, если аннулированных нет)

#### Scenario: Просмотр без сервера

- **WHEN** пользователь открывает `data/index.json` в редакторе
- **THEN** видит текущий ELO всех моделей и статистику
- **AND** историю матчей в match-centric формате

### Requirement: Обновление index.json

`data/index.json` SHALL пересчитываться при: записи вердикта через веб-UI,
добавлении модели через веб-UI, ручном запуске `python tools/elo.py`.
CLI-скрипты `register_model.py` / `archive_model.py` MUST NOT переписывать
`data/index.json` сами — свежесть восстанавливается лениво: `ensure_index` сервера
сверяет кэш через `is_index_stale` и пересчитывает при расхождении.

#### Scenario: Запись вердикта обновляет кэш

- **WHEN** через веб-UI записан вердикт
- **THEN** `data/index.json` перезаписывается с обновлённым ELO
- **AND** поле `updated` обновляется на сегодня

#### Scenario: Ленивое восстановление после CLI

- **WHEN** модель зарегистрирована через CLI и сервер стартует со старым кэшем
- **THEN** `ensure_index` обнаруживает расхождение набора моделей и пересчитывает кэш

### Requirement: Критерий устаревания кэша

`is_index_stale` SHALL считать кэш устаревшим если: `data/index.json` отсутствует
или не парсится; `matchups_digest` в кэше ≠ дайджесту текущего журнала (ловит любые правки, добавления и удаления строк журнала); `external_digest` в кэше отсутствует или ≠ дайджесту текущих снапшота AA и таблицы соответствий (ловит синхронизацию без перегенерации индекса); множество id моделей в кэше ≠ множеству id в `data/models.yaml`; метаданные модели (`name`, `developer`, `provider`, `harness`, `status`, `added`) в кэше ≠ реестру. Отдельной проверки числа записей НЕ существует — дайджест покрывает состав журнала полностью. Содержимое ответов, тексты задач и даты внутри вердиктов НЕ проверяются.

#### Scenario: Новый вердикт делает кэш устаревшим

- **WHEN** в `data/matchups/journal.jsonl` добавлена строка
- **THEN** `is_index_stale` возвращает True

#### Scenario: Правка added делает кэш устаревшим

- **WHEN** в `data/models.yaml` изменён `added` модели
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт копирует новое значение в `data/index.json`

#### Scenario: Правка классификации делает кэш устаревшим

- **WHEN** в `data/models.yaml` изменён `developer`, `provider` или `harness` модели
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт копирует новые значения в `data/index.json`

#### Scenario: Новый снапшот AA делает кэш устаревшим

- **WHEN** `data/external/aa_snapshot.json` или `data/external/aa_map.yaml` изменился после генерации кэша
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт записывает новый `external_digest` и секцию `external` по текущему снапшоту

#### Scenario: Актуальный кэш

- **WHEN** сервер стартует и дайджест журнала, дайджест внешнего контура, множество id и метаданные моделей сошлись
- **THEN** сервер использует кэш без пересчёта (мгновенный старт)

### Requirement: .gitignore

`.gitignore` SHALL исключать: `__pycache__/`, `*.pyc`, окружения, IDE-кэши,
ОС-мусор, `data/logs/*.pid`. `data/index.json` MUST NOT игнорироваться (коммитится). Статичный
`leaderboard.html` более не генерируется, поэтому `.gitignore` не SHALL
содержать специальных правил для него.

#### Scenario: Проверка .gitignore

- **WHEN** выполняется `git status`
- **THEN** `data/index.json` виден (не игнорируется)
- **AND** `__pycache__/` игнорируется
- **AND** `leaderboard.html` не упоминается в `.gitignore`

### Requirement: Масштаб хранилища

Хранилище SHALL быть рассчитано на: 1–10 задач, до 1000 моделей (до 1000 активных одновременно),
10 000–50 000 вердиктов. Маржинальная стоимость вердикта в кэше — ~0.31 КБ (одна
запись `elo_history`; агрегат `matchups_summary` от числа вердиктов не растёт).
Замер: ~44 КБ при 88 вердиктах; прогноз — ~3.5 МБ при 10 000 вердиктов. Полный
пересчёт при 10 000 вердиктов занимает <1 c (один проход, только stdlib).
Ответы — до ~50 KB каждый.

#### Scenario: Типичный объём

- **WHEN** 3 задачи, 10 моделей, 100 вердиктов
- **THEN** `data/index.json` ~48 КБ
- **AND** `data/answers/` ~30 файлов, журнал вердиктов — один файл `data/matchups/journal.jsonl`

#### Scenario: Целевой масштаб

- **WHEN** в реестре 1000 моделей и в журнале 10 000 событий
- **THEN** `data/index.json` — порядка 3.5 МБ
- **AND** дайджест журнала считается не дольше ~50 мс
- **AND** полный пересчёт занимает не более ~1 c

### Requirement: Файл настроек settings.yaml
`data/settings.yaml` SHALL хранить: `current_task` (id активной таски, подставляемой в форму вердикта) и `tasks` — отображение `id таски -> status` (`active` | `inactive`). Файл SHALL коммититься в git и MAY редактироваться вручную. При отсутствии файла SHALL применяться дефолты: активные таски — все `T-NNN`, обнаруженные в `data/tasks/` и среди значений `task` событий `data/matchups/journal.jsonl`; `current_task` — первая активная таска (лексикографически). При отсутствии `tasks`-записи для обнаруженной `T-NNN` таски она SHALL считаться активной. `general` не является допустимым значением `current_task` или ключа `tasks`.

#### Scenario: Сохранение настроек
- **WHEN** на странице `/settings` отмечены `T-001` и `T-002` как активные, текущая — `T-001`
- **THEN** `data/settings.yaml` содержит `current_task: T-001` и `tasks` со статусами `T-001: active`, `T-002: active`
- **AND** ключа `general` в файле нет

#### Scenario: Отсутствующий файл
- **WHEN** `data/settings.yaml` не существует, но есть `data/tasks/T-001-<slug>/task.md`
- **THEN** сервер работает с дефолтами: `T-001` активна, `current_task` = `T-001`
- **AND** `general` не добавляется

#### Scenario: Новая таска без записи
- **WHEN** в `data/matchups/journal.jsonl` появилось событие с `task: T-002`, отсутствующим в `data/settings.yaml`
- **THEN** `T-002` считается активной до явной отметки

