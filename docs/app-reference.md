# Benchmark — справочное описание приложения (уровень 3: максимально подробно)

Полное описание текущего состояния приложения (после шага 1 фазы 2
V2, до перестройки главной). Структура разделов совпадает с
`docs/app-overview.md` (уровень 1) и `docs/app-guide.md` (уровень 2);
здесь каждый пункт развёрнут до полей файлов, формул с примерами,
полных перечней роутов, экранов и проверок. Математика Personal
Index с первоисточниками: `docs/personal-index.md`. Нормативное
поведение: `openspec/specs/*/spec.md` (14 capability).

## 1. Суть приложения

### 1.1. Что такое Benchmark

- Личный (single-user) инструмент ранжирования LLM-моделей под стек
  владельца. Пользователь один; мультитенантности, авторизации и
  публичного API записи нет.
- Историческая идея (V1): качество модели измерять попарно — два
  ответа на одну задачу, судья выбирает лучший, победитель получает
  ELO. Эталон — реальный код приложения владельца (VoiceMind), а не
  синтетические тесты: задача T-001 «поиск багов в RecurrenceCalculator».
- Текущая идея (V2): главный рейтинг — **Personal Index**, детерминированная
  взвешенная сумма девяти публичных подоценок Artificial Analysis
  (AA) на один effort модели, с весами под стек владельца. Обновляется
  автоматически ежедневно; ручных прогонов не требует.
- Критерий приёмки V2: автоматизация и свежесть. Новая модель AA
  появляется на доске после пополнения таблицы соответствий одной
  строкой `aa_map.yaml` и ближайшего sync.
- Потребитель интерфейса — владелец: локальная консоль для работы и
  статическое зеркало на витрине «Мои приложения» — для просмотра.
  Основной интерфейс по факту — зеркало (выложено в интернет).

### 1.2. Границы системы

- Внутри: реестр моделей, забор и расчёт внешнего рейтинга, живой
  веб-интерфейс, статический экспорт, старый ручной контур (LEGACY),
  тесты, OpenSpec-спеки, GitHub Actions автоматика.
- Снаружи: провайдер данных AA (публичные страницы
  artificialanalysis.ai, без ключа), витрина `dziominpavel.github.io`
  (собирает зеркало из GitHub-версии репозитория), GitHub (хостинг
  репозитория после публикации; до неё — только локально).
- Не хранится: цены моделей (публичные страницы их отдают, но
  контракт снапшота их не пишет), тексты ответов A/B в git (лежат
  локально в `data/answers/`, вне репозитория), секреты (ключ API
  скрапинг-провайдеру не нужен; секрет витрины — только в GitHub Secrets).

## 2. Как устроено в целом

### 2.1. Компоненты и их роли

| Компонент | Файл | Роль |
|---|---|---|
| Консоль | `tools/server.py` | Flask, роуты + HTML-шаблоны в коде; главная, профиль, история, аналитика, настройки, формы, экспорт CSV/JSON |
| Рендер-хелперы | `tools/render_helpers.py` | Форматирование чисел/дат/интервалов, `format_external_score` («нет данных AA» на null) |
| Движок индекса | `tools/elo.py` | Журнал, реплей ELO, генерация `data/index.json`, `--check`, реестр/настройки/справочники |
| Внешний рейтинг | `tools/external_rating.py` | Расчёт Personal Index и секция `external` без сети; снапшот/карта/история; дайджесты; канонизация байтов. Листовой модуль: его импортируют elo, sync_aa, server, data_cache |
| Синхронизация AA | `tools/sync_aa.py` | Забор публичных страниц AA, валидация, заморозка ушедших, запись снапшота и истории |
| Memo-слой | `tools/data_cache.py` | Кэш производных консоли по ключу-дайджесту входов; `ensure_index` |
| Зеркало | `tools/export_web.py` | Статический слепок: страницы, JSON-острова, шаблоны архива, проверки целостности вывода |
| Клиент зеркала | `tools/static/js/mirror.js` | Фильтры/поиск/сортировка слепка по островам (сортировка строк, перенумерация мест, раскрытие архива) |
| Живой поиск | `tools/static/js/live-search.js` | Поиск на главной/истории живой консоли |
| Запись вердиктов | `tools/record_verdict.py` | CLI записи вердикта в журнал (LEGACY) |
| Регистрация | `tools/register_model.py` | CLI добавления модели в реестр |
| Справочники | `tools/lookups.py` | Чтение/письмо `data/lookups.yaml` |
| CI | `.github/workflows/ci.yml` | Тесты, perf-бюджеты, `--check`, версия, OpenSpec |
| Sync | `.github/workflows/sync-external.yml` | Ежедневный sync AA + генерация индекса + коммит |
| Notify | `.github/workflows/notify-store.yml` | Dispatch витрине при push в main по `tools/**`, `data/**` и тегах `v*` |

