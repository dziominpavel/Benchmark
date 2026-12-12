# Spec Delta

## ADDED Requirements

### Requirement: Колонки внешнего рейтинга на главной доске

Главная страница (доска рейтинга) SHALL показывать рядом с ELO колонки
Personal Index, Coding, Knowledge Work и General из секции `external`
`data/index.json`. Сортировка по умолчанию SHALL оставаться ELO
(фаза 1 V2). Каждая новая колонка SHALL поддерживать сортировку
по возрастанию и убыванию; значения `null` SHALL показываться
последними при обоих направлениях сортировки и отображаться как
«нет данных AA». Доска SHALL показывать происхождение внешнего
рейтинга: дату снимка (`fetched_at`) и версию Personal Index.

#### Scenario: Доска с заполненным внешним рейтингом

- **WHEN** владелец открывает главную страницу при наличии снапшота AA
- **THEN** рядом с колонкой ELO видны колонки Personal, Coding,
  Knowledge Work и General
- **AND** порядок строк по умолчанию — по убыванию ELO

#### Scenario: Сортировка по Personal

- **WHEN** владелец сортирует доску по Personal по убыванию
- **THEN** строки упорядочены по Personal Index от большего к меньшему
- **AND** модели с `null` находятся после всех заполненных значений

#### Scenario: Сортировка по Personal по возрастанию

- **WHEN** владелец сортирует доску по Personal по возрастанию
- **THEN** строки упорядочены по Personal Index от меньшего к большему
- **AND** модели с `null` по-прежнему находятся последними
- **AND** отображаются как «нет данных AA», а не как 0

### Requirement: Разбивка внешнего рейтинга на странице модели

Страница модели SHALL при наличии данных `external` показывать блок
внешнего рейтинга: Personal Index, категории Coding, Knowledge Work
и General, официальный Artificial Analysis Intelligence Index,
`effort_used`, версию Personal Index, версию индекса AA и дату
снимка. Блок SHALL также перечислять подоценки, входящие в Personal
Index (FrontierCode-AA 2.0, Terminal-Bench 4.1, AA-Briefcase v1.1,
AutomationBench-AA, GDP.pdf, AA-Omniscience Accuracy,
AA-Omniscience Non-Hallucination), с весами. Нормированное значение
AA-Briefcase SHALL помечаться как реконструированное. При отсутствии
данных `external` блок SHALL NOT отображаться, а остальные разделы
страницы модели SHALL работать как раньше.

#### Scenario: Модель с внешним рейтингом

- **WHEN** владелец открывает страницу модели с заполненным `external`
- **THEN** виден блок внешнего рейтинга с Personal Index, тремя
  категориями, списком входящих подоценок с весами, effort и датой снимка

#### Scenario: Модель без данных AA

- **WHEN** владелец открывает страницу модели с Personal Index = `null`
- **THEN** блок внешнего рейтинга не отображается
- **AND** ELO-график, H2H и история модели отображаются как раньше
