# Протокол систематического обзора предметного поля

**Проект:** LLM Inference Performance & Reliability Survey  
**Версия:** 1.1 — терминология поиска уточнена без изменения научного охвата  
**Дата протокола:** 2026-08-29; уточнение 2026-09-08  
**Статус:** исходный протокол утверждён 2026-08-29; миграция RQ/SF/SO утверждена 2026-09-08

## 1. Рабочее название

**Русский:** Стохастические модели производительности и надёжности инференса больших языковых моделей при токен-зависимых нагрузках, деградации и восстановлении ресурсов: систематический обзор предметного поля.

**English:** Stochastic Performance and Reliability Models for Large Language Model Inference under Token-Dependent Workloads, Resource Degradation, and Recovery: A Systematic Scoping Review.

## 2. Цель

Систематизировать математические и экспериментальные подходы к моделированию производительности и надёжности LLM-инференса; сопоставить предположения моделей с механизмами современных serving-систем; определить подтверждённые пробелы, относящиеся к трём планируемым статьям диссертации.

## 3. Исследовательские вопросы

- **RQ1 — Service process.** Какие признаки запроса, нагрузки и аппаратно-программной конфигурации используются для описания распределения времени обслуживания LLM-инференса, включая prefill/decode и неопределённую длину вывода?
- **RQ2 — Queueing and batching.** Какие модели массового обслуживания и планирования отражают batching, continuous batching, конкуренцию за ресурсы, ограничения KV-cache и неоднородность запросов, и при каких предположениях они применимы?
- **RQ3 — Degradation and recovery.** Как системная литература моделирует fail-slow, деградацию ресурсов, отказ, восстановление и совместные показатели производительности и надёжности?
- **RQ4 — Workflow composition.** Какие методы используются для оценки end-to-end распределения времени завершения и вероятности выполнения до deadline в последовательных, fork--join и retry-содержащих LLM-процессах?

Сквозная цель синтеза **SO1 — Evidence, validation and research gaps:** сопоставить типы валидации, расхождения между модельными предпосылками и реальными механизмами обслуживания, а также границы исследовательских пробелов, подтверждаемые воспроизводимым поиском. SO1 не является отдельным предметным вопросом и связывается с RQ1--RQ4 через журнал утверждений.

## 4. Дизайн и границы корпуса

Обзор проводится как systematic scoping review и документируется по PRISMA-ScR.

Корпус имеет два слоя:

1. **Core LLM layer:** публикации 2022 года и позднее, непосредственно посвящённые LLM inference/serving.
2. **Foundational layer:** более ранние и смежные работы по queueing, reliability, performability, queues in random environments и stochastic workflow composition без нижней временной границы, если метод переносим на объект исследования.

Дата верхней границы равна дате последнего полного запуска поиска и фиксируется в `data/search-log.csv`. Перед подачей статьи выполняется update search.

В обзор допускаются peer-reviewed публикации и значимые preprints. Для preprint фиксируются статус и версия; при наличии опубликованной версии используется она, а связь версий сохраняется.

## 5. Источники и роли инструментов

- **OpenAlex/Sider Scholar:** первичное широкое обнаружение, поиск по DOI/OpenAlex ID и поиск по цитатным связям.
- **SciSpace:** семантический поиск и первичное структурированное извлечение признаков.
- **Consensus:** проверка узких утверждений, поиск ближайшего prior art и контрпримеров.
- **Прямой воспроизводимый поиск:** IEEE Xplore, ACM Digital Library и arXiv образуют обязательный англоязычный контур; OpenAlex используется для широкого обнаружения и поиска по цитатным связям, CyberLeninka --- для русскоязычного контура.
- **Дополнительные издательские источники:** ScienceDirect используется для поиска по полям title/abstract/keywords и проверки полных текстов с явной регистрацией ограничений экспорта; SpringerLink --- для целевой проверки метаданных и фундаментальных работ. Scopus и Web of Science не входят в выбранный обязательный контур данной рабочей версии. Это ограничение явно учитывается в выводах об охвате.
- **Zotero:** основное хранилище библиографических записей и PDF.

Результат AI-поиска или AI-summary не считается доказательством. Научное утверждение может перейти в статус `VERIFIED` только после проверки оригинального abstract/full text; для существенных и novelty-утверждений требуется full text.

## 6. Семейства запросов

Шесть семейств поиска SF1--SF6 и русскоязычные варианты хранятся в `appendices/search-strategies.tex`. Они не совпадают один-к-одному с RQ: SF3 и SF4 относятся к RQ3, SF5 --- к RQ4, а SF6 может поддерживать несколько RQ. Для каждого источника сохраняются точная строка, дата, фильтры, количество найденных и экспортированных записей.

Любое изменение строки создаёт новую запись и новый `query_id`; прошлый запуск не перезаписывается.

## 7. Критерии включения

Работа включается в **core layer**, если она:

- исследует inference/serving большой языковой или autoregressive transformer-модели;
- содержит математическую модель, системные измерения, simulation или воспроизводимый performance/reliability analysis;
- сообщает достаточно информации хотя бы об объекте, workload, метриках и validation;
- помогает ответить минимум на один RQ.