### 2.2. Потоки данных

1. **Консоль (живой режим)**: запрос → `ensure_index()` (memo по
   `data_key()`) → при устаревании `generate_index()` + запись
   `index.json`. Главная и профиль дополнительно пересчитывают
   `external` из снапшота на каждый запрос (`build_external_section`
   по текущему снимку) — свежесть внешнего рейтинга в консоли не
   зависит от файла индекса.
2. **Зеркало**: `export_web.main()` ставит read-only режим, берёт
   `server.ensure_index()` (устаревший индекс считается в памяти,
   файл не пишется), сохраняет страницы test-client'ом, вырезает
   write-элементы postprocess'ом, вкладывает JSON-острова, пишет
   файлы в `--out`. Сеть для внешнего рейтинга не используется.
3. **Sync**: `sync_aa.main()` → fetch страниц → валидация → снимок +
   история → workflow: `elo.py` → коммит трёх файлов одним коммитом.
4. **Витрина**: `notify-store` dispatch → витрина клонирует репозиторий,
   запускает `python tools/export_web.py --out <каталог>`, копирует
   `data/index.json` рядом со страницей (дата карточки — из `updated`).

### 2.3. Инвалидация и свежесть

- `data_key()` = (дайджест журнала, sha256 каждого управляющего файла
  models/flags/settings/lookups, внешний дайджест последним
  элементом). Позиция `[0]` — журнальный дайджест; на неё опирается
  `server.py` (`is_index_stale(idx, digest=data_key()[0])`),
  поэтому внешний дайджест дописывается в конец кортежа.
- `is_index_stale(idx, digest)`: устарел, если индекс отсутствует/
  не парсится, `matchups_digest` ≠ текущему дайджесту журнала,
  `external_digest` отсутствует или ≠ текущему, множество id ≠
  реестру, метаданные моделей ≠ реестру.
- Гранулярность: правка любого из входов видна следующему запросу;
  дольше одного запроса устаревших ответов не бывает.

### 2.4. Режимы запуска

- Живой: `uv run python tools/server.py` (пишет индекс при устаревании).
- Read-only слепок: `READ_ONLY` в конфиге Flask (ставит экспорт):
  POST-формы и write-ссылки скрыты/инертны, индекс не перезаписывается.
- CLI генерации: `uv run python tools/elo.py` — пишет `data/index.json`;
  `--check` — только проверка (exit 0/1).
- Синхронизация: `uv run python tools/sync_aa.py [--skip-if-unchanged]
  [--map P] [--snapshot P] [--history P] [--timeout S]`.

## 3. Откуда берутся данные

### 3.1. `data/models.yaml` (реестр, источник истины моделей)

- 57 записей. Поля записи: `id` (стабильный slug, ключ), `name`,
  `developer`, `provider`, `harness`, `version`, `added` (дата),
  `status` (`active`/`archived`).
- Парсится самописным парсером (`elo.load_models_yaml`), не PyYAML:
  чувствителен к формату (inline-комментарии после id и кавычки в id
  ломают разбор — известная особенность формата, спека model-registry).
- ELO в реестре не хранится (только производно в индексе).

### 3.2. `data/external/aa_snapshot.json` (снапшот AA)

Структура:

```json
{
  "fetched_at": "2026-12-11T20:35:29.016780+00:00",
  "aa_index_version": "5.0.2",
  "source": {"provider": "web_scrape", "tier": "public_pages",
             "url_template": "https://artificialanalysis.ai/models/{slug}"},
  "models": {
    "<aa_slug>": {
      "effort_used": "max",
      "aa_index": 49,
      "evaluations": {
        "aa_briefcase": 1666.0, "automation_bench": 59.4, "gdp_pdf": 26.2,
        "frontier_code": 31.4, "terminal_bench": 53.5,
        "terminal_bench_science": 43.3, "critpt_hard": 52.5,
        "omniscience_accuracy": 68.4, "omniscience_non_hallucination": 29.96,
        "hle_diamond": 60.1
      }
    }
  }
}
```

