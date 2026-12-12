---
description: "Прогон модели A на задаче бенчмарка. Читает task.md, изучает код проекта, пишет ответ в data/answers/T-NNN/modelA.md"
---

> **Устаревший контур V1 (Benchmark V2).** Ручной путь прогонов/судейства заменяется внешним рейтингом AA (Personal Index). См. `openspec/changes/benchmark-v2-personal-index/design.md` §8. Файл сохранён для архивных матчей T-001; новые модели на него не заводятся с фазы 2.

Загрузи скилл `benchmark-run-a` через tool `skill` с `id: benchmark-run-a` и выполни его полностью, сам сделай анализ и запиши ответ.

Перед началом прочитай `AGENTS.md`.

Аргументы: $ARGUMENTS

Если аргумент — task-id вида T-NNN, используй его. Без него используй `current_task` из `data/settings.yaml`, иначе последнюю созданную задачу.
