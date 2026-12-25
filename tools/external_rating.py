"""Внешний рейтинг Artificial Analysis: Personal Index (capability
external-rating, change benchmark-v2-personal-index).

Чистый расчёт без сети: снапшот (data/external/aa_snapshot.json), где
ключ записи — AA slug, совпадающий с id реестра, -> секция `external`
в data/index.json. Сеть живёт только в tools/sync_aa.py.

Математика и правила null/effort/residual — docs/personal-index.md.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

# Закреплённая версия Intelligence Index AA: sync останавливается при
# любом отклонении (fail-closed) — владелец после ревью изменений AA
# обновляет эту константу и добавляет корзину версии в реестр ниже.
# Единственное исключение — патч-версия той же минорной линии (5.1.1 -> 5.1.2):
# sync принимает её автоматически только после сверки состава и весов
# с опубликованной методикой AA (см. sync_aa._fetch_methodology_weights);
# минорная/мажорная версия по-прежнему требует ревью и новой корзины.
EXPECTED_AA_INDEX_VERSION = "5.1.1"

# Версия шкалы Progress Index AA (отдельная от версии Intelligence Index:
# шкала сквозная, якоря фиксированы внутри версии).
PROGRESS_INDEX_VERSION = "1"

BASE_DIR = Path(__file__).resolve().parent.parent
EXTERNAL_DIR = BASE_DIR / "data" / "external"
SNAPSHOT_PATH = EXTERNAL_DIR / "aa_snapshot.json"
HISTORY_PATH = EXTERNAL_DIR / "aa_history.jsonl"
ARENA_SNAPSHOT_PATH = EXTERNAL_DIR / "arena_webdev_snapshot.json"
ARENA_HISTORY_PATH = EXTERNAL_DIR / "arena_webdev_history.jsonl"

# Ключи снапшота: 9 оценок AA, Omniscience — две подоценки (10 ключей).
# Percent-оценки 0..100, aa_briefcase — Elo.
EVALUATION_KEYS = (
    "aa_briefcase",
    "automation_bench",
    "gdp_pdf",
    "frontier_code",
    "terminal_bench",
    "terminal_bench_science",
    "critpt_hard",
    "omniscience_accuracy",
    "omniscience_non_hallucination",
    "hle_diamond",
)

# Ключи корзины 5.1: FrontierPhysics вместо CritPt v2 (Hard Subset),
# остальные бенчмарки и порядок ключей — как у 5.0.2.
EVALUATION_KEYS_V5_1 = (
    "aa_briefcase",
    "automation_bench",
    "gdp_pdf",
    "frontier_code",
    "terminal_bench",
    "terminal_bench_science",
    "frontier_physics",
    "omniscience_accuracy",
    "omniscience_non_hallucination",
    "hle_diamond",
)


def _percent_keys(keys) -> tuple:
    """Процентные ключи корзины (все, кроме Elo-Briefcase)."""
    return tuple(k for k in keys if k != "aa_briefcase")


PERCENT_KEYS = _percent_keys(EVALUATION_KEYS)

# Реестр корзин AA по версиям: ключи подоценок и официальные веса версии
# (для residual-нормировки Briefcase). Корзина работает только на
# добавление: принятая версия не удаляется и не переопределяется,
# замороженные записи старых версий продолжают валидироваться и
# считаться по своей корзине.
BASKETS = {
    "5.0.2": {
        "keys": EVALUATION_KEYS,
        "official_weights": {
            "aa_briefcase": 0.15,
            "automation_bench": 0.05,
            "gdp_pdf": 0.05,
            "frontier_code": 0.15,
            "terminal_bench": 0.10,
            "terminal_bench_science": 0.15,
            "critpt_hard": 0.10,
            "omniscience_accuracy": 0.10,
            "omniscience_non_hallucination": 0.05,
            "hle_diamond": 0.10,
        },
    },
    # Корзина 5.1: веса те же, FrontierPhysics занимает слот CritPt v2.
    "5.1": {
        "keys": EVALUATION_KEYS_V5_1,
        "official_weights": {
            "aa_briefcase": 0.15,
            "automation_bench": 0.05,
            "gdp_pdf": 0.05,
            "frontier_code": 0.15,
            "terminal_bench": 0.10,
            "terminal_bench_science": 0.15,
            "frontier_physics": 0.10,
            "omniscience_accuracy": 0.10,
            "omniscience_non_hallucination": 0.05,
            "hle_diamond": 0.10,
        },
    },
    # Корзина 5.1.1: тот же состав и те же веса, что у 5.1 (сверено с
    # методикой AA 2026-12-24); изменился только харнес Terminal-Bench /
    # Terminal-Bench-Science (mini-swe-agent 3.1.0 с компакцией контекста)
    # и грейдинг FrontierPhysics (тайм-аутные прогоны).
    "5.1.1": {
        "keys": EVALUATION_KEYS_V5_1,
        "official_weights": {
            "aa_briefcase": 0.15,
            "automation_bench": 0.05,
            "gdp_pdf": 0.05,
            "frontier_code": 0.15,
            "terminal_bench": 0.10,
            "terminal_bench_science": 0.15,
            "frontier_physics": 0.10,
            "omniscience_accuracy": 0.10,
            "omniscience_non_hallucination": 0.05,
            "hle_diamond": 0.10,
        },
    },
}

# Совместимое имя для импортеров и тестов: производное представление реестра.
OFFICIAL_WEIGHTS_BY_AA_VERSION = {
    version: basket["official_weights"] for version, basket in BASKETS.items()
}

# Веса AA Coding Index (проценты, сумма 100): программирование 65
# (FrontierCode 36 + Terminal-Bench 24 + Arena WebDev 5), деловые задачи 25,
# знания и точность 10 (docs/index-math-review.md, change
# arena-webdev-frontend-component).
PERSONAL_WEIGHTS = {
    "frontier_code": 36,
    "terminal_bench": 24,
    "arena_webdev": 5,
    "aa_briefcase": 10,
    "automation_bench": 10,
    "gdp_pdf": 5,
    "omniscience_accuracy": 5,
    "omniscience_non_hallucination": 5,
    "hle_diamond": 0,
    "terminal_bench_science": 0,
    "critpt_hard": 0,
    "frontier_physics": 0,
}

# Бенчмарки формулы с весом > 0: замороженная запись обязана их покрывать,
# чтобы итог пересчитывался текущими весами.
_FORMULA_KEYS = frozenset(k for k, w in PERSONAL_WEIGHTS.items() if w > 0)

# Arena-компонента в корзину AA не входит: покрытие замороженной записи
# проверяется только по AA-ключам формулы (change
# arena-webdev-frontend-component, решение D3).
_FORMULA_KEYS_AA = _FORMULA_KEYS - {"arena_webdev"}

# Категории для отображения и ключи сортировки внешнего рейтинга — единый
# реестр: server.py, export_web.py и mirror.js строят порядки от этих кортежей.
# `price` — blended-цена $/1M (см. PRICE_BLEND_VERSION ниже), не категория 0–100.
CATEGORY_KEYS = ("coding", "knowledge", "general")
EXTERNAL_SORT_KEYS = ("personal",) + CATEGORY_KEYS + ("price", "taskprice")

# Blended-цена за 1M токенов: закреплённая пропорция AA кэш : вход : выход.
# Версия строки — та же пропорция человекочитаемо; смена пропорции — новая
# версия и правка docs/personal-index.md, как с весами Personal.
PRICE_BLEND_VERSION = "7:2:1"
PRICE_BLEND_WEIGHTS = (7.0, 2.0, 1.0)  # кэш, вход, выход

# Конверсия Elo Arena WebDev в компоненту 0-100 на шкале категории Coding:
# OLS по сопоставленному пулу снимка 21.12.2026 (n=60). Замороженные
# ревьюируемые входы (как PRICE_BLEND_WEIGHTS): пересчёт констант — только
# явной ревизией формулы; примеры закреплены тестами по arena_component.
ARENA_COMP_INTERCEPT = -161.40
ARENA_COMP_SLOPE = 0.11727
ARENA_MIN_VOTES = 500


def arena_component(rating, votes) -> float | None:
    """Компонента Arena WebDev 0-100 по Elo; None без рейтинга/ниже порога."""
    rating_n = _number_or_none(rating)
    if rating_n is None:
        return None
    votes_n = _number_or_none(votes)
    if (votes_n or 0) < ARENA_MIN_VOTES:
        return None
    return _clip(ARENA_COMP_INTERCEPT + ARENA_COMP_SLOPE * rating_n)

CATEGORY_LABELS = {
    "coding": "Программирование",
    "knowledge": "Деловые задачи",
    "general": "Знания и точность",
}

# Метаданные бенчмарков для UI: ключ → (название, описание простым языком,
# ссылка AA, категория). Вес берётся из PERSONAL_WEIGHTS — один источник правды.
BENCHMARK_META = {
    "frontier_code": ("FrontierCode-AA 2.0", "Программирование в реальных репозиториях",
                      "https://artificialanalysis.ai/evaluations/frontiercode-2-0", "coding"),
    "terminal_bench": ("Terminal-Bench 4.1", "Работа в терминале и CLI-средах",
                       "https://artificialanalysis.ai/evaluations/terminalbench-4-1", "coding"),
    "arena_webdev": ("Arena WebDev", "Генерация веб-приложений и UI-дизайн по промпту",
                     "https://arena.ai/leaderboard/code/webdev", "coding"),
    "aa_briefcase": ("AA-Briefcase v1.1", "Деловые рабочие задачи: документы и анализ",
                     "https://artificialanalysis.ai/evaluations/aa-briefcase", "knowledge"),
    "automation_bench": ("AutomationBench-AA", "Автоматизация рутинных рабочих процессов",
                         "https://artificialanalysis.ai/evaluations/automationbench-aa", "knowledge"),
    "gdp_pdf": ("GDP.pdf", "Экономические знания и рассуждения",
                "https://artificialanalysis.ai/evaluations/gdp-pdf", "knowledge"),
    "omniscience_accuracy": ("AA-Omniscience Accuracy", "Фактическая точность знаний",
                             "https://artificialanalysis.ai/evaluations/omniscience", "general"),
    "omniscience_non_hallucination": ("AA-Omniscience Non-Hallucination", "Отсутствие галлюцинаций",
                                      "https://artificialanalysis.ai/evaluations/omniscience", "general"),
}

# Подписи внешних ссылок бенчмарков на странице методики; дефолт — AA.
BENCHMARK_LINK_LABELS = {
    "arena_webdev": "Оригинал на Arena ↗",
}


# Группы категорий выводятся из BENCHMARK_META (единственный реестр
# принадлежности бенчмарка категории): категории считаются нормировкой
# PERSONAL_WEIGHTS внутри группы; нулевые веса в Personal
# (HLE/Science/FrontierPhysics) в метаданных UI отсутствуют и в группы не входят.
CATEGORY_GROUPS = {
    cat: tuple(
        key
        for key, (_label, _desc, _url, c) in BENCHMARK_META.items()
        if c == cat and PERSONAL_WEIGHTS[key] > 0
    )
    for cat in CATEGORY_KEYS
}

# Суммы весов категорий — производные от реестров (тексты методики
# интерполируют их вместо захардкоженных чисел).
CATEGORY_TOTALS = {
    cat: sum(PERSONAL_WEIGHTS[key] for key in keys)
    for cat, keys in CATEGORY_GROUPS.items()
}


# Подробные описания бенчмарков для страницы методики: ключ →
# (что измеряет, как устроен) на русском, своими словами по страницам
# бенчмарков AA. Короткое описание в BENCHMARK_META не меняется.
BENCHMARK_DETAILS = {
    "frontier_code": (
        "Настоящее агентное кодирование: модель-агент получает задачу в реальном "
        "open-source репозитории и должна внести изменение так, чтобы его принял "
        "мейнтейнер проекта.",
        "132 задачи в приватном наборе AA. Решение проверяют тесты задачи и рубрика "
        "блокирующих и необязывающих проверок: провал любой блокирующей проверки — "
        "ноль. Итог — среднее по трём попыткам на задачу.",
    ),
    "terminal_bench": (
        "Работа в терминале: модель действует в Linux-окружении командами и файлами — "
        "от настройки системы и ML-пайплайнов до безопасности и обработки медиа.",
        "66 задач с собственными тестами: задача засчитана, только если пройдены все "
        "тесты. AA прогоняет каждую задачу на харнессе mini-swe-agent и усредняет "
        "результат по трём повторам (pass@1).",
    ),
    "arena_webdev": (
        "Сборка работающего веб-приложения по текстовому промпту: модель как агент "
        "планирует, создаёт файлы и итерирует приложение в песочнице; люди попарно "
        "сравнивают два результата по функциональности, удобству и соответствию запросу.",
        "Рейтинг Arena строится из попарных голосов пользователей по модели "
        "Брэдли–Терри. Elo конвертируется в компоненту 0–100 замороженной формулой "
        "на шкале программирования; запись с числом голосов ниже 500 компоненту не "
        "даёт, отсутствие записи балл не обнуляет (веса нормируются).",
    ),
    "aa_briefcase": (
        "Длинная деловая работа: модель ведёт многонедельный проект и сдаёт "
        "профессиональные артефакты — таблицы, презентации, меморандумы.",
        "4 проекта, 91 задача, тысячи входных файлов; сценарии из data science, "
        "продуктового менеджмента и корпоративной стратегии. Каждую задачу оценивают "
        "по рубрике проверок, а ещё сравнивают аналитическое качество и подачу; AA "
        "публикует сводный Elo, из которого мы восстанавливаем оценку 0–100.",
    ),
    "automation_bench": (
        "Автоматизация бизнес-процессов между сервисами: одна задача может проходить "
        "через почту, таблицы, CRM и мессенджер и требует найти правильные API и не "
        "нарушить правила.",
        "100 приватных задач Zapier в симулированных SaaS-сервисах; каждая "
        "задача прогоняется трижды. Агент должен выполнить бизнес-процесс, не "
        "нарушив правила. Оценка программная, по конечному состоянию: главная "
        "метрика — средняя доля выполненных подцелей без нарушений правил.",
    ),
    "gdp_pdf": (
        "Профессиональная работа с длинными документами: модель как агент работает "
        "с настоящим PDF (десятки страниц) и выполняет задание строго по его "
        "содержимому.",
        "Задания и исходные PDF прежние, но модель теперь действует агентно "
        "внутри документа, а не отвечает в один ход; каждый подход оценивают "
        "пять агентных сессий судьи по обновлённым критериям Surge AI. В балл "
        "идёт доля подходов, где пройдены все критерии.",
    ),
    "omniscience_accuracy": (
        "Фактическая точность: модель отвечает на вопросы из шести областей знаний — "
        "от экономики до науки — и оценивается доля правильных ответов.",
        "3000 вопросов версии v1.1 из авторитетных источников (42 темы). Неверный "
        "уверенный ответ здесь хуже воздержания: индекс штрафует выдумки.",
    ),
    "omniscience_non_hallucination": (
        "Устойчивость к галлюцинациям: модель должна либо отвечать верно, либо честно "
        "признать, что не знает, — а не выдумывать правдоподобный ответ.",
        "Те же 3000 вопросов AA-Omniscience; неверные уверенные ответы — главный "
        "провал метрики, а воздержание при неуверенности вознаграждается.",
    ),
}


# Категории простым языком для страницы методики.
CATEGORY_DESCRIPTIONS = {
    "coding": (
        "Агентное программирование: модель как разработчик — вносит правки в "
        "настоящие репозитории и выполняет сложные задачи в терминале. Самая весомая "
        f"часть балла ({CATEGORY_TOTALS['coding']} из 100), потому что именно так модели и используются в "
        "работе над кодом."
    ),
    "knowledge": (
        "Офисно-аналитическая работа: большие документы, таблицы и презентации, "
        "автоматизация бизнес-процессов в нескольких сервисах сразу и экономические "
        "знания. Результат здесь — готовый артефакт, а не просто ответ текстом."
    ),
    "general": (
        "Знания и точность: объём фактических знаний модели и умение не выдумывать. "
        "Модель, которая честно говорит «не знаю», здесь ценнее модели, которая "
        "уверенно отвечает неверно."
    ),
}


# Публичное имя индекса: производное от AA, с приоритетом кодинга.
# Версия в имени всегда совпадает с версией базового индекса AA,
# к корзине которой привязан снимок (у замороженной записи — её версия).
INDEX_NAME = "AA Coding Index"
INDEX_NAME_DESCRIPTION = (
    "AA Coding Index — взвешенная версия официального Intelligence Index "
    "Artificial Analysis под профиль разработчика: программирование весит "
    f"{CATEGORY_TOTALS['coding']} из 100, деловая работа — {CATEGORY_TOTALS['knowledge']}, знания и точность — {CATEGORY_TOTALS['general']}. Версия в имени "
    "индекса совпадает с версией базового индекса AA, к корзине которой "
    "привязан снимок: например, AA Coding Index "
    f"v{EXPECTED_AA_INDEX_VERSION} построен по корзине "
    f"и официальным весам Intelligence Index v{EXPECTED_AA_INDEX_VERSION}. "
    "новую версию индекса, синхронизация останавливается до ручного ревью; "
    "после принятия новой корзины модели со старыми оценками остаются "
    "в рейтинге со своей версией в названии."
)
FIXED_SCORE_DESCRIPTION = (
    "Модели, ушедшие из AA, остаются в рейтинге с последним известным "
    "баллом. Если текущая формула может пересчитать старую модель по её "
    "сохранённым оценкам, балл пересчитывается наравне со всеми. Но сама "
    "оценка измерена на старых версиях заданий, поэтому любой балл не "
    "текущей эры AA на доске помечается знаком «≈» и версией записи — "
    "сравнение с текущими моделями для таких оценок приблизительное, "
    "а медали они не получают. Если нового бенчмарка у старой модели "
    "не было, пересчёт невозможен: балл фиксируется таким, каким был "
    "на момент ухода."
)
# Стек владельца и выбор весов: официальный индекс AA даёт каждой из
# четырёх категорий по 25%, AA Coding Index перевзвешивает те же оценки
# под задачи владельца. Тексты — для страницы методики (полный) и блока
# на доске (короткий); соответствие направлений категориям — ручной реестр.
STACK_DESCRIPTION = (
    "Официальный Intelligence Index Artificial Analysis одинаково взвешивает "
    "четыре категории — по 25%: кодинг, деловую работу, науку и общие знания. "
    "Итоговый балл Benchmark перевзвешивает те же оценки под профиль "
    f"разработчика: программирование получает {CATEGORY_TOTALS['coding']} из 100, потому что основная "
    "работа моделей — агентная разработка в реальных репозиториях; деловая "
    f"работа — {CATEGORY_TOTALS['knowledge']}, знания и точность — {CATEGORY_TOTALS['general']}. Профиль задают направления из "
    "таблицы ниже: мобильная разработка (Android, Kotlin, Java), веб и "
    "backend (Java, Spring, PostgreSQL, веб-приложения), фронтент и UI-дизайн "
    "(React, HTML/CSS/JS, Android Compose), сервисы на Go, настольные "
    "приложения под Windows и служебные инструменты. Веса — зафиксированные "
    "приоритеты этого профиля: они не доказывают, что AA Coding Index "
    "лучше официального индекса вообще, а точнее отражают пропорцию задач "
    "такого стека."
)
STACK_SHORT = (
    "Формула перевзвешена под профиль разработчика (Android и Kotlin, "
    f"Java и Spring, Go, фронтенд): программирование — {CATEGORY_TOTALS['coding']} из 100, деловая работа — {CATEGORY_TOTALS['knowledge']}, "
    f"знания и точность — {CATEGORY_TOTALS['general']}. Веса AA Coding Index — приоритеты этого профиля, а не "
    "превосходство над официальным AA «вообще»."
)
STACK_DIRECTIONS = (
    ("Мобильная разработка", "Android, Kotlin, Java", ("coding", "general")),
    ("Веб и backend", "Java, Spring, PostgreSQL, веб-приложения",
     ("coding", "knowledge", "general")),
    ("Фронтенд и UI-дизайн", "React, HTML/CSS/JS, редизайн интерфейсов, Android Compose",
     ("coding", "knowledge")),
    ("Разработка на Go", "сервисы и инструменты на Go", ("coding",)),
    ("Desktop-приложения под Windows", "настольные приложения", ("coding",)),
    ("Служебные инструменты и скрипты", "автоматизация рутины, обработка данных",
     ("coding", "knowledge")),
)


# Оценки AA, сознательно не входящие в Personal (вес 0). Отдельный реестр:
# в BENCHMARK_META нулевых записей нет, иначе они бы попали в таблицу
# доски, группы категорий и разбор балла на странице модели.
# Формат: (название группы, суммарный официальный вес AA, состав, причина).
EXCLUDED_EVALUATIONS = (
    (
        "Science — целиком",
        25,
        "Terminal-Bench-Science 15% и FrontierPhysics 10%",
        "Научные исследования в терминале и исследовательские задачи по физике. "
        "В повседневной разработке такого стека научной работы нет, поэтому "
        "четверть официального индекса сознательно заменена усиленным кодингом.",
    ),
    (
        "HLE-Diamond внутри General",
        10,
        "HLE-Diamond 10%",
        "Сложнейшие академические вопросы на рассуждение и знания. Они не входят "
        "в повседневный поток разработки, поэтому из категории General взят "
        "только Omniscience: фактическая точность и устойчивость к галлюцинациям.",
    ),
)
EXCLUDED_SHORT = (
    "Сознательно не взяты категория Science целиком (Terminal-Bench-Science "
    "и FrontierPhysics — научные исследования и физика) и HLE-Diamond внутри General "
    "(академический экзамен): такой работы в профиле разработчика нет."
)
EXCLUDED_RESIDUAL_NOTE = (
    "Вес 0 — не значит «не влияет совсем»: оценки с нулевым весом всё равно "
    "участвуют в восстановлении AA-Briefcase из официального индекса AA "
    "(residual-формула). При согласованных данных AA этот вклад "
    "самокомпенсируется, а при рассогласовании влияет на восстановленную "
    "деловую оценку."
)


# Цена (blended) для страницы методики и блока на доске: формула считается
# в blended_price, здесь — тексты, оговорки и замороженные примеры.
# Примеры фиксированы входами, а не живым снапшотом: sync не должен молча
# менять цифры в прозе методики.
PRICE_DESCRIPTION = (
    "Колонка «$/1M» показывает blended-цену за 1M токенов по пропорции "
    "кэш : вход : выход 7:2:1 — той же, которой Artificial Analysis считает "
    "свою blended-цену на странице модели; sync при каждом обновлении "
    "сверяет её с напечатанной AA canary-проверкой. Цена кэша выводится из "
    "скидки на странице: кэш = вход × (1 − скидка / 100); нет скидки — кэш "
    "считается по цене входа. Итог: цена = (7 × кэш + 2 × вход + 1 × выход) / 10."
)
PRICE_SHORT = (
    "«$/1M» — blended-цена за 1M токенов по пропорции кэш : вход : выход "
    "7:2:1: условная list price при одинаковом для всех моделей допущении "
    "о смеси токенов, а не измеренная стоимость задачи и не самая "
    "объективная оценка реальных трат."
)
PRICE_CAVEATS = (
    "Допущение 7:2:1 означает, что 70% токенов — кэш-хиты, 20% — обычный "
    "вход и 10% — выход. Реальная смесь зависит от сценария: в длинной "
    "агентной сессии с повторяющимся контекстом кэш-хитов много, в "
    "коротких разовых вопросах их почти нет. У моделей с большой скидкой "
    "на кэш итог меняется в разы в зависимости от этого допущения.",
    "Цена берётся со страницы AA у провайдера по умолчанию; у open-weights "
    "моделей другой провайдер может держать другую цену, а доступ по "
    "подписке вообще не тарифицируется за токен.",
    "Цена за миллион токенов не равна стоимости решённой задачи: модели "
    "тратят разное число токенов на задачу и работают на разных уровнях "
    "усилия (effort), а дешёвая модель может потребовать больше попыток. "
    "Поэтому рядом с ценой всегда смотрите итоговый балл.",
)
PRICE_TASK_CAVEATS = (
    "Колонка «$/task» показывает напечатанную AA стоимость одной задачи "
    "Intelligence Index: AA измеряет фактические токены своих прогонов "
    "(вход, кэш и выход) и взвешивает их по своему индексу. Это не "
    "пересчёт под наш Personal Index и не цена вашей конкретной задачи.",
    "Цена за задачу известна не для всех моделей: AA публикует её только "
    "для моделей, прошедших оценку Intelligence Index; у остальных — "
    "«N/A».",
    "Оценка задачи зависит от effort: у части моделей effort этой оценки "
    "отличается от effort итогового балла — на странице модели это помечено.",
    "Внутри длинных прогонов AA доля кэш-хитов входного контекста около "
    "97% — в коротких пользовательских сессиях кэш-эффект обычно слабее, "
    "поэтому порядок моделей по цене за задачу в ваших задачах может "
    "отличаться от AA.",
)
PRICE_EXAMPLES = (
    {"label": "Claude Sonnet 5.5, тестовая фикстура",
     "input": 2.0, "output": 10.0, "cache_discount": 95},
    {"label": "DeepSeek V4.1 Flash 1017, снимок AA",
     "input": 0.3, "output": 1.2, "cache_discount": 98},
)


def rated_model_ids(external_models: dict) -> list[str]:
    """Оценённые модели (personal не null) по убыванию балла, затем id."""
    return sorted(
        (mid for mid, e in external_models.items() if e.get("personal") is not None),
        key=lambda mid: (-external_models[mid]["personal"], mid),
    )


def board_model_ids(external_models: dict) -> set[str]:
    """Строки доски: оценённые по Personal плюс Progress-only модели."""
    return {
        mid
        for mid, e in external_models.items()
        if e.get("personal") is not None or e.get("progress_index") is not None
    }


def _clip(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _basket(aa_version: str | None) -> dict | None:
    """Корзина версии AA или None, если версии нет в реестре.

    Патч-версия принятой корзины (5.1.2 при корзине 5.1.1 или 5.1)
    резолвится в ближайшую зарегистрированную по отбрасыванию хвостовых
    компонентов: доступность корзины — не принятие версии (снапшот с
    патч-версией sync пишет только после сверки методики, см. sync_aa),
    а лишь то, чем читать уже принятую запись."""
    if aa_version is None:
        return None
    version = str(aa_version)
    while version:
        basket = BASKETS.get(version)
        if basket is not None:
            return basket
        if "." not in version:
            return None
        version = version.rsplit(".", 1)[0]
    return None


def _version_parts(aa_version) -> tuple[int, ...] | None:
    """Числовые компоненты версии (`5.1.1` -> (5, 1, 1)) или None."""
    if aa_version is None:
        return None
    parts = str(aa_version).split(".")
    if not parts or not all(p.isdigit() for p in parts):
        return None
    return tuple(int(p) for p in parts)


def is_patch_variant_of(aa_version, base_version) -> bool:
    """Патч-вариант версии: та же минорная линия (первые два компонента),
    не меньше трёх компонентов и не сама базовая версия.
    `5.1.2` — патч-вариант `5.1.1`; `5.2.1` и `5.1` — нет."""
    variant = _version_parts(aa_version)
    base = _version_parts(base_version)
    if variant is None or base is None or len(base) < 2 or len(variant) < 3:
        return False
    return variant != base and variant[:2] == base[:2]


def aa_version_is_current(aa_version, base_version: str | None = None) -> bool:
    """Версия — закреплённая (или заданная базовая) или её патч-вариант
    (та же корзина после сверки методики в sync)."""
    base = EXPECTED_AA_INDEX_VERSION if base_version is None else str(base_version)
    text = "" if aa_version is None else str(aa_version)
    return text == base or is_patch_variant_of(text, base)


def basket_keys(aa_version: str | None) -> tuple | None:
    """Ключи корзины версии AA или None, если версии нет в реестре."""
    basket = _basket(aa_version)
    return basket["keys"] if basket else None


def official_weights(aa_version: str | None) -> dict | None:
    """Официальные веса корзины версии AA или None, если версии нет в реестре."""
    basket = _basket(aa_version)
    return basket["official_weights"] if basket else None


def weights_fingerprint() -> str:
    """Автоматический отпечаток чисел формулы: веса Personal, пропорция
    blended-цены, отображение бенчмарк→категория и корзины (ключи и
    официальные веса). Меняется сам при смене любого из чисел;
    описательные тексты в отпечаток не входят."""
    payload = {
        "personal_weights": PERSONAL_WEIGHTS,
        "price_blend_weights": PRICE_BLEND_WEIGHTS,
        "arena_conversion": {
            "intercept": ARENA_COMP_INTERCEPT,
            "slope": ARENA_COMP_SLOPE,
            "clip": [0.0, 100.0],
            "min_votes": ARENA_MIN_VOTES,
        },
        "categories": {cat: list(keys) for cat, keys in CATEGORY_GROUPS.items()},
        "baskets": {
            version: {
                "keys": list(basket["keys"]),
                "official_weights": basket["official_weights"],
            }
            for version, basket in BASKETS.items()
        },
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return digest_bytes(raw)


def briefcase_norm_unclipped(aa_index: float, evaluations: dict, aa_version: str | None) -> float:
    """Residual-нормировка AA-Briefcase без клемпа (canary для sync)."""
    basket = _basket(aa_version)
    if basket is None:
        raise ValueError(f"неизвестная версия AA: {aa_version}")
    weights = basket["official_weights"]
    others = sum(
        weights[k] * float(evaluations[k])
        for k in basket["keys"]
        if k != "aa_briefcase"
    )
    return (float(aa_index) - others) / weights["aa_briefcase"]


def briefcase_is_out_of_range(evaluations, aa_index, aa_version) -> bool:
    """Восстановленный Briefcase вне шкалы 0–100 или False при null-полях."""
    basket = _basket(aa_version)
    if aa_index is None or basket is None:
        return False
    if any(evaluations.get(k) is None for k in basket["keys"]):
        return False
    raw = briefcase_norm_unclipped(aa_index, evaluations, aa_version)
    return not (0.0 <= raw <= 100.0)


def briefcase_norm(aa_index: float, evaluations: dict, aa_version: str | None) -> float:
    """Residual-нормировка AA-Briefcase (публикуется только как Elo), клемп 0..100."""
    return _clip(briefcase_norm_unclipped(aa_index, evaluations, aa_version))


def validate_evaluations(evaluations: dict, aa_index, aa_version: str | None = None) -> list[str]:
    """Проблемы вектора подоценок по корзине версии записи; пустой список = валиден.

    Без версии — корзина закреплённой версии (совместимость старых вызовов);
    версия вне реестра корзин — проблема с её именем."""
    keys = basket_keys(aa_version or EXPECTED_AA_INDEX_VERSION)
    if keys is None:
        return [f"неизвестная версия AA: {aa_version}"]
    percent_keys = _percent_keys(keys)
    problems: list[str] = []
    for key in sorted(set(evaluations) - set(keys)):
        problems.append(f"неожиданная подоценка {key}")
    if aa_index is None or not (0 <= float(aa_index) <= 100):
        problems.append(f"aa_index вне 0..100: {aa_index!r}")
    for key in keys:
        if key not in evaluations or evaluations[key] is None:
            problems.append(f"отсутствует подоценка {key}")
            continue
        try:
            value = float(evaluations[key])
        except (TypeError, ValueError):
            problems.append(f"подоценка {key} не число: {evaluations[key]!r}")
            continue
        if key == "aa_briefcase":
            if value <= 0:
                problems.append(f"aa_briefcase (Elo) должен быть > 0: {value}")
        elif key in percent_keys and not (0 <= value <= 100):
            problems.append(f"подоценка {key} вне 0..100: {value}")
    return problems


def _number_or_none(value) -> float | None:
    """Число как float; bool и нечисла — None (единый числовой страж)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def progress_fields(entry: dict) -> dict:
    """Поля Progress записи: пара (значение, версия) или оба None."""
    value = _number_or_none((entry or {}).get("progress_index"))
    return {
        "progress_index": value,
        "progress_index_version": (
            entry.get("progress_index_version") if value is not None else None
        ),
    }


