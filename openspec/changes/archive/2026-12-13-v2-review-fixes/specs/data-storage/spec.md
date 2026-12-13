# Spec Delta

## MODIFIED Requirements

### Requirement: Корень данных — data/
Все файлы данных SHALL храниться под директорией `data/` в корне репозитория: `data/models.yaml`, `data/index.json`, `data/external/` (снапшот AA, история снимков, состояние кандидатов discovery), `data/logs/` (runtime) (runtime). Код SHALL находиться в `tools/`, лаунчеры (`start.bat`, `stop.bat`, `launch.vbs`) — в корне. Файлы данных вне `data/` MUST NOT использоваться.

#### Scenario: Структура корня
- **WHEN** пользователь открывает корень репозитория
- **THEN** все данные прогонов находятся в `data/`
- **AND** в корне нет `tasks/`, `answers/`, `matchups/`, `models.yaml`, `settings.yaml`, `index.json`

### Requirement: Критерий устаревания кэша

`is_index_stale` SHALL считать кэш устаревшим если: `data/index.json` отсутствует
или не парсится; `external_digest` в кэше отсутствует или ≠ дайджесту текущего снапшота AA (ловит синхронизацию без перегенерации индекса); `version` кэша ≠ текущей схеме; `external.personal_index_version` ≠ текущей версии формулы; множество id в `external.models` не совпадает с множеством записей реестра; множество id моделей в кэше ≠ множеству id в `data/models.yaml`; метаданные модели (`name`, `added`) в кэше ≠ реестру.
#### Scenario: Новый вердикт делает кэш устаревшим

- **WHEN** журнал вердиктов вне приложения изменяется
- **THEN** `is_index_stale` от журнала не зависит: дайджеста журнала в критерии нет

#### Scenario: Правка added делает кэш устаревшим

- **WHEN** в `data/models.yaml` изменён `added` модели
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт копирует новое значение в `data/index.json`

#### Scenario: Правка классификации делает кэш устаревшим

- **WHEN** в `data/models.yaml` изменено `name` модели
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт копирует новое значение в `data/index.json`

#### Scenario: Новый снапшот AA делает кэш устаревшим

- **WHEN** `data/external/aa_snapshot.json` изменился после генерации кэша
- **THEN** `is_index_stale` возвращает True
- **AND** следующий пересчёт записывает новый `external_digest` и секцию `external` по текущему снапшоту

#### Scenario: Актуальный кэш

- **WHEN** сервер стартует и дайджест внешнего контура, множество id и метаданные моделей сошлись
- **THEN** сервер использует кэш без пересчёта (мгновенный старт)

#### Scenario: Неполная секция external делает кэш устаревшим

- **WHEN** в `external.models` отсутствует запись одной модели реестра
- **THEN** `is_index_stale` возвращает True

#### Scenario: Старая схема индекса устарела

- **WHEN** `version` в индексе не равна текущей схеме
- **THEN** `is_index_stale` возвращает True
