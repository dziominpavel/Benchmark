# Design: Полная зачистка ELO-инфраструктуры

## Контекст

Приложение V2 не читает ELO нигде: доска и профиль — внешний
рейтинг AA, зеркало собирает тот же индекс. Единственный
потребитель журнала — сам `generate_index()` в `tools/elo.py`
(replay ради полей, которые UI больше не показывает). Шаг 4
сознательно оставил этот код как архивную инфраструктуру;
теперь он удаляется целиком.

## Решения

### 1. Новый генератор индекса (схема v3)

`generate_index()` в `tools/elo.py` собирает:
- `version: 3`, `updated` (сегодня), `external_digest`;
- `models`: только метаданные из `data/models.yaml`
  (name/developer/provider/harness/added/status);
- `external`: `build_external_section(...)` без изменений.

`is_index_stale`: отсутствует/не парсится индекс, `external_digest`
не совпал, множество id или метаданные моделей расходятся с
`data/models.yaml`. Дайджеста журнала нет.
`run_check()`: только `is_index_stale` (сообщение «index.json
актуален»); `--check` CLI и генерация по умолчанию сохраняют
интерфейс для workflow sync-external и `ensure_index`.
`main()` печатает число моделей (без счётчиков вердиктов).

### 2. Что удаляется из `elo.py`

Функции replay/журнала/записи: `expected_score`, `k_factor`,
`round_elo`, `update_elo`, `matchup_sort_key`, `read_journal`,
`load_matchups`, `_canonical_journal_bytes`, `matchups_digest`,
`resolve_matchup_models`, `journal_lock`, `append_event`,
`next_matchup_id`, `_next_seq`, `_parse_verdict_date`,
`record_verdict`, `void_matchup`, `recalculate`,
`verify_snapshots`, `build_matchups_summary`, `collect_tasks_info`.
Функции покрытия/матрицы/флагов: `load_answer_flags`,
`save_answer_flags`, `get_coverage`, `get_run_progress`,
`get_answer_matrix` и их хелперы.
Функции настроек/тасков: `load_settings`, `save_settings`,
`known_tasks`, `active_tasks`, `is_task_active`,
`resolve_current_task`, `is_valid_task_id`.
Остаются: пути (`MODELS_PATH`, `INDEX_PATH`, `TASKS_DIR` удаляется
вместе с тасками), `load_models_yaml`, `generate_index`,
`save_index`, `_atomic_write_json`, `is_index_stale`, `run_check`,
CLI. `DEFAULT_ELO` удаляется (потребителей в UI не осталось;
`register_model` его не импортирует).

### 3. `data_cache.py`: ключ без журнала

`_JournalDigest` и вызов `elo.matchups_digest()` удаляются.
`data_key()` = (sha256 models.yaml, sha256 lookups.yaml,
`external_digest()` последним элементом — как сейчас для внешнего
контура). `ensure_index` в `server.py` перестаёт брать
`data_key()[0]` как дайджест журнала: свежесть индекса решает
`is_index_stale(idx)` (без аргумента `digest`), а мемо-инвалидация
по полному ключу работает как раньше. `control_file_paths`
больше не включает `answer_flags.yaml` и `settings.yaml`.

### 4. `server.py`: архивные функции и таски

Удаляются без вызовов после шагов 2–4: `get_recommendations`,
`format_reason`, `get_pair_task_verdicts`, `memo_coverage`,
`memo_run_progress`, `memo_answer_matrix`, `memo_rematch_count`,
`memo_task_model_games`, `get_task_progress`, `valid_queue_page`,
`memo_current_task`, `memo_known_tasks`, `memo_active_tasks`,
`get_task_info`, `find_task_dir`, `parse_task_md`,
`format_task_md` и связанные memo-билдеры (`_build_pair_scan` —
проверить потребителей при удалении; если только архивные
функции, уходит вместе с ними).
Настройки: карточка «Таски» и якорь `#tasks` удаляются; роут
`settings_page` перестаёт вычислять `tasks_list`,
`active_tasks_count`, `known_tasks_count`; POST-стаб `/settings`
удаляется. Роуты `/add_task`, `/add_task` POST, `/edit_task/<id>`
GET/POST, `/task/<id>/toggle`, `/task/<id>/current` удаляются
вместе с шаблонами ADD_TASK/EDIT_TASK и их компиляцией.
Импорты из `elo`/`register_task` чистятся по факту использований.

### 5. `render_helpers.py` и `export_web.py`

Из `render_helpers` удаляются хелперы без вызовов после удаления
`elo.py`-потребителей и архивных функций сервера: история
(`format_elo_history`, `merge_history_feed`), динамика
(`build_elo_svg`, `build_elo_series`, `build_elo_multiline_svg`,
`ELO_LINE_COLORS`), аналитика (`interval_groups`, `rating_page`,
`build_rating_svg`, `RATING_PAGE_SIZE`, `parse_lines_param`,
`parse_period_param`, `default_line_ids`, `resolve_lines*`,
`lines_warnings`, `group_summary`, `delta_leaders`,
`opposition_strength`), `compute_rating_momentum`,
`format_winrate`, `format_confidence`, `history_task_id`,
`plural_ru` — каждый проверяется grep по `tools/` (не тест).
Остаются: `format_external_score`, `get_model_detail` (профиль),
подписи/`format_model_caption`, пагинация, если используется.
`export_web.py`: остров моделей без ключей `e`/`g`.

### 6. Данные

- `data/index.json` перегенерируется схемой v3 (генератор шага 1).
- `data/settings.yaml` и `data/tasks/` (T-001) удаляются из
  репозитория; `load_settings` больше нет, файлы не нужны.
- `data/answers/` (gitignored) и `data/matchups/journal.jsonl`
  физически остаются, но код их не читает; удаление журнала из
  репозитория — не цель (архив V1 под тегом `elo-v1-final`).

### 7. Тесты

- Удаляются файлы: `test_elo.py`, `test_pairing.py`,
  `test_trends.py`, `test_migrate_journal.py`, `test_analytics.py`.
- `test_data_cache.py`: фикстуры `_temp_storage` перестают писать
  журнал/флаги/настройки тасков; тесты, assert'ившие ELO в индексе
  и дайджест журнала (`test_data_key_external_digest`,
  `test_key_changes_per_file` про журнал), переписываются под
  новый ключ (models/lookups/external).
- `test_export.py`: фикстуры без журнала; остров без `e`/`g`.
- `test_perf.py`: сетап строит 1000 моделей без синтетических
  вердиктов; кейсы `record_verdict` и журнала заменены замером
  `generate_index()`; бюджеты страниц те же.

### 8. Документация

`docs/app-*.md`: раздел 11 — фаза 2 завершена, остался шаг 5
(публикация); упоминания журнала как источника индекса убрать.
`docs/personal-index.md`: если есть фраза про генерацию индекса
из журнала — поправить на реестр+снапшот. CHANGELOG [Unreleased]:
пункт (**Изменено**) про удаление ELO-инфраструктуры.

## Проверка

- Полный оставшийся набор: `test_external`, `test_data_cache`,
  `test_export`, `test_perf` (BENCH_PERF_FACTOR=2) — зелёные.
- `tools/elo.py --check` exit 0 на перегенерированном индексе;
  повторный запуск генератора не меняет файл кроме `updated`.
- Экспорт зеркала не меняет `data/index.json` (хэш до/после);
  `git status` по `data/` — только запланированные удаления
  (`settings.yaml`, `tasks/`) и новый `index.json`.
- `openspec validate --all`, `scripts/check-version.py` — exit 0.