- 15 моделей AA; запись пишется атомарно (tmp + replace).
- Обычные записи версии не несут (версия — верхнего уровня);
  замороженные дополнительно: `frozen: true`, `last_seen_at`,
  своя `aa_index_version`.
- Секретов нет: ни ключа API, ни заголовков авторизации.

### 3.3. `data/external/aa_map.yaml` (таблица соответствий)

- Формат: `models: {<id реестра>: {aa_slug: <slug> [, effort: <...>]} }`.
- Сейчас 18 строк соответствий на 15 slug AA (несколько записей
  реестра делят один slug: deepseek-v4-1-flash-1017 — две записи,
  kimi-k3 — три, qwen3-8-max — две).
- Поле `effort` скрапинг-провайдером не используется (effort берётся
  со страницы); зарезервировано под API-провайдер.
- Сознательно без соответствия (комментарии в файле):
  композит из двух моделей (одного slug не существует); запись с
  effort Low при headline Max страницы AA; запись без уточнения
  версии до 1017; запись, чья страница AA не отдаёт FrontierCode-AA 2.0.
- Отсутствующий slug в ответе источника при fetch — не «нет данных»,
  а событие заморозки/ошибки (см. 4.2); автоматический подбор по имени
  запрещён спекой (только отчёт-подсказка оператору в sync).

### 3.4. `data/external/aa_history.jsonl` (история)

- Append-only; строка = успешный sync с изменившейся fetch-частью:
  `{"fetched_at", "aa_index_version", "models": {slug: запись без
  замороженных полей}}`.
- Сид: первая строка из снимка 2026-12-11 при внедрении (2026-12-12).
- Загрузчик последнего значения сканирует весь файл и берёт последнее
  вхождение по slug (поздние строки ушедшую модель не содержат);
  битые/не-object строки пропускаются и загрузчиком, и append'ом;
  append сравнивает с последней валидной строкой с dict-`models`.
- В дайджест свежести история не входит (замороженные записи уже в
  снимке; растущий файл на каждый запрос не хэшируется).

### 3.5. `data/index.json` (производный индекс)

- Поля верхнего уровня: `version` (=2), `updated` (дата),
  `matchups_digest`, `external_digest`, `models`, `tasks`,
  `matchups_summary`, `elo_history`, `voided_history`, `external`.
- `models.<id>`: name/developer/provider/harness/added/status +
  elo/games/wins/losses/draws.
- `external`: `personal_index_version`, `aa_index_version`,
  `fetched_at`, `models.<id>` = {personal, categories{coding,
  knowledge, general}, aa_index, effort_used, briefcase_norm,
  frozen, last_seen_at, aa_index_version}.
- Без снапшота секция присутствует пустой (`fetched_at` = null,
  значения null) и ELO-часть не страдает. Неизвестная версия AA в
  карте весов — null-personal без падения генерации.
- Покрытие сейчас: 57 моделей, Personal числовой у 18, замороженных 0.

### 3.6. LEGACY-данные

- `data/matchups/journal.jsonl` — события: вердикты (model_a/b,
  winner a/b/draw?, task, seq, recorded_at, снапшоты ELO до/после) и
  tombstone-аннулирования (`void_of`). Последний seq 1432.
- `data/tasks/T-001-.../task.md` — постановка задачи; ответы моделей
  лежат локально в `data/answers/` (вне git), матрица применений —
  `data/answer_flags.yaml`.
- `data/settings.yaml` — `current_task` и статусы тасков.

## 4. Как работает автоматика

### 4.1. Ежедневный sync (workflow `sync-external`)

- Cron `17 5 * * *` UTC + ручной `workflow_dispatch`; concurrency-группа
  без cancel-in-progress (два sync не пересекаются).