def normalized_pricing(pricing) -> dict | None:
    """Сырой блок `pricing` записи снапшота → нормализованный или None.

    Валиден при числовых input/output ≥ 0 и cache_discount 0–100 либо None
    (скидки на странице не было). Всё прочее (не dict, нет одной из цен,
    отрицательные, bool вместо числа) — None: цена вспомогательна, битый
    блок не должен ломать генерацию индекса.

    Опциональные поля цены задачи (`cost_per_task`, токены на задачу,
    `task_cost_effort`) валидируются по отдельности: невалидное или
    отсутствующее поле просто не попадает в результат — блок при этом
    остаётся валиден по базовым ценам.
    """
    if not isinstance(pricing, dict):
        return None

    input_price = _number_or_none(pricing.get("input"))
    output_price = _number_or_none(pricing.get("output"))
    if input_price is None or output_price is None:
        return None
    if input_price < 0 or output_price < 0:
        return None
    discount_raw = pricing.get("cache_discount")
    if discount_raw is None:
        discount = None
    else:
        discount = _number_or_none(discount_raw)
        if discount is None or not (0 <= discount <= 100):
            return None
    normalized = {
        "input": input_price,
        "output": output_price,
        "cache_discount": discount,
    }
    cost = _number_or_none(pricing.get("cost_per_task"))
    if cost is not None and cost >= 0:
        normalized["cost_per_task"] = float(cost)
    for key in ("input_tokens_per_task", "output_tokens_per_task"):
        tokens = _number_or_none(pricing.get(key))
        if tokens is not None and tokens >= 0 and float(tokens).is_integer():
            normalized[key] = int(tokens)
    effort_raw = pricing.get("task_cost_effort")
    if isinstance(effort_raw, str):
        effort = effort_raw.split(",")[0].strip().lower()
        if effort:
            normalized["task_cost_effort"] = effort
    return normalized


