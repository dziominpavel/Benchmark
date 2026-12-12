# external-rating Specification

## Purpose
Capability `external-rating` отвечает за автоматический внешний рейтинг
моделей: синхронизацию снапшота Artificial Analysis, соответствие записей
реестра моделям AA и детерминированный расчёт Personal Index — взвешенной
версии индекса AA под стек владельца — без ручных прогонов моделей.

## Requirements

### Requirement: Снапшот внешнего источника

Система SHALL синхронизировать данные Artificial Analysis инструментом
`tools/sync_aa.py` в коммитящийся файл `data/external/aa_snapshot.json`.
Снапшот SHALL содержать `fetched_at`, `aa_index_version`, источник
(провайдер и tier) и по каждой модели: выбранный effort, официальный
Artificial Analysis Intelligence Index и все 9 подоценок (AA-Briefcase
v1.1, AutomationBench-AA, GDP.pdf, FrontierCode-AA 2.0,
Terminal-Bench 4.1, Terminal-Bench-Science 0.1, CritPt v2 Hard Subset,
AA-Omniscience v1.1 Accuracy, AA-Omniscience v1.1 Non-Hallucination,
HLE-Diamond) от одного effort. Запись снапшота SHALL быть атомарной.
Снапшот SHALL NOT содержать секреты, включая ключ API. Синхронизация
SHALL валидировать ответ источника перед записью: все 9 подоценок
присутствуют, процентные оценки в диапазоне 0–100, Elo Briefcase > 0,
официальный индекс в диапазоне 0–100, все модели снапшота относятся
к одной версии индекса AA. Невалидный ответ SHALL завершаться
ненулевым кодом с диагностикой в stderr и SHALL NOT изменять
существующий снапшот.

#### Scenario: Успешная синхронизация

- **WHEN** источник отдаёт валидные данные всех моделей из таблицы
  соответствий одной версии индекса
- **THEN** `data/external/aa_snapshot.json` заменяется новым снимком
  с актуальным `fetched_at`, код возврата равен 0

#### Scenario: Невалидный ответ сохраняет старый снапшот

- **WHEN** в ответе источника у модели отсутствует одна подоценка
  или значение вне диапазона
- **THEN** синхронизация завершается ненулевым кодом, в stderr есть
  диагностика с именем модели и полем
- **AND** существующий `aa_snapshot.json` остаётся неизменным

#### Scenario: Секрет не попадает в снапшот

- **WHEN** синхронизация выполнена с ключом API из переменной окружения
- **THEN** в `aa_snapshot.json` нет значения ключа и заголовков авторизации

### Requirement: Таблица соответствий моделей AA

Соответствие между записями реестра (`data/models.yaml`) и моделями
Artificial Analysis SHALL храниться в явной таблице
`data/external/aa_map.yaml`: на каждую запись — стабильный `id`
и AA slug, опционально предпочитаемый effort. Синхронизация SHALL
проверять, что каждый slug таблицы присутствует в ответе источника;
отсутствующий slug SHALL быть ошибкой синхронизации с именем записи
реестра. Автоматический подбор соответствия по имени модели
SHALL NOT выполняться молча: допустим только отчёт-подсказка для
оператора. Записи реестра без строки в таблице соответствий SHALL
получать Personal Index = `null`.

#### Scenario: Модель без соответствия

- **WHEN** запись реестра отсутствует в `aa_map.yaml`
- **THEN** в секции `external` её Personal Index равен `null`
- **AND** генерация индекса и синхронизация остальных моделей
  не прерываются

#### Scenario: Slug отсутствует в источнике

- **WHEN** slug из `aa_map.yaml` не найден в ответе источника
- **THEN** синхронизация завершается ненулевым кодом с именем
  записи реестра и slug
- **AND** снапшот не обновляется

### Requirement: Расчёт Personal Index

Personal Index SHALL вычисляться детерминированно из подоценок
снапшота по версионированным весам (`PERSONAL_INDEX_VERSION = "p1"`):
FrontierCode-AA 2.0 — 30, Terminal-Bench 4.1 — 20, AA-Briefcase v1.1 —
25, AutomationBench-AA — 5, GDP.pdf — 5, AA-Omniscience Accuracy — 5,
AA-Omniscience Non-Hallucination — 10, HLE-Diamond — 0,
Terminal-Bench-Science — 0, CritPt v2 Hard Subset — 0. Все подоценки
одного вектора SHALL происходить от одного effort (старший доступный:
max > xhigh > high > medium > low); `effort_used` SHALL сохраняться.
AA-Briefcase публикуется AA только как Elo; его значение 0–100 SHALL
восстанавливаться residual-формулой по официальным весам индекса
`clip((aa_index − Σ w_i·score_i по остальным 8) / 0.15, 0, 100)` и SHALL
помечаться как реконструированное. Если у модели отсутствует хотя бы
одна подоценка, Personal Index SHALL быть `null`; импутация нулями
или средними значениями SHALL NOT выполняться. Категории для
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

### Requirement: Секция внешнего рейтинга в index.json

Генерация `data/index.json` SHALL включать секцию `external` с полями
`personal_index_version`, `aa_index_version`, `fetched_at` и картой
моделей: `personal`, категории `{coding, knowledge, general}`,
`aa_index`, `effort_used`. Секция SHALL строиться только из
снапшота и таблицы соответствий, без сетевых обращений. Отсутствие
снапшота SHALL давать пустую секцию (`fetched_at` = null, значения
моделей = `null`) и SHALL NOT ломать ELO-часть индекса.
ELO-пересчёт из журнала SHALL NOT зависеть от секции `external`.

#### Scenario: Генерация без сети

- **WHEN** сеть недоступна, а снапшот и таблица соответствий на месте
- **THEN** генерация `index.json` завершается успешно и секция
  `external` заполнена по снапшоту

#### Scenario: Снапшот отсутствует

- **WHEN** файла `data/external/aa_snapshot.json` нет
- **THEN** секция `external` присутствует с `fetched_at` = null
- **AND** ELO и статистика моделей в индексе не меняются