- Шаг sync: `uv run python tools/sync_aa.py --skip-if-unchanged`.
- Шаг коммита: если `git diff` по снапшоту и истории пуст — выход 0;
  иначе `uv run python tools/elo.py`, `git add` трёх файлов, коммит
  `chore(external): обновить снапшот AA и индекс`, push от
  `github-actions[bot]`. Коммит-хуков нет, трейлеров нет.

### 4.2. Классификация fetch в `sync_aa`

| Ситуация | Поведение |
|---|---|
| Страница отдала валидные данные версии `5.0.2` | Запись в снимок; canary клемпа Briefcase — WARNING в stderr, sync не останавливается |
| HTTP 404/410 по slug | Кандидат на заморозку: последнее значение из прошлого снимка (с сохранением исходных `last_seen_at`/версии, если запись уже заморожена), иначе из истории |
| HTTP 404/410 и значения нигде нет | Фатально: ошибка с именем slug и записей реестра, снимок не пишется |
| Все slug ушедшие (fetch-часть пуста) | Фатально: пустой набор не перезаписывает снимок |
| Прочие HTTP (403 и т.п.), сеть, ошибки парсинга (нет подоценки/индекса/версии) | Фатально как раньше: exit 1, старый снимок цел |
| Версия AA ≠ закреплённой `5.0.2` | Фатально (fail-closed): в stderr ожидаемая и фактическая версии и инструкция обновить pin после ревью |
| Лишняя подоценка в ответе | Ошибка валидации (ожидаемые ключи — замкнутое множество из 10) |

- `--skip-if-unchanged`: сравнение моделей и версии с прошлым
  снимком; `fetched_at` в счёт не идёт; unchanged — ни снимок, ни
  история не пишутся. Переход в заморозку при тех же fetch-данных
  считается изменением (замороженная запись отличается) и пишется
  один раз; повторный sync ушедшей модели изменений не плодит и
  `last_seen_at` не сдвигает.
- Подменённые/удалённые вручную прошлые снимки: fallback заморозки
  идёт в историю; повреждённый JSON прошлого снимка — WARNING в лог
  sync и заморозка только из истории.

### 4.3. Свежесть зеркала

- Консоль: внешний рейтинг пересчитывается на запрос из снимка —
  свеж всегда; индексная вода (`ensure_index`) инвалидируется
  журнальным и внешним дайджестами.
- Зеркало: остров моделей и страницы берутся из актуального индекса;
  при расхождении `external_digest` индекс пересчитывается в памяти
  (`_load_index` в read-only режиме не пишет файл).
- Витрина: push триггерит пересборку; до первого push Benchmark
  (фаза 1 ещё не запушена) онлайн остаётся старая версия.
- Проверка `elo.py --check` в CI ловит отставание индекса от снапшота/карты.

## 5. Как считаются рейтинги

### 5.1. Personal Index (p1)

Веса владельца (`PERSONAL_WEIGHTS`, сумма 100):

| Подоценка AA | Ключ | Вес |
|---|---|---|
| FrontierCode-AA 2.0 | frontier_code | 30 |
| Terminal-Bench 4.1 | terminal_bench | 20 |
| AA-Briefcase v1.1 (нормировка) | aa_briefcase | 25 |
| AutomationBench-AA | automation_bench | 5 |
| GDP.pdf | gdp_pdf | 5 |
| AA-Omniscience Accuracy | omniscience_accuracy | 5 |
| AA-Omniscience Non-Hallucination | omniscience_non_hallucination | 10 |
| HLE-Diamond | hle_diamond | 0 |
| Terminal-Bench-Science 0.1 | terminal_bench_science | 0 |
| CritPt v2 Hard Subset | critpt_hard | 0 |

Официальные веса Intelligence Index для residual (`OFFICIAL_WEIGHTS_BY_AA_VERSION["5.0.2"]`):
aa_briefcase 0.15, automation_bench 0.05, gdp_pdf 0.05,
frontier_code 0.15, terminal_bench 0.10, terminal_bench_science 0.15,
critpt_hard 0.10, omniscience_accuracy 0.10,
omniscience_non_hallucination 0.05, hle_diamond 0.10 (сумма 1.00).

