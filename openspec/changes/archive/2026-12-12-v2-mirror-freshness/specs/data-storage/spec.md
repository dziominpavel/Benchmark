# Spec Delta

## MODIFIED Requirements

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
