# Personal Index: как считается внешний рейтинг Benchmark V2

Personal Index — взвешенная версия Artificial Analysis Intelligence Index,
перевзвешенная под стек владельца Benchmark: кодинг усилен, наука обнулена.
Он считается автоматически из снапшота Artificial Analysis
(`data/external/aa_snapshot.json`, инструмент `tools/sync_aa.py`)
и попадает в `data/index.json` секцией `external`. Ручных прогонов моделей
для него не нужно. Спека поведения — capability `external-rating`
(`openspec/specs/external-rating/` после синхронизации change
`benchmark-v2-personal-index`), математика в коде —
`tools/external_rating.py`, тесты — `tools/test_external.py`.

## Чем Personal Index не является

- Это не официальный индекс AA: веса другие, ряд оценок с весом 0.
- Это не ELO владельца: ELO считается из попарных вердиктов по задаче
  T-001 и остаётся на фазе 1 параллельным рейтингом. Корреляция между
  Personal и ELO владельца умеренная — они меряют разное.
- Pareto-фронт всегда называется с осями: здесь качество — Personal/AA
  Index, цена — стоимость задачи в контуре владельца, а не list price.

## Откуда берутся данные

1. `data/models.yaml` — реестр, где id записи равен slug AA
   (таблицы соответствий нет). Модель без записи в реестре в рейтинг
   не попадает; запись без полного набора подоценок в снапшоте
   получает Personal = `null`.
2. `tools/sync_aa.py` забирает публичные страницы моделей AA
   (`https://artificialanalysis.ai/models/<slug>`), вытаскивает
   официальный индекс и 9 подоценок headline-конфигурации страницы,
   валидирует (все 9 на месте, диапазоны, одна версия индекса) и
   атомарно пишет `data/external/aa_snapshot.json` с `fetched_at` и
   `aa_index_version`. Невалидный ответ — exit 1, старый снапшот цел.
3. `tools/elo.py` при генерации `index.json` добавляет секцию
   `external` из снапшота и таблицы соответствий — без сети.
   Туда же пишется `external_digest` (sha256 снапшота и карты):
   если его нет или он не совпал с текущим, индекс считается
   устаревшим и пересчитывается — для зеркала в памяти при сборке,
   без записи файла, для живой консоли с записью. Workflow
   синхронизации после успешного изменения снапшота сам запускает
   `tools/elo.py` и коммитит снапшот, историю и `index.json` вместе.

### История снимков и ушедшие модели

- `data/external/aa_history.jsonl` — append-only история: одна строка
  на успешный sync, чья fetch-часть отличается от предыдущей.
  Неизменённый (`--skip-if-unchanged`) и остановленный sync историю
  не дополняют.
- Если страница модели в AA исчезла (HTTP 404/410), модель не
  пропадает из рейтинга: sync замораживает её последнее значение из
  прошлого снапшота или истории (пометка `frozen`, дата последнего
  снимка `last_seen_at`, своя версия AA), остальные модели
  обновляются обычно. На доске и на странице модели такая модель
  помечена «ушла из AA» и остаётся сравнимой со своими версиями.
- Вернулась в AA — следующий успешный sync пишет обычную свежую
  запись, заморозка снимается. Slug, которого никогда не было в
  снимках и истории, — ошибка sync (возможная опечатка в карте),
  а не заморозка.

Почему скрапинг страниц, а не API: спайк 2026-12-11 показал, что
Data API v2 без ключа аккаунта отвечает 401 даже на free-эндпоинт,
а страницы моделей отдают подоценки в машиночитаемом виде.
Контракт снапшота от провайдера не зависит: API-адаптер добавится
позже без изменения расчёта, если появится ключ/tier.

## Подоценки, веса и категории