- `briefcase_norm = clip((aa_index − Σ w_i·score_i по остальным 8 подоценкам) / 0.15, 0, 100)`.
  Пример из спеки: индекс 65, сумма остальных 55.12 →
  (65 − 55.12)/0.15 ≈ 65.9. Реальные примеры: Fable 5.2 — personal
  56.49 при индексе 65; DeepSeek V4.1 Flash 1017 — personal 37.40
  при индексе 32.
- `personal = Σ PERSONAL_WEIGHTS[k]·score_k / 100` по всем 10 ключам
  (Briefcase после нормировки).
- Категории (ренормализация в 0–100): Coding = 0.6·frontier_code +
  0.4·terminal_bench; Knowledge = (25·briefcase_norm + 5·automation +
  5·gdp)/35; General = (5·accuracy + 10·non_hallucination)/15.
- Effort: старший доступный целиком (max > xhigh > high > medium >
  low); mixing effort внутри вектора запрещён; `effort_used` пишется.
- Null-политика: любая отсутствующая подоценка, null индекс или
  версия AA вне карты весов → personal и зависящие категории null,
  импутация нулями/средними запрещена. Неожиданный лишний ключ —
  ошибка валидации sync'а, но не null в генераторе.
- Версия записи: `record.aa_index_version or snapshot.aa_index_version`
  (обычные записи своей версии не несут). Замороженная считается по
  весам своей версии; после перехода AA на новую версию она не
  пересчитывается молча по новой формуле.
- `aa_version` — обязательный аргумент расчёта (без дефолта): дефолт
  закреплённой версией молча посчитал бы замороженную по чужим весам.
- Хранение float без округления; отображение — 1 знак.
- Версионирование: `PERSONAL_INDEX_VERSION = "p1"`; смена своих весов
  = бамп p2 отдельным изменением. Закреплённая версия AA
  `EXPECTED_AA_INDEX_VERSION = "5.0.2"` обязана присутствовать ключом
  в карте официальных весов (тест проверяет).

### 5.2. ELO (LEGACY)

- Старт: elo=1200, games/wins/losses/draws=0 (`DEFAULT_ELO`).
- Ожидание: `E_A = 1/(1+10^((R_B−R_A)/400))`, `E_B = 1−E_A`
  (1200 vs 1200 → 0.50/0.50; 1300 vs 1100 → 0.76/0.24).
- Обновление: `R′ = R + K·(S−E)`, S ∈ {1, 0.5, 0}; K по числу личных
  игр модели: <10 → 40, 10–30 включительно → 32, >30 → 24; K свой у
  каждого участника пары. Итог округляется к целому.
- Реплей: события журнала в порядке `seq`; применённые вердикты
  двигают рейтинги, voided исключаются парой verdict+tombstone;
  снапшоты before/after сверяются в `--check` (`verify_snapshots`).
- Производные UI: винрейт = победы/игры; интервал ±400/√games;
  тренд за 10 личных игр (стрелки при заметном движении, иначе пусто/
  пояснение); места — по убыванию ELO активного пула, тай-брейк id;
  медали топ-3; архивные модели вне активного пула.

### 5.3. Сортировки доски

- По умолчанию (без параметров) — место по ELO убыванию (фаза 1).
- Сортируемые колонки: место, имя, ELO, игры, винрейт, тренд,
  Personal/Coding/Knowledge/General; параметры `sort`/`dir` в URL;
  сортировка переупорядочивает только видимые строки — места, медали
  и индикаторы не пересчитываются.
- Внешние колонки: `null` последними при обоих направлениях,
  отображаются «нет данных AA»; замороженный Personal числовой и
  сортируется на общих правилах (подпись «ушла из AA» порядок не меняет).
- В зеркале: заголовки без ссылок сортировки, сортировка — клиентская
  по острову (числовые nulls-safe правила те же).

## 6. Страницы и сценарии