Работа включается в **foundational layer**, если она:

- предлагает непосредственно переносимый метод queueing, reliability, performability или workflow composition;
- нужна для определения математического аппарата или проверки его предположений;
- явно связывается в матрице с одним из RQ и компонентом LLM-системы.

Работа с системными измерениями допускается без новой аналитической модели, если её данные нужны для проверки предпосылок о времени обслуживания, пакетировании, нагрузке, конкуренции за ресурсы или деградации.

## 8. Критерии исключения

- Только обучение модели, качество ответа или оптимизация kernel без связи с рассматриваемой системной моделью.
- Reliability означает factuality, hallucination, safety или semantic robustness, а не работоспособность/своевременность системы.
- Agent framework не содержит модели или измерений latency, reliability либо resource behavior.
- Benchmark не раскрывает условия и не предоставляет данных, пригодных для проверки assumptions.
- Дубликат или устаревший preprint при наличии полной опубликованной версии.
- Отсутствуют минимально проверяемые bibliographic metadata.

## 9. Отбор и устранение дубликатов

1. Экспорт результатов каждого запуска без объединения счётчиков.
2. Автоматическое сопоставление по нормализованному DOI.
3. Для записей без DOI — сопоставление по нормализованному title, year и first author.
4. Ручная проверка возможных совпадений, conference/journal extension и preprint/published version.
5. Title/abstract screening.
6. Full-text screening с обязательной причиной исключения.
7. Backward/forward snowballing для 15--25 ключевых работ; найденные записи проходят те же критерии.

Один исследователь выполняет screening при AI-assisted triage. Окончательное решение принимает человек; сомнительные записи получают статус `PENDING_REVIEW`, а не автоматически исключаются.

## 10. Извлечение данных и оценка доказательств

Основной интерфейс — `data/literature-matrix.csv`. Обязательные группы признаков:

- bibliographic identity и version status;
- слой корпуса и связь с RQ/Статьями 1--3;
- workload и arrival assumptions;
- service-time и token-dependency model;
- batching, queue discipline, stability и dependence assumptions;
- degradation/recovery mechanism и reliability model;
- workflow topology и composition method;
- hardware, serving engine и software configuration;
- metrics, analytical/simulation/real-system validation;
- dataset/code, contribution, limitations и screening decision.

Уровни доказательств:

- **A:** peer-reviewed direct LLM evidence с прозрачной моделью и real-system validation либо сильной комбинацией анализа и валидации.
- **B:** direct LLM evidence, но preprint, simulation-only, ограниченная воспроизводимость или неполная external validation.
- **C:** foundational/adjacent evidence, используемое для метода или переноса assumptions, но не как прямое доказательство поведения LLM-системы.
- **U:** недостаточно информации; утверждения на такой записи не финализируются.

Evidence strength не является универсальной оценкой качества статьи; это пригодность источника для конкретного утверждения обзора.

## 11. Claim ledger и правила синтеза

Каждое существенное утверждение заносится в `data/claim-ledger.csv` и связывается с поддерживающими и противоречащими `paper_id`.

- Описательный claim требует минимум одного проверенного первичного источника.
- Сравнительный claim требует источников для всех сравниваемых сторон.
- Novelty/research-gap claim требует нескольких независимых поисковых маршрутов, closest prior art и negative/contradictory search.
- Утверждение не переносится в Conclusion, если его статус не `VERIFIED`.

Синтез строится по классам проблем, assumptions, математическим моделям, способам validation и ограничениям, а не как последовательный пересказ статей.

## 12. Проверка математических утверждений

Для каждой формулы фиксируется происхождение: `STANDARD_CITED`, `ADAPTED_CITED` или `NEW_DERIVATION`.

Обязательно проверяются:

- определение service time и границы prefill/decode;
- arrival process, queue discipline, independence и stationarity;
- batching/continuous batching и state-dependent service;
- stability condition и единицы измерения;
- exponential sojourn-time assumption перед CTMC;
- зависимость ветвей и общих ресурсов перед convolution/fork--join approximation;
- retry limit, success probability и deadline semantics.

## 13. Контрольные точки

1. **Protocol:** title, RQ, scope, criteria, search families и schema.
2. **Corpus/Methodology:** deduplication, screening и preliminary PRISMA counts.
3. **Conceptual foundation:** Introduction и conceptual model.
4. **Service/Queueing:** evidence tables и текст разделов.
5. **Reliability/Workflow:** evidence tables и текст разделов.
6. **Synthesis/Gaps:** taxonomy, evidence map и проверенные research gaps.
7. **Finalization:** limitations, conclusion, abstracts, terminology и LaTeX QA.

Переход к следующей контрольной точке выполняется только после утверждения текущего пакета.

## 14. Критерии утверждения протокола

- Название и RQ соответствуют трём статьям диссертации.
- Core и foundational layers не смешиваются при формулировке прямых claims.
- Inclusion/exclusion criteria позволяют однозначно отделять system reliability от output correctness.
- SF1--SF6 покрывают RQ1--RQ4 и SO1 и имеют английские/русские варианты.
- Data schema поддерживает воспроизводимость, evidence grading и claim tracing.
