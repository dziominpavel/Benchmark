# data-storage Specification

## Purpose
Гибридное хранение MVP: файлы — source of truth (коммитятся в git),
`index.json` — генерируемый кэш для просмотра рейтинга без сервера.

## Requirements
### Requirement: Корень данных — data/
Все файлы данных SHALL храниться под директорией `data/` в корне репозитория: `data/models.yaml`, `data/lookups.yaml`, `data/index.json`, `data/external/` (снапшот AA, карта соответствий, история снимков), `data/logs/` (runtime). Код SHALL находиться в `tools/`, лаунчеры (`start.bat`, `stop.bat`, `launch.vbs`) — в корне. Файлы данных вне `data/` MUST NOT использоваться.

#### Scenario: Структура корня
- **WHEN** пользователь открывает корень репозитория
- **THEN** все данные прогонов находятся в `data/`
- **AND** в корне нет `tasks/`, `answers/`, `matchups/`, `models.yaml`, `settings.yaml`, `index.json`
### Requirement: Source of truth — файлы
Исходные данные SHALL храниться в файлах: `data/models.yaml` (реестр моделей), `data/lookups.yaml` (справочники), `data/external/aa_snapshot.json` (снапшот AA), `data/external/aa_map.yaml` (таблица соответствий), `data/external/aa_history.jsonl` (история снимков). Файлы `data/models.yaml`, `data/lookups.yaml`, `data/external/*` и `data/index.json` SHALL коммититься в git.
#### Scenario: Ответ не попадает в git

- **WHEN** система работает
- **THEN** подсистемы ответов и вердиктов не существует: каталогов `data/answers/` в git нет

#### Scenario: Git diff вердикта

- **WHEN** пользователь открывает приложение
- **THEN** журнала вердиктов в данных приложения нет: `data/matchups/` не используется

#### Scenario: Git diff настроек

- **WHEN** пользователь сохраняет настройки через `/settings`
- **THEN** git diff показывает изменённый `data/models.yaml` или `data/lookups.yaml`
- **AND** файла `data/settings.yaml` не существует

#### Scenario: Git diff справочников
- **WHEN** координатор добавляет значение в секции «Справочники»
- **THEN** git diff показывает изменённый `data/lookups.yaml`
### Requirement: Кэш — index.json

`data/index.json` SHALL содержать: `version` (=3), `updated` (YYYY-MM-DD), `external_digest` (sha256 канонических байтов снапшота AA и таблицы соответствий), `models` (имя, developer, provider, harness, дата регистрации `added`, статус), секцию `external`. Поля ELO (`elo`, `games`, `wins`, `losses`, `draws`), секции `elo_history`, `voided_history`, `matchups_summary`, `matchups_digest` и `tasks` MUST NOT присутствовать. Файл SHALL коммититься в git для просмотра рейтинга без запуска сервера.
#### Scenario: Структура index.json

- **WHEN** `data/index.json` сгенерирован
- **THEN** он содержит секции: `version`, `updated`, `external_digest`, `models`, `external`
- **AND** каждая запись `models.<id>` содержит `added`, скопированный из `data/models.yaml` (пустая строка, если в реестре поля нет)
- **AND** каждая запись `models.<id>` содержит `developer`, `provider` и `harness`, скопированные из `data/models.yaml` (пустая строка, если поле не задано)
- **AND** полей `elo`/`games`/`wins`/`losses`/`draws` и секций `elo_history`/`voided_history`/`matchups_summary`/`tasks` нет

#### Scenario: Просмотр без сервера

- **WHEN** пользователь открывает `data/index.json` в редакторе
- **THEN** видит реестр моделей и секцию внешнего рейтинга AA
- **AND** истории матчей и ELO-статистики в файле нет
### Requirement: Обновление index.json

`data/index.json` SHALL пересчитываться при:
добавлении модели через веб-UI, ручном запуске `python tools/elo.py`, синхронизации внешнего контура.
CLI-скрипты `register_model.py` / `archive_model.py` MUST NOT переписывать
`data/index.json` сами — свежесть восстанавливается лениво: `ensure_index` сервера
сверяет кэш через `is_index_stale` и пересчитывает при расхождении.

#### Scenario: Запись вердикта обновляет кэш

- **WHEN** через веб-UI добавлена модель
- **THEN** `data/index.json` перезаписывается с новой моделью реестра
- **AND** поле `updated` обновляется на сегодня

#### Scenario: Ленивое восстановление после CLI

- **WHEN** модель зарегистрирована через CLI и сервер стартует со старым кэшем
- **THEN** `ensure_index` обнаруживает расхождение набора моделей и пересчитывает кэш
### Requirement: Критерий устаревания кэша

`is_index_stale` SHALL считать кэш устаревшим если: `data/index.json` отсутствует
или не парсится; `external_digest` в кэше отсутствует или ≠ дайджесту текущих снапшота AA и таблицы соответствий (ловит синхронизацию без перегенерации индекса); множество id моделей в кэше ≠ множеству id в `data/models.yaml`; метаданные модели (`name`, `developer`, `provider`, `harness`, `status`, `added`) в кэше ≠ реестру.
#### Scenario: Новый вердикт делает кэш устаревшим

- **WHEN** журнал вердиктов вне приложения изменяется
- **THEN** `is_index_stale` от журнала не зависит: дайджеста журнала в критерии нет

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

- **WHEN** сервер стартует и дайджест внешнего контура, множество id и метаданные моделей сошлись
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

Хранилище SHALL быть рассчитано на: до 1000 моделей (до 1000 активных одновременно)
и снапшот AA с историей снимков. Полный пересчёт `index.json` при 1000 моделях
занимает <1 c (один проход, только stdlib).

#### Scenario: Типичный объём

- **WHEN** в реестре 10 моделей
- **THEN** `data/index.json` — десятки килобайт

#### Scenario: Целевой масштаб

- **WHEN** в реестре 1000 моделей
- **THEN** `data/index.json` — порядка долей мегабайта со встроенными оценками AA
- **AND** полный пересчёт занимает не более ~1 c