Шапка навигации (capability console-shell): «Рейтинг» `/`,
«История» `/history`, «Аналитика» `/stats`, «Настройки` `/settings`
+ кнопка темы; sticky, на всех страницах incl. формы; хлебные крошки
везде кроме главной.

| Роут | Назначение |
|---|---|
| `GET /` | Главная доска: таблица, фильтр-блок, поиск, sidebar (форма вердикта, рекомендации, прогресс), секция архивных |
| `GET /model/<id>` | Профиль: место/тренд, ELO-график SVG, последний матч, покрытие по таскам, метаданные, блок внешнего рейтинга, H2H + личные встречи (поиск/сортировка) |
| `GET /history` | Лента вердиктов: фильтры task/from/to/outcome/pair, только voided, include_voided, постраничность, якоря `v-<seq>` (LEGACY) |
| `GET /history/results` | Фрагмент живого поиска истории |
| `GET /task/<id>`, `/task/<id>/md` | Страница задачи: шапка/прогресс, список вердиктов; md — текст постановки |
| `GET /stats` | Аналитика (LEGACY): карточки «Рейтинг», «Динамика ELO», «Разработчики/провайдеры/харнессы», «Взлёты и падения», «Сила оппозиции»; фильтр пула, постраничность 50 |
| `GET /stats/models/resolve` | Живая проверка списка моделей карточки «Динамика ELO» |
| `GET /settings` | Настройки: модели, таски, справочники, очередь рекомендаций, аннулирования, «О консоли» (версия/дата сборки) |
| `GET/POST /add`, `/add_model` | Добавление модели (форма/действие) |
| `GET/POST /edit/<id>` | Редактирование модели (incl. developer/provider/harness) |
| `GET /add_task`, `/edit_task/<id>`, toggle/current | Таски: создание, правка, активность, текущая задача |
| `POST /verdict`, `/verdict/void` | Запись вердикта / аннулирование с причиной (LEGACY) |
| `POST /lookups/add|promote|rename|delete` | Справочники (LEGACY-обвязка реестра) |
| `POST /answer_flags` | Матрица ответов (LEGACY) |
| `GET /export/rating.csv|json` | Выборка доски файлом (UTF-8 BOM, `;`, метаданные в JSON) |
| `GET /export/history.csv|json` | Выборка истории файлом |

Карточки аналитики (LEGACY, на момент написания): «Рейтинг» — пул по
убыванию ELO с интервалами и группами неразличимых мест «≈»;
«Динамика ELO» — ломаные по дням (последний матч дня), окно 30/90/all,
до 10 линий, пресеты Топ-5/Топ-10; «Разработчики…» — медианы/средние
ELO и винрейт по группам; «Взлёты и падения» — ΔELO за 7/30 дней
топ-5; «Сила оппозиции» — средний ELO соперников и апсеты vs топ-10.

Зеркало (`export_web.py`): страницы главной, истории, аналитики,
настроек, задач, моделей и очереди; острова `mirror-models`
(компактные ключи n/c/e/g/s/d/p/h и объект `x` {p,c,k,g,f} внешнего
рейтинга), `mirror-stats-data`, подсказки пар; в read-only сняты
onchange-фильтры, POST-формы и write-ссылки; `mirror.js` не обращается
к сети; целостность вывода проверяется (ссылки разрешаются в файлы,
маркеров ошибок нет, порог истории — предупреждение).

## 7. Старый ручной контур (LEGACY)

- Скиллы: `.opencode/.cursor/.devin/.dsh/skills/benchmark-run-a`,
  `benchmark-run-b`, `benchmark-judge`, `benchmark-batch-judge`;
  прогоны — слоты modelA/modelB, судья пишет вердикт через UI или
  `tools/record_verdict.py`; судья ручной — `docs/judge-prompt.md`.
- Все копии и док помечены баннерами LEGACY (инвентарь — design.md
  архивного change `benchmark-v2-personal-index` §8).
- Данные: журнал до seq 1432, задача T-001, ответы локально.
- Тег `elo-v1-final` на коммите `fea5d74` — последняя ELO-версия
  целиком; семвер-теги: `v0.5.1` (релизный коммит `8cef892`), далее
  `v0.5.0` и ниже. Версия `pyproject.toml` заморожена на 0.5.1 вне релиза.
- План сворачивания — фаза 2 шаги 2–4 (главная без ELO → аналитика →
  история/legacy). Главные спеки старого контура до шага 4 не сняты.

## 8. Файлы и код — карта

- `tools/server.py` (~5,4k строк) — консоль; шаблоны Jinja в коде,
  CSS/JS в `tools/static/`. Главный и профиль пересчитывают external
  на запрос; `ensure_index` — memo по `data_key()`.
- `tools/elo.py` (~1,4k строк) — журнал (lock+append), реплей,
  `generate_index`, `is_index_stale`, `run_check` (`--check`),
  реестр/настройки/справочники, покрытие тасков, momentum.
- `tools/external_rating.py` — `personal_and_categories`,
  `briefcase_norm(_unclipped)`, `official_weights`,
  `build_external_section`, `snapshot_entry_for`, `load_snapshot`,
  `load_aa_map`, `external_digest`, `canonical_bytes`, `file_sha256`,
  история (`_iter_history_records`, `load_history_last_seen`,
  `append_history_if_changed`), `write_json_atomic`.
- `tools/sync_aa.py` — `fetch_page` (URL, UA, timeout), `strip_text`,
  `parse_model_page` (regex по тексту страницы), `validate_evaluations`
  — через external_rating, `build_snapshot` (pin версии, клемп-canary
  печатается в fetch-цикле sync), `_frozen_entry`, `_resolve_gone`,
  `main` с классификацией ошибок.
- `tools/export_web.py` — сборка слепка: fetch страниц test-client'ом,
  срезки карточек, острова, postprocess write-элементов, проверки.
- `tools/data_cache.py` — `_JournalDigest` (stat-кэш дайджеста журнала),
  `data_key()`, `cached()` под RLock, `clear()`, `memo_stats()`.
- `tools/mirror.js` путь: `tools/static/js/mirror.js`; остров использует
  только для сортировки/фильтров — подпись «ушла из AA» рендерит
  серверный шаблон при экспорте, JS её не рисует.
- Данные: `data/models.yaml`, `data/index.json`, `data/external/`
  (snapshot/map/history), `data/matchups/journal.jsonl` (LEGACY),
  `data/tasks/`, `data/answers/` (локально, gitignore), `data/lookups.yaml`,
  `data/settings.yaml`, `data/answer_flags.yaml`.
- Документация: `docs/app-overview.md` (L1), `docs/app-guide.md` (L2),
  этот файл (L3), `docs/personal-index.md` (математика), `docs/judge-prompt.md`
  (LEGACY), `docs/versioning.md` (правила версий).
- OpenSpec: `openspec/config.yaml`, `openspec/specs/<capability>/spec.md`
  ×14, `openspec/changes/archive/<дата>-<change>/` — завершённые
  изменения с proposal/design/tasks/specs.
- Capabilities (14): answer-coverage, answer-management,
  benchmark-workflow, console-shell, data-storage, elo-engine,
  external-rating, leaderboard-ui, matchup-management, model-registry,
  pairing-algorithm, run-progress, static-mirror, task-management.

## 9. Проверки и тесты

| Команда | Что проверяет |
|---|---|
| `uv run python tools/test_external.py` | Briefcase-нормировка (65→65.9), personal/категории, null-политика, pin версии и неизвестная версия, клемп-WARNING sync, история+заморозка+возврат, CRLF-дайджест |
| `uv run python tools/test_elo.py` | Реплей, вердикты/void, реестр, `is_index_stale` incl. external_digest, round-trip формата модели |
| `uv run python tools/test_data_cache.py` | Memo-ключ по файлам (external — последний элемент, `[0]` журнальный), builder-once, роуты, UI-контракты |
| `uv run python tools/test_export.py` | Слепок: детерминизм, ссылки, острова, frozen/fresh-snapshot без записи индекса, read-only |
| `uv run python tools/test_analytics.py` | Карточки `/stats` (LEGACY) |
| `uv run python tools/test_trends.py` | Тренд за 10 игр и momentum (LEGACY) |
| `uv run python tools/test_migrate_journal.py` | Миграции журнала (LEGACY) |
| `uv run python tools/test_pairing.py` | Рекомендации пар (LEGACY), streaming vs наивный эталон |
| `BENCH_PERF_FACTOR=2 uv run python tools/test_perf.py` | Бюджеты: главная/поиск ≤1с, холодная главная ≤2с на пределе, `/settings`, POST verdict, история 10k, `/stats`, `run_check` |
| `uv run python tools/elo.py --check` | Журнал целостен (seq, снапшоты, void-ссылки), индекс актуален incl. external_digest |
| `openspec validate --all` / `--specs` / `--archived` | Спеки и архивные изменения |
| `python scripts/check-version.py` | Версия заморожена, `[Unreleased]`-блок по контракту |

CI (`.github/workflows/ci.yml`) на push в main и PR: юнит-наборы,
perf с фактором 2, `--check`, check-version, OpenSpec validate
(@fission-ai/openspec@1.14.2).

## 10. Ограничения и известные факты

- **Покрытие**: Personal числовой у 18/57 записей; снапшот — 15 slug
  AA. Без соответствия сознательно: композит двух моделей; запись с
  effort Low (страница AA отдаёт headline Max); запись без уточнения
  версии до 1017; запись без FrontierCode-AA 2.0 в FAQ AA.
- **Дубли slug**: deepseek-v4-1-flash-1017 (×2 записи),
  kimi-k3 (×3), qwen3-8-max (×2) — одна оценка AA, несколько наших
  записей (разные харнессы/providers).
- **Effort**: только старший доступный со страницы; per-record effort
  из карты скрапингом не применяется.
- **Цены**: не собираются и не хранятся — снапшот цен не содержит;
  ни Pareto, ни сортировок по цене нет и не планировалось спекой.
- **История только вперёд**: сид 2026-12-12; модели, ушедшие из AA
  до первого снимка 2026-12-11, не восстанавливаются.
- **Скрапинг хрупок**: публичные страницы AA могут поменять вёрстку —
  тогда sync упадёт fail-closed (хорошо), а не запишет мусор.
- **Публичная витрина отстаёт намеренно**: Benchmark не запушен
  после фазы 1 (HEAD локальный `ead891b` на момент шага 1);
  онлайн-витрина показывает ELO-версию до шага 5 фазы 2.
- **Residual приближён**: нормировка Briefcase выводится из
  официального индекса, а не публикуется AA; при верных весах может
  упираться в клемп 0/100 у экстремальных моделей (canary в логе).
- **Замороженные после смены версии AA** считаются по весам своей
  версии; состав подоценок замороженной записи при смене состава AA
  машиной не мигрирует (ручной разбор при принятии новой версии).
- **Известные упрощения (зафиксированы при simplify, не блокеры)**:
  `data_key()[0]` — позиционный контракт с `server.py:279` (внешний
  дайджест обязан быть последним); замороженные записи в снимок
  подмешиваются после валидации `build_snapshot` (fetched-only),
  единая нормализация формы записи — отдельной задачей;
  `external_digest` без stat-кэша хэширует ~10 КБ на каждый вызов
  `data_key()` (~0,3 мс при текущих бюджетах 0,5–2 с).
- **Реестр-парсер** самописный: ломается на inline-комментариях после
  id и кавычках в id (формат файла — контракт, см. model-registry).
- **Windows-специфика**: build/запуск через git-bash/uv; CRLF в
  working tree нормализуется канонизацией дайджестов (журнал и
  внешний контур), паттерны файлов пишет `write_json_atomic`.

## 11. Куда дальше (фаза 2)

- **Шаг 1 — свежесть зеркала** (`v2-mirror-freshness`, архивирован):
  workflow коммитит снимок+историю+индекс; `external_digest` в
  `is_index_stale` и memo; история JSONL; заморозка 404/410; pin
  `5.0.2` + веса по версиям; canary клемпа; канонический дайджест.
- **Шаг 2 — главная без ELO** (предложение, не сделано): Personal —
  сортировка по умолчанию и места; ELO-колонки/производные и ручные
  панели главной срезать; зеркало следует за главной.
- **Шаг 3 — аналитика** (не сделано): удалить `/stats` целиком как
  ELO-производную; переосмысление под внешний рейтинг — позже
  (история снимков позволит динамику со временем).
- **Шаг 4 — история и legacy** (не сделано): удалить вкладку
  «История»; REMOVED-дельты для старого контура; мёртвый код/тесты;
  данные ELO убрать из рабочего дерева (git-тег `elo-v1-final`).
- **Шаг 5 — публикация** (не сделано): push Benchmark, обновить
  описание в корневом `registry.yaml` витрины (сейчас там ELO-текст),
  проверить собранный сайт; далее sync+notify держат свежесть сами.
- Вне фазы 2 по мере надобности: расширение покрытия (новые строки
  `aa_map.yaml`), API-провайдер AA с per-record effort, цена в
  снапшоте, аналитика по истории снимков.
