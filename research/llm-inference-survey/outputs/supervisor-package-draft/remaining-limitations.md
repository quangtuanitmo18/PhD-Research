# Статус пакета

Дата: 2026-09-09.

Это пакет для содержательного обсуждения с научным руководителем, а не финальная журнальная версия.

Открытые ограничения:

- отсутствуют завершённые прямые `FULL_EXPORT` для IEEE Xplore, ACM Digital Library и Web of Science;
- в отдельной выгрузке CyberLeninka остаются 85 недублирующих кандидатов без решения исследователя;
- восемь поисковых маршрутов зарегистрированы как `FAILED` и не интерпретируются как нулевой результат;
- часть корпуса представлена препринтами; их published-version status следует повторно проверить перед журнальной подачей;
- независимая оценка risk of bias и межэкспертное согласие не выполнялись; категории A/B/C отражают силу и применимость доказательств, а не formal quality score.

Техническое состояние:

- 108 included evidence records, 12 full-text exclusions, 110 manuscript citations, 22 core papers;
- все 120 запрошенных полных текстов имеют решение;
- submission-readiness checks проходят;
- XeLaTeX/Biber build проходит без undefined citations/references, duplicate labels и overfull boxes;
- strict supervisor-readiness check намеренно остаётся красным только из-за database coverage и 85 записей CyberLeninka.