Официальный Intelligence Index v5.0.2 — взвешенное среднее девяти
оценок, четыре категории по 25% ([состав и веса](https://artificialanalysis.ai/articles/artificial-analysis-intelligence-index-v5),
[методология](https://artificialanalysis.ai/methodology/intelligence-benchmarking),
[страница индекса](https://artificialanalysis.ai/evaluations/artificial-analysis-intelligence-index)).
Personal Index перевзвешивает их так (версия весов `p2`, ревью — `docs/index-math-review.md`):

| Подоценка | Вес AA | Вес Personal | Категория на доске | Источник |
|---|---|---|---|---|
| FrontierCode-AA 2.0 | 15 | 36 | Coding | [AA FrontierCode 2.0](https://artificialanalysis.ai/evaluations/frontiercode-2-0) |
| Terminal-Bench 4.1 | 10 | 24 | Coding | [AA Terminal-Bench 4.1](https://artificialanalysis.ai/evaluations/terminalbench-4-1) |
| AA-Briefcase v1.1 | 15 | 10 | Knowledge Work | [AA-Briefcase](https://artificialanalysis.ai/evaluations/aa-briefcase) |
| AutomationBench-AA | 5 | 10 | Knowledge Work | [AutomationBench-AA](https://artificialanalysis.ai/evaluations/automationbench-aa) |
| GDP.pdf | 5 | 5 | Knowledge Work | [GDP.pdf](https://artificialanalysis.ai/evaluations/gdp-pdf) |
| AA-Omniscience Accuracy | 10 | 5 | General | [AA-Omniscience](https://artificialanalysis.ai/evaluations/omniscience) |
| AA-Omniscience Non-Hallucination | 5 | 10 | General | [AA-Omniscience](https://artificialanalysis.ai/evaluations/omniscience) |
| HLE-Diamond | 10 | 0 | — | [HLE-Diamond](https://artificialanalysis.ai/evaluations/hle-diamond) |
| Terminal-Bench-Science 0.1 | 15 | 0 | — | [Terminal-Bench-Science](https://artificialanalysis.ai/evaluations/terminal-bench-science) |
| CritPt v2 (Hard Subset) | 10 | 0 | — | [CritPt v2](https://artificialanalysis.ai/evaluations/critpt-v2) |

Итог p2: Coding 60 / Knowledge Work 25 / General 15. В p1 было
50/35/15 с весом Briefcase 25 — доля восстановленной оценки в деловой
категории упала с 71% до 40%, чувствительность итога к AA Index
снизилась в 2.5 раза (1.667 → 0.667 балла на балл).

### Почему эти веса: стек владельца и исключённые оценки

Официальный индекс AA одинаково взвешивает четыре категории — по 25%.
Personal перевзвешивает те же оценки под стек владельца: его балл лучше
предсказывает именно работу владельца, а не модели «вообще». Веса `p2` —
зафиксированные приоритеты владельца, а не подобранные под победителя
коэффициенты (ревью — `docs/index-math-review.md`).

Направления стека и категории, которые их покрывают (тот же реестр, что
на странице методики, — `STACK_DIRECTIONS` в `tools/external_rating.py`):

| Направление | Внутри | Категории балла |
|---|---|---|
| Мобильная разработка | Android, Kotlin, Java | Coding + General |
| Веб и backend | Java, Spring, PostgreSQL, веб-приложения | Coding + Knowledge Work + General |
| Разработка на Go | сервисы и инструменты на Go | Coding |
| Desktop-приложения под Windows | настольные приложения | Coding |
| Служебные инструменты и скрипты | автоматизация рутины, обработка данных | Coding + Knowledge Work |

Сознательно не взяты (реестр `EXCLUDED_EVALUATIONS`):

- **Science целиком — 25% у AA** (Terminal-Bench-Science 15% + CritPt v2
  10%): научные исследования в терминале и исследовательские задачи по
  физике. В прикладной разработке владельца такой работы нет.
- **HLE-Diamond — 10% у AA, внутри General**: сложнейшие академические
  вопросы. Не входят в повседневный поток; из General взят только
  Omniscience (точность и не-галлюцинации), поэтому наша General — не
  целая aa-шная категория.

Вес 0 — не значит «не влияет совсем»: оценки с нулевым весом вычитаются
в residual-восстановлении Briefcase (раздел ниже). При согласованных
данных AA вклад самокомпенсируется, при рассогласовании влияет на
восстановленную деловую оценку.

Формулы:

```text
Personal = Σ(weight_i · score_i) / 100        # веса из таблицы, score в 0..100

Coding        = (36·FrontierCode + 24·Terminal-Bench) / 60
Knowledge     = (10·Briefcase + 10·AutomationBench + 5·GDP.pdf) / 25
General       = (5·OmniscienceAccuracy + 10·OmniscienceNonHallucination) / 15
```

Категории — ренормализация внутри группы: каждая колонка доски живёт
в шкале 0–100 независимо от весов Personal.

## Нюанс Briefcase: Elo вместо процентов

AA-Briefcase публикуется только как Elo (попарные сравнения), а не
в процентах 0–100. Значение для формулы восстанавливается residual-методом
из официального индекса:

```text
briefcase_norm = clip((aa_index − Σ w_i·score_i по остальным 8 оценок) / 0.15, 0, 100)
```

Это **реконструкция**, помеченная в данных и в UI. Она приблизительна:
у моделей с одинаковым Elo Briefcase (например 1570 у трёх разных моделей)
implied-нормировки различаются, значит AA нормирует сложнее, чем простое
преобразование печатного Elo. Knowledge Work из-за этого — приближение;
детерминированность формулы при этом полная: один вход — один выход.

Если восстановленное значение выходит за 0–100, запись модели в секции
`external` (и в зеркале) несёт флаг `briefcase_out_of_range`, а UI показывает
«Briefcase вне шкалы, оценка ненадёжна» — клемп не трактуется как измеренная
оценка. Реальный случай: Kimi K3 на снимке 2026-12-12 (`B_raw ≈ −21.8`).

## Effort и отсутствующие данные

- Все 9 подоценок берутся от одной конфигурации страницы AA
  (headline-effort: старший доступный либо единственная конфигурация);
  `effort_used` пишется в снапшот. Смешивать effort внутри вектора нельзя.
- Отсутствует хотя бы одна подоценка → Personal = `null`, категории,
  зависящие от неё, — тоже `null`. Импутация нулями не выполняется.
- Пример из практики: страница модели без FrontierCode-AA 2.0
  в FAQ-списке не проходит валидацию — sync её пропускает.

## Цена модели (blended)

Рядом с качеством доска показывает одну цифру цены — blended-цену за 1M
токенов в долларах. Источник — та же страница AA, которую sync уже качает
ради подоценок: вход и выход парсятся из FAQ-фразы «costs $X per 1M input
tokens and $Y per 1M output tokens», скидка кэша — из карточки сводки
«Cache discount Z%». Сырой блок `pricing {input, output, cache_discount}`
пишется в запись снапшота (и едет в историю и заморозку на общих правилах);
отсутствие цены страницу не валит — sync печатает WARNING и пишет запись
без `pricing`, в секции `external` такая модель получает `price = null`.

Blended считается у нас детерминированно (`tools/external_rating.py`,
версия пропорции `price_blend_version`):

```text
cache_price = input × (1 − cache_discount/100)   # нет скидки → cache_price = input
price       = (7×cache_price + 2×input + 1×output) / 10
```

Пропорция 7:2:1 (кэш : вход : выход) — та, которой AA сама считает
blended на странице; напечатанное AA значение sync сверяет canary-проверкой
(расхождение больше допуска округления — входные цены страницы тоже
округлены, AA считает из неокруглённых — или чужая пропорция — WARNING в
лог sync, снимок при этом пишется с сырыми ценами). Цена не зависит от
effort: одна на модель. В UI цена — колонка «Цена» с сортировкой (первый
клик — дешёвые первыми; дефолтная сортировка доски по итоговому баллу не
меняется), формат $: ≥$1 — два знака, меньше $1 — три; `null` — «нет данных
AA» и конец списка при обоих направлениях.

Оговорки: это list price провайдера по умолчанию, которого AA показывает
на странице модели (у open-weights моделей цена другого провайдера может
отличаться — «pricing may vary by provider»), а не стоимость задачи в
контуре владельца из раздела про Pareto выше. Пример: Claude Sonnet 5.5 —
вход $2.00, выход $10.00, кэш −95% → кэш $0.10 → blended $1.47/1M.

Второй разобранный пример — живой DeepSeek V4.1 Flash 1017 со снимка:
вход $0.30, выход $1.20, кэш −98% → цена кэша $0.006 → blended
$0.1842/1M. Вклады в числитель формулы: выход ≈65% (1×$1.20), обычный
вход ≈33% (2×$0.30), кэш ≈2% (7×$0.006) — дешёвая модель обязана
дешевизной прежде всего низким ценам входа и выхода, кэш усиливает
эффект, а не создаёт его.

Чувствительность к допущению: пропорция 7:2:1 означает, что 70% токенов
— кэш-хиты. У того же DeepSeek без кэш-скидки (кэш по цене входа) та же
пропорция дала бы (7×0.30 + 2×0.30 + 1.20) / 10 = $0.39/1M — в ≈2.1 раза
выше. Реальная смесь иная в коротких сессиях без повторяющегося
контекста; у моделей с большой скидкой на кэш итог меняется в разы от
этого допущения. Поэтому blended — условная сравнимая list price при
одинаковой для всех смеси, а не измеренная и не самая объективная
оценка реальных трат; цена за токен также не равна стоимости решённой
задачи (число токенов на задачу и effort различаются). Оба примера
заморожены в реестре `PRICE_EXAMPLES` и пересчитываются штатной
`blended_price` в `price_example_rows` — числа страницы методики и
этого документа не должны расходиться.

## Разобранные примеры

Числа — фикстуры `tools/test_external.py` (сняты со страниц AA);
живой снапшот может отличаться из-за перемеров AA, формулы те же.

### Claude Fable 5.2 (Max, официальный индекс 65)

Остальные восемь оценок, взвешенные официальными весами AA:
AutomationBench 76.4·0.05 + GDP.pdf 24.2·0.05 + FrontierCode 48.8·0.15 +
Terminal-Bench 61.6·0.10 + TB-Science 73.3·0.15 + CritPt 76.5·0.10 +
Omniscience Acc 79.13·0.10 + Non-Hallucination 40.73·0.05 + HLE 80.2·0.10
= **55.12**. Тогда Briefcase_norm = (65 − 55.12) / 0.15 ≈ **65.8**
(исходный Elo — 1779).

Personal (p2) = (36·48.8 + 24·61.6 + 10·65.8 + 10·76.4 + 5·24.2 + 5·79.13 +
10·40.73) / 100 ≈ **55.8**. Категории: Coding 53.9, Knowledge Work 61.7,
General 53.5. Исход: [страница модели на AA](https://artificialanalysis.ai/models/claude-fable-5-2).

### DeepSeek V4.1 Flash 1017 (Max, официальный индекс 32)

Взвешенная сумма остальных восьми = **24.37**; Briefcase_norm =
(32 − 24.37) / 0.15 ≈ **50.9** (исходный Elo — 1570).

Personal (p2) = (36·28.2 + 24·32.3 + 10·50.9 + 10·66.6 + 5·17.2 + 5·39.6 +
10·35.93) / 100 ≈ **36.1**. Категории: Coding 29.8, Knowledge Work 50.4,
General 37.2. Исход: [страница модели на AA](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017).

## Происхождение и версии

В `index.json` секция `external` хранит `personal_index_version` (`p2`),
`aa_index_version` (например `5.0.2`) и `fetched_at` снапшота. Снапшот
одного забора всегда одной версии индекса AA; смена мажорной версии
у AA требует пересмотра весов отдельным изменением, а не молча.
Версия дополнительно закреплена константой
`EXPECTED_AA_INDEX_VERSION` (`5.0.2`) и картой официальных весов по
версиям в `tools/external_rating.py`: любая другая версия от AA —
sync останавливается с ошибкой (fail-closed), снапшот и история не
меняются, workflow красный. Процедура принятия новой версии:
изучить изменения AA → обновить pin и карту весов → при смене своих
весов повысить `PERSONAL_INDEX_VERSION` на следующую версию → обновить этот
документ. Замороженная запись при этом продолжает считаться по
весам своей версии, а не молча пересчитывается по новой.
Первый снапшот: 2026-12-11, 15 моделей AA, покрытие 18 из 57 записей
реестра (остальные — `null`, включая композит и free-алиасы).

## Команды

```bash
uv run python tools/sync_aa.py      # обновить снапшот с AA
uv run python tools/elo.py          # пересобрать index.json с секцией external
uv run python tools/test_external.py  # тесты математики и парсинга
```

## Источники

- [Artificial Analysis Intelligence Index v5 — анонс, состав и веса](https://artificialanalysis.ai/articles/artificial-analysis-intelligence-index-v5)
- [Методология Intelligence Index](https://artificialanalysis.ai/methodology/intelligence-benchmarking)
- [Data API v2 — документация доступа к данным AA](https://artificialanalysis.ai/data-api/docs)
- Страницы подоценок — в таблице выше; страницы моделей-примеров —
  [Claude Fable 5.2](https://artificialanalysis.ai/models/claude-fable-5-2),
  [DeepSeek V4.1 Flash 1017](https://artificialanalysis.ai/models/deepseek-v4-1-flash-1017).
