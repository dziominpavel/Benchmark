# Spec Delta

## MODIFIED Requirements

### Requirement: Расчёт Personal Index

Формула p2 (`PERSONAL_INDEX_VERSION = "p2"`): FrontierCode-AA 36, Terminal-Bench 4.1 — 24, AA-Briefcase — 10, AutomationBench-AA — 10, GDP.pdf — 5, AA-Omniscience Accuracy — 5, Non-Hallucination — 10; HLE-Diamond, Terminal-Bench-Science и CritPt — 0. Категории считаются нормировкой тех же весов внутри категории (Программирование 60, Деловые задачи 25, Знания и точность 15) из единого источника весов; захардкоженные коэффициенты категорий SHALL NOT расходиться с весами итога.
Personal Index SHALL вычисляться детерминированно из подоценок
снапшота по версионированным весам (`PERSONAL_INDEX_VERSION = "p1"`):
FrontierCode-AA 2.0 — 30, Terminal-Bench 4.1 — 20, AA-Briefcase v1.1 —
25, AutomationBench-AA — 5, GDP.pdf — 5, AA-Omniscience Accuracy — 5,
AA-Omniscience Non-Hallucination — 10, HLE-Diamond — 0,
Terminal-Bench-Science — 0, CritPt v2 Hard Subset — 0. Официальные
веса Intelligence Index для residual-нормировки SHALL выбираться по
версии индекса AA этой записи из карты версий
(`OFFICIAL_WEIGHTS_BY_AA_VERSION`); отсутствие версии в карте SHALL
давать Personal Index = `null` для записи без падения генерации.
Замороженная запись SHALL считаться по официальным весам своей
`aa_index_version` и текущим весам Personal. Все подоценки одного
вектора SHALL происходить от одного effort (старший доступный:
max > xhigh > high > medium > low); `effort_used` SHALL сохраняться.
AA-Briefcase публикуется AA только как Elo; его значение 0–100 SHALL
восстанавливаться residual-формулой по официальным весам индекса
версии записи `clip((aa_index − Σ w_i·score_i по остальным 8) / 0.15, 0, 100)`
и SHALL помечаться как реконструированное. Если у модели отсутствует
хотя бы одна подоценка, Personal Index SHALL быть `null`; импутация
нулями или средними значениями SHALL NOT выполняться. Категории для
отображения SHALL считаться ренормализацией внутри своих групп
в шкале 0–100: Coding (FrontierCode 60% / Terminal-Bench 40%),
Knowledge Work (Briefcase 25/35, AutomationBench 5/35, GDP.pdf 5/35),
General (Accuracy 5/15, Non-Hallucination 10/15). Расчёт SHALL быть
float без округления в хранимых данных; округление до 1 знака
допустимо только при отображении.

#### Scenario: Полный вектор подоценок

- **WHEN** у модели есть все 9 подоценок одного effort
- **THEN** Personal Index равен взвешенной сумме по весам p1
- **AND** категории Coding, Knowledge Work, General равны
  ренормализованным внутригрупповым средним тех же подоценок

#### Scenario: Восстановление Briefcase residual-формулой

- **WHEN** официальный индекс AA равен 65, а взвешенная сумма
  остальных восьми подоценок по официальным весам равна 55.12
- **THEN** нормированный Briefcase равен примерно 65.9
  (`(65 − 55.12) / 0.15`) и помечен как реконструированный

#### Scenario: Отсутствующая подоценка

- **WHEN** в снапшоте у модели нет одной из 9 подоценок
- **THEN** её Personal Index равен `null`
- **AND** категории, зависящие от отсутствующей подоценки,
  также равны `null`

#### Scenario: Один effort на вектор

- **WHEN** источник отдаёт подоценки нескольких effort одной модели
- **THEN** используется только старший доступный effort целиком
- **AND** `effort_used` в снапшоте равен этому effort

#### Scenario: Расчёт замороженной записи

- **WHEN** запись снимка помечена `frozen=true` и несёт свою
  `aa_index_version`
- **THEN** residual-нормировка Briefcase использует официальные веса
  именно этой версии
- **AND** Personal Index считается по текущим весам Personal
  из тех же подоценок

#### Scenario: Неизвестная версия AA в снимке

- **WHEN** версия индекса снимка отсутствует в карте официальных весов
- **THEN** Personal Index и категории равны `null` для записей
  этой версии
- **AND** генерация индекса и ELO-часть не прерываются

#### Scenario: Эталоны p2 на фикстурах

- **WHEN** считаются фикстуры Fable (I=65) и DeepSeek (I=32) из тестов
- **THEN** итог p2 равен 55.8152 и 36.0827 соответственно (округление только при выводе)

#### Scenario: Briefcase вне шкалы помечается

- **WHEN** восстановленный без клемпа Briefcase выходит за 0–100
- **THEN** запись секции несёт флаг `briefcase_out_of_range`

### Requirement: Секция внешнего рейтинга в index.json

Генерация `data/index.json` SHALL включать секцию `external` с полями
`personal_index_version`, `aa_index_version`, `fetched_at` и картой
моделей: `personal`, категории `{coding, knowledge, general}`,
`aa_index`, `effort_used`, `briefcase_norm`, а для замороженных также
`frozen=true`, `last_seen_at` и `aa_index_version` записи. Секция
SHALL строиться только из снапшота и таблицы соответствий, без
сетевых обращений. Отсутствие снапшота SHALL давать пустую секцию
(`fetched_at` = null, значения моделей = `null`) и SHALL NOT ломать
ELO-часть индекса. ELO-пересчёт из журнала SHALL NOT зависеть от
секции `external`.

#### Scenario: Генерация без сети

- **WHEN** сеть недоступна, а снапшот и таблица соответствий на месте
- **THEN** генерация `index.json` завершается успешно и секция
  `external` заполнена по снапшоту

#### Scenario: Снапшот отсутствует

- **WHEN** файла `data/external/aa_snapshot.json` нет
- **THEN** секция `external` присутствует с `fetched_at` = null
- **AND** ELO и статистика моделей в индексе не меняются

#### Scenario: Замороженная запись в секции

- **WHEN** запись модели в снапшоте помечена `frozen=true`
- **THEN** в секции `external` её `personal` числовой
- **AND** присутствуют `frozen`, `last_seen_at` и `aa_index_version`
  записи

#### Scenario: Флаг ненадёжности в секции

- **WHEN** у модели Briefcase восстановлен вне шкалы
- **THEN** запись секции содержит `briefcase_out_of_range: true`