def _blended_from_normalized(norm) -> float | None:
    """Blended по уже нормализованному `pricing` (ядро без ре-нормализации)."""
    if norm is None:
        return None
    discount = norm["cache_discount"] or 0.0
    cache_price = norm["input"] * (1.0 - discount / 100.0)
    w_cache, w_in, w_out = PRICE_BLEND_WEIGHTS
    return (
        w_cache * cache_price + w_in * norm["input"] + w_out * norm["output"]
    ) / (w_cache + w_in + w_out)


def blended_price(pricing) -> float | None:
    """Blended-цена $/1M по закреплённой пропорции 7:2:1 (кэш : вход : выход).

    Цена кэша выводится из скидки; нет скидки — кэш по цене входа.
    Нет валидного `pricing` → None. Без округления (округляет только UI).
    """
    return _blended_from_normalized(normalized_pricing(pricing))


def price_example_rows() -> list[dict]:
    """Разобранные примеры blended-цены для страницы методики.

    Входы заморожены в PRICE_EXAMPLES; числа здесь — штатная
    blended_price от тех же входов плюс вклады компонентов и
    контрфактуал без кэш-скидки. Числовые поля — для тестов,
    отформатированные строки — для шаблона.
    """
    def fmt(value: float) -> str:
        if value >= 0.1:
            return f"${value:.2f}"
        return f"${value:.3f}"

    w_cache, w_in, w_out = PRICE_BLEND_WEIGHTS
    rows = []
    for ex in PRICE_EXAMPLES:
        inp = float(ex["input"])
        outp = float(ex["output"])
        disc = float(ex["cache_discount"])
        pricing = {"input": inp, "output": outp, "cache_discount": disc}
        blended = blended_price(pricing)
        without_discount = blended_price({**pricing, "cache_discount": None})
        cache_price = inp * (1.0 - disc / 100.0)
        parts = {
            "cache": w_cache * cache_price,
            "input": w_in * inp,
            "output": w_out * outp,
        }
        total = sum(parts.values())
        shares = {k: round(100.0 * v / total) for k, v in parts.items()}
        rows.append({
            "label": str(ex["label"]),
            "input": inp,
            "output": outp,
            "cache_discount": disc,
            "cache_price": cache_price,
            "blended": blended,
            "without_cache_discount": without_discount,
            "shares": shares,
            "text": (
                f"{ex['label']}: вход {fmt(inp)}, выход "
                f"{fmt(outp)}, кэш −{disc:.0f}% → цена "
                f"кэша {fmt(cache_price)} → blended ${blended:.4f} за 1M "
                f"(вклады в формулу: кэш {shares['cache']}%, вход "
                f"{shares['input']}%, выход {shares['output']}%). Без скидки "
                f"на кэш по той же пропорции вышло бы "
                f"${without_discount:.2f} за 1M."
            ),
        })
    return rows


