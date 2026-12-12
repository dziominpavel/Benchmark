# Proposal: Полная зачистка ELO-инфраструктуры (V2, финальный кодовый шаг)

## Why

После шагов 2–4 и чистки интерфейса приложение V2 полностью живёт на
внешнем рейтинге AA, но `tools/elo.py` всё ещё переигрывает журнал
вердиктов при каждой генерации `index.json`, а индекс тащит
ELO-поля (`elo_history`, `voided_history`, `matchups_summary`,
`matchups_digest`, per-model `elo/games/wins/losses/draws`).
Вокруг этого мёртвого контура живут архивные функции в `server.py`
(рекомендации, покрытие, матрица), хелперы в `render_helpers`,
реестр тасков с T-001 и пять тест-наборов. Этот change доводит
код и данные до целевого V2: генератор индекса без журнала,
никаких тасков, никаких ELO-структур.

## What Changes

- `tools/elo.py` становится генератором индекса без журнала:
  `generate_index()` собирает только реестр моделей и секцию
  `external`; `version` индекса — 3; полей `matchups_digest`,
  `tasks`, `matchups_summary`, `elo_history`, `voided_history` и
  per-model `elo/games/wins/losses/draws` больше нет.
- Удаляются из `elo.py`: replay (`recalculate`, `verify_snapshots`,
  `_replay_state`), чтение журнала (`read_journal`, `load_matchups`,
  `matchups_digest`, lock/append), запись вердиктов
  (`record_verdict`, `void_matchup`, `next_matchup_id`), покрытие
  и матрица (`get_coverage`, `get_run_progress`, `get_answer_matrix`,
  `load/save_answer_flags`), настройки и таски (`load/save_settings`,
  `known_tasks`, `active_tasks`, `is_task_active`,
  `resolve_current_task`, `is_valid_task_id`, `collect_tasks_info`),
  ELO-математика (`expected_score`, `k_factor`, `update_elo`).
- `is_index_stale` больше не смотрит журнал: критерий — отсутствие/
  непарсибельность индекса, `external_digest`, множество id и
  метаданные моделей. `--check` проверяет только актуальность
  индекса (без целостности журнала).
- `tools/data_cache.py`: дайджест журнала (`_JournalDigest`,
  `matchups_digest`) удалён из ключа; ключ = контрольные файлы
  (models.yaml, lookups.yaml) + `external_digest` последним
  элементом. `answer_flags.yaml` из контрольных файлов уходит.
- `tools/server.py`: удаляются архивные функции без вызовов
  (`get_recommendations`, `format_reason`, `get_pair_task_verdicts`,
  memo-обёртки покрытия/матрицы/прогресса, `get_task_progress`,
  `valid_queue_page`, `memo_rematch_count`, `memo_task_model_games`,
  `memo_current_task`/`memo_known_tasks`/`memo_active_tasks`),
  настройки перестают считать покрытие; `ensure_index` сверяет
  свежесть без позиционного `[0]`-дайджеста.
- Таски удаляются целиком: карточка «Таски» в настройках, роуты
  `/add_task`, `/edit_task/<id>`, `/task/<id>/toggle`,
  `/task/<id>/current`, шаблоны ADD_TASK/EDIT_TASK,
  `tools/register_task.py`, `data/settings.yaml`,
  каталог `data/tasks/` (включая T-001; данные сохранены под
  тегом `elo-v1-final` и в git-истории). POST-роут `/settings`
  (стаб-редирект) удаляется вместе с формами тасков.
- `tools/render_helpers.py`: удаляются ELO/история/аналитика-хелперы
  без вызовов (`format_elo_history`, `merge_history_feed`,
  `build_elo_svg`, momentum, interval_groups/rating_page/
  build_rating_svg, разбор линий, `build_elo_series`,
  `build_elo_multiline_svg`, `group_summary`, `delta_leaders`,
  `opposition_strength`); остаются форматирование подписей,
  внешней оценки и пагинация, если ещё используются.
- `tools/migrate_journal.py` удаляется (миграция журнала не нужна).
- `tools/export_web.py`: остров моделей без ключей `e`/`g`;
  `mirror.js` уже не читает их после чистки.
- Тесты: удаляются `test_elo.py`, `test_pairing.py`, `test_trends.py`,
  `test_migrate_journal.py`, `test_analytics.py`. В
  `test_data_cache.py`/`test_export.py`/`test_perf.py` фикстуры
  перестают писать журнал и флаги; perf-сетап строит реестр без
  синтетических вердиктов, кейсы `record_verdict`/`run_check`
  переписаны под новый генератор.
- Данные: `data/matchups/journal.jsonl` остаётся файлом на диске
  как архив (генератор его не читает); `data/index.json`
  перегенерируется новой схемой; `data/settings.yaml` и
  `data/tasks/` удаляются из репозитория.
- Спеки: `task-management` уходит целиком; `data-storage`,
  `leaderboard-ui`, `model-registry`, `static-mirror` подрезаны
  под индекс без журнала и без тасков.
- Документация: `docs/app-*.md` (раздел 11 — фаза 2 завершена,
  дальше только публикация), `docs/personal-index.md` (генерация
  индекса без журнала, если упоминается), CHANGELOG.

## Capabilities

### Modified Capabilities

- `data-storage`: индекс v3 без журнала и тасков; критерий
  устаревания без дайджеста журнала; источник истины — реестр,
  справочники и внешний контур; требование о `settings.yaml` удалено.
- `leaderboard-ui`: настройки без плашки «Таски» и её сценариев.
- `model-registry`: без стартового ELO и ELO-требования; архивация
  без упоминаний вердиктов.
- `static-mirror`: экспорт без ELO-части кэша.

### Removed Capabilities

- `task-management` — главная спека удаляется целиком
  (`retire_capabilities: true`).

### New Capabilities

Нет.

## Impact

- `tools/elo.py` сжимается с ~1470 до ~400 строк (реестр, индекс,
  внешний контур, CLI); `tools/server.py` теряет ~600 строк
  архивных функций; `tools/render_helpers.py` — основную массу
  ELO-хелперов.
- `data/index.json` перегенерируется (схема v3); workflow
  sync-external вызывает тот же `tools/elo.py` без изменений
  интерфейса CLI (`--check` и генерация).
- Риск: `data_key()[0]` позиционная ловушка — `ensure_index`
  переводится на именованный доступ к дайджесту внешнего контура
  в том же change.
- Тесты на журнал в фикстурах (`_temp_storage` пишет journal/flags)
  упрощаются до моделей/справочников; наборы, не зависящие от
  журнала, не меняются.