def _weighted_average(values: dict, keys) -> float | None:
    """Взвешенное среднее по весам Personal для доступных ключей; None без них."""
    avail = [k for k in keys if k in values]
    total_w = sum(PERSONAL_WEIGHTS.get(k, 0) for k in avail)
    if not avail or total_w <= 0:
        return None
    return sum(PERSONAL_WEIGHTS.get(k, 0) * values[k] for k in avail) / total_w


def _personal_calc(evaluations: dict, aa_index, aa_version: str | None, frozen: bool = False, arena_comp: float | None = None):
    """(personal, categories, briefcase_norm, briefcase_out_of_range).

    Один проход residual: неклемпнутое значение даёт и нормировку, и флаг
    выхода за шкалу. Правила — как у публичного personal_and_categories ниже."""
    null_cats = {key: None for key in CATEGORY_KEYS}
    basket = _basket(aa_version)
    if aa_index is None or basket is None:
        return None, null_cats, None, False
    keys = basket["keys"]
    present = {
        k: float(evaluations[k])
        for k in keys
        if evaluations.get(k) is not None
    }
    full = len(present) == len(keys)
    bnorm = None
    b_out = False
    if full and "aa_briefcase" in present:
        raw = briefcase_norm_unclipped(aa_index, present, aa_version)
        b_out = not (0.0 <= raw <= 100.0)
        bnorm = _clip(raw)
    if bnorm is not None:
        present["aa_briefcase"] = bnorm
    else:
        # Residual невозможен: сырой Elo в категории не подмешиваем.
        present.pop("aa_briefcase", None)
    if arena_comp is not None:
        present["arena_webdev"] = float(arena_comp)
        formula_keys = (*keys, "arena_webdev")
    else:
        formula_keys = keys
    categories = {
        cat: _weighted_average(present, cat_keys)
        for cat, cat_keys in CATEGORY_GROUPS.items()
    }
    if not full:
        return None, categories, None, b_out
    if frozen and not _FORMULA_KEYS_AA.issubset(set(keys)):
        return None, categories, None, b_out
    if bnorm is None:
        return None, categories, None, b_out
    personal = _weighted_average(present, formula_keys)
    if personal is None:
        return None, categories, None, b_out
    return personal, categories, bnorm, b_out


def personal_and_categories(evaluations: dict, aa_index, aa_version: str | None, frozen: bool = False, arena_comp: float | None = None):
    """(personal, categories, briefcase_norm) или (None, категории, None).

    Расчёт идёт по корзине версии записи: веса привязаны к тождеству
    бенчмарка, отсутствующий в корзине бенчмарк в расчёт не входит,
    веса нормируются на присутствующие. Категории считаются независимо
    по доступным ключам своих групп. Для замороженной записи итог
    возможен, только когда её корзина покрывает все бенчмарки формулы
    с весом больше 0; иначе итог None (секция подставит зафиксированное
    значение), категории при этом могут быть числовыми. Residual
    требует полного вектора корзины. Импутации нет."""
    personal, categories, bnorm, _b_out = _personal_calc(
        evaluations, aa_index, aa_version, frozen=frozen, arena_comp=arena_comp
    )
    return personal, categories, bnorm


def load_snapshot(path: Path | None = None) -> dict | None:
    path = path or SNAPSHOT_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None


def read_snapshot(path: Path) -> tuple[bytes, dict | None]:
    """(сырые байты, распарсенный снимок или None) одним чтением файла.

    Отсутствующий файл — (b"", None); битый JSON — (байты как есть, None),
    чтобы дайджест по сегменту всё равно менялся, а генерация не падала.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return b"", None
    try:
        return raw, json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return raw, None


def canonical_bytes(raw: bytes) -> bytes:
    """Приводит байты к канонической форме (переводы строк → LF).

    Git хранит текстовые файлы с LF, но в working tree на Windows они
    получают CRLF (`core.autocrlf=true`). Дайджест не должен зависеть
    от этого: иначе значение, посчитанное на Windows, «устаревает» при
    checkout на Linux (прецедент — журнал вердиктов в elo.py).
    """
    return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def _digest_bytes_no_checked(raw: bytes) -> bytes:
    """Байты для дайджеста снимка AA: checked_at (дата последней проверки)
    исключён — успешный неизменённый sync обновляет только её, и индекс
    при этом пересобираться НЕ должен. Поле удаляется из распарсенного
    JSON; битый JSON или не-объект — байты как есть (дайджест меняется
    на любом изменении, как раньше)."""
    if not raw or b'"checked_at"' not in raw:
        return canonical_bytes(raw)
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return canonical_bytes(raw)
    if not isinstance(obj, dict) or "checked_at" not in obj:
        return canonical_bytes(raw)
    obj = {k: v for k, v in obj.items() if k != "checked_at"}
    return json.dumps(obj, ensure_ascii=False, sort_keys=True).encode("utf-8")


def hash_file_into(hasher, path: Path, *, canonical: bool = False,
                   exclude_checked=False) -> None:
    """Обновляет хэшер содержимым файла; отсутствующий — пустой сегмент."""
    try:
        data = path.read_bytes()
    except OSError:
        data = b""
    if exclude_checked:
        hasher.update(_digest_bytes_no_checked(data))
    else:
        hasher.update(canonical_bytes(data) if canonical else data)


def file_sha256(path: Path, *, canonical: bool = False) -> str:
    """sha256 содержимого файла; отсутствующий — sha256 пустых данных."""
    h = hashlib.sha256()
    hash_file_into(h, path, canonical=canonical)
    return h.hexdigest()


def record_aa_version(entry: dict, snapshot_version=None):
    """Версия AA записи: своя (замороженная) или верхнего уровня снимка."""
    return entry.get("aa_index_version") or snapshot_version


def digest_bytes(data: bytes) -> str:
    """sha256 канонических (LF) байтов — единый способ дайджеста снимка."""
    return hashlib.sha256(canonical_bytes(data)).hexdigest()


def digest_bytes_pair(aa_bytes: bytes, arena_bytes: bytes) -> str:
    """sha256 канонических байтов пары снапшотов (AA, Arena) с разделителем.
    checked_at AA-снапшота в дайджест не входит (дата проверки — не данные)."""
    h = hashlib.sha256()
    h.update(_digest_bytes_no_checked(aa_bytes or b""))
    h.update(b"\n")
    h.update(canonical_bytes(arena_bytes or b""))
    return h.hexdigest()


_DIGEST_CACHE: dict = {}


def external_digest(
    snapshot_path: Path | None = None,
    arena_snapshot_path: Path | None = None,
) -> str:
    """sha256 канонических байтов снапшотов AA и Arena (сегменты с разделителем).

    Канонизация к LF обязательна: дайджест персистится в index.json и
    должен совпадать между Windows (CRLF в working tree) и Linux CI.
    Отсутствующий файл — пустой сегмент. Результат мемо по stat-ключу
    (путь, размер, mtime_ns): дайджест входит в ключ мемо доски и
    пересчёт содержимого на каждый запрос — чистый оверхед.
    checked_at AA-снапшота в дайджест не входит: неизменённый sync
    обновляет только её, а индекс при этом не пересобирается.
    """
    aa_path = snapshot_path or SNAPSHOT_PATH
    arena_path = arena_snapshot_path or ARENA_SNAPSHOT_PATH

    def _stat_key(p: Path):
        try:
            st = p.stat()
            return (str(p), st.st_size, st.st_mtime_ns)
        except OSError:
            return (str(p), None, None)

    cache_key = (_stat_key(aa_path), _stat_key(arena_path))
    hit = _DIGEST_CACHE.get("value")
    if hit is not None and hit[0] == cache_key:
        return hit[1]
    h = hashlib.sha256()
    hash_file_into(h, aa_path, canonical=True, exclude_checked=True)
    h.update(b"\n")
    hash_file_into(h, arena_path, canonical=True)
    value = h.hexdigest()
    _DIGEST_CACHE.clear()
    _DIGEST_CACHE["value"] = (cache_key, value)
    return value


def iter_history_records(path: Path):
    """Поток валидных dict-строк истории; битые и не-object строки пропускаются."""
    try:
        fh = path.open("r", encoding="utf-8")
    except OSError:
        return
    with fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                yield obj


def load_history_last_seen(path: Path | None = None, only: set[str] | None = None) -> dict:
    """Последнее fetch-значение по slug во всём файле истории.

    Возвращает готовые поля записи снимка с `last_seen_at` и
    `aa_index_version` строки. Поздние строки ушедшую модель не
    содержат — сканируется весь файл, а не только последняя строка;
    `only` ограничивает набор slug (sync запрашивает только ушедшие).
    """
    result: dict = {}
    for obj in iter_history_records(path or HISTORY_PATH):
        models = obj.get("models")
        if not isinstance(models, dict):
            continue
        for slug, entry in models.items():
            if only is not None and slug not in only:
                continue
            if not isinstance(entry, dict):
                continue
            seen_record = entry
            record = {
                "effort_used": seen_record.get("effort_used"),
                "aa_index": seen_record.get("aa_index"),
                "evaluations": seen_record.get("evaluations", {}),
                "last_seen_at": obj.get("fetched_at"),
                "aa_index_version": obj.get("aa_index_version"),
            }
            if seen_record.get("pricing") is not None:
                record["pricing"] = seen_record["pricing"]
            _pf = progress_fields(seen_record)
            if _pf["progress_index"] is not None:
                record.update(_pf)
            result[slug] = record
    return result


def append_history_if_changed(
    fetched_models: dict,
    aa_index_version: str,
    fetched_at: str,
    path: Path | None = None,
    *,
    version_field: str = "aa_index_version",
) -> bool:
    """Дописывает строку истории, если fetch-часть изменилась. True — дописана.

    Сравнение — с последней валидной строкой (битые/не-object строки
    пропускаются общим парсером, дубль при битой последней строке не пишется).
    `version_field` — имя поля версии в строке (AA: aa_index_version,
    Arena: leaderboard_date); дефолт сохраняет байтовый формат AA-истории.
    """
    path = path or HISTORY_PATH
    last: dict | None = None
    for obj in iter_history_records(path):
        if isinstance(obj.get("models"), dict):
            last = obj
    if (
        last is not None
        and last.get("models") == fetched_models
        and last.get(version_field) == aa_index_version
    ):
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "fetched_at": fetched_at,
        version_field: aa_index_version,
        "models": fetched_models,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return True


def write_json_atomic(path: Path, payload, *, indent=2, sort_keys=False,
                      trailing_newline=False, mkdir=False) -> None:
    """Атомарная запись JSON (tmp + replace) — единый путь для
    index.json (elo.py) и снапшота (sync_aa.py) с сохранением
    байтового формата каждого вызывающего места."""
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        payload, ensure_ascii=False, indent=indent, sort_keys=sort_keys
    )
    if trailing_newline:
        text += "\n"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def snapshot_entry_for(model_id: str, snapshot: dict | None) -> dict:
    """Сырая запись снапшота одной записи реестра ({} если модели нет в AA).

    id записи реестра — AA slug напрямую (таблицы соответствий нет).
    """
    if not snapshot:
        return {}
    return (snapshot.get("models", {}) or {}).get(model_id) or {}


def section_meta(section: dict) -> dict:
    """Публичные метаданные снимка для шаблонов и экспортов:
    fetched_at (последнее изменение данных AA), checked_at (последний
    успешный sync — даже без изменений; у снимков до введения поля равен
    fetched_at) и версия AA. Служебный отпечаток весов остаётся внутри
    секции индекса."""
    fetched_at = section.get("fetched_at")
    return {
        "fetched_at": fetched_at,
        "checked_at": section.get("checked_at") or fetched_at,
        "arena_fetched_at": section.get("arena_fetched_at"),
        "aa_index_version": section.get("aa_index_version"),
    }


def _null_entry() -> dict:
    return {
        "personal": None,
        "categories": {key: None for key in CATEGORY_KEYS},
        "aa_index": None,
        "effort_used": None,
        "briefcase_norm": None,
        "briefcase_out_of_range": False,
        "price": None,
        "task_price": None,
        "task_input_tokens": None,
        "task_output_tokens": None,
        "task_cost_effort": None,
        "pricing": None,
        "frozen": False,
        "personal_fixed": False,
        "display_fixed": False,
        "progress_index": None,
        "progress_index_version": None,
        "last_seen_at": None,
        "aa_index_version": None,
        "arena_rating": None,
        "arena_ci": None,
        "arena_votes": None,
        "arena_rank": None,
        "arena_effort": None,
        "arena_comp": None,
        "arena_frozen": False,
    }


def build_external_section(model_ids, snapshot: dict | None, arena_snapshot: dict | None = None) -> dict:
    """Секция `external` для index.json. Без сети и без падений:
    отсутствующий снапшот даёт null-значения моделей."""
    section = {
        "weights_fingerprint": weights_fingerprint(),
        "aa_index_version": None,
        "price_blend_version": PRICE_BLEND_VERSION,
        "fetched_at": None,
        "checked_at": None,
        "arena_fetched_at": None,
        "models": {},
    }
    if not snapshot:
        section["models"] = {mid: _null_entry() for mid in model_ids}
        return section
    section["aa_index_version"] = snapshot.get("aa_index_version")
    section["fetched_at"] = snapshot.get("fetched_at")
    # checked_at — последняя успешная проверка (даже без изменений данных);
    # у снимков до введения поля совпадает с fetched_at. В external_digest
    # не входит (генерируется из canonical-bytes снапшотов — digest_bytes_pair
    # обязан исключать checked_at, см. sync-check поля ниже).
    section["checked_at"] = snapshot.get("checked_at") or snapshot.get("fetched_at")
    section["arena_fetched_at"] = (arena_snapshot or {}).get("fetched_at")
    snap_models = snapshot.get("models", {})
    arena_models = (arena_snapshot or {}).get("models", {}) or {}
    for mid in model_ids:
        entry = snap_models.get(mid)
        if not entry:
            section["models"][mid] = _null_entry()
            continue
        evaluations = entry.get("evaluations", {})
        entry_version = record_aa_version(entry, section["aa_index_version"])
        is_frozen = bool(entry.get("frozen"))
        arena_entry = arena_models.get(mid) or {}
        arena_rating = _number_or_none(arena_entry.get("score"))
        arena_votes_raw = arena_entry.get("votes")
        arena_comp = arena_component(arena_rating, arena_votes_raw)
        personal, categories, bnorm, b_out = _personal_calc(
            evaluations, entry.get("aa_index"), entry_version,
            frozen=is_frozen, arena_comp=arena_comp,
        )
        personal_fixed = False
        if personal is None and is_frozen:
            fixed_value = _number_or_none(entry.get("frozen_personal"))
            if fixed_value is not None:
                personal = fixed_value
                personal_fixed = True
        # «≈» пользователю — по эре: зафиксированная оценка ИЛИ чужая эра
        # (пересчитанная текущими весами из старых цифр всё равно измерена
        # на старых версиях заданий). См. design D5 change aa-progress-index.
        section_version = section["aa_index_version"]
        era_mismatch = bool(
            is_frozen
            and section_version is not None
            and entry_version != section_version
        )
        display_fixed = bool(personal_fixed or era_mismatch)
        _pf = progress_fields(entry)
        progress_value = _pf["progress_index"]
        progress_version = _pf["progress_index_version"] or (
            PROGRESS_INDEX_VERSION if progress_value is not None else None
        )
        norm_pricing = normalized_pricing(entry.get("pricing"))
        task_fields = norm_pricing or {}
        section["models"][mid] = {
            "personal": personal,
            "categories": categories,
            "aa_index": entry.get("aa_index"),
            "effort_used": entry.get("effort_used"),
            "briefcase_norm": bnorm,
            "briefcase_out_of_range": b_out,
            "price": _blended_from_normalized(norm_pricing),
            "task_price": task_fields.get("cost_per_task"),
            "task_input_tokens": task_fields.get("input_tokens_per_task"),
            "task_output_tokens": task_fields.get("output_tokens_per_task"),
            "task_cost_effort": task_fields.get("task_cost_effort"),
            "pricing": norm_pricing,
            "frozen": is_frozen,
            "personal_fixed": personal_fixed,
            "display_fixed": display_fixed,
            "progress_index": progress_value,
            "progress_index_version": progress_version,
            "last_seen_at": entry.get("last_seen_at"),
            "aa_index_version": entry_version,
            "arena_rating": arena_rating,
            "arena_ci": _number_or_none(arena_entry.get("ci_95")),
            "arena_votes": arena_votes_raw,
            "arena_rank": arena_entry.get("rank"),
            "arena_effort": arena_entry.get("effort"),
            "arena_comp": arena_comp,
            "arena_frozen": bool(arena_entry.get("frozen")) if arena_entry else False,
        }
    return section
