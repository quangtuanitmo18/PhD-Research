## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).

## НТВ ИТМО Paper Writing & Formatting (`ntv.ifmo.ru`)

When writing, editing, or formatting manuscripts for the ITMO University journal **«Научно-технический вестник информационных технологий, механики и оптики» (НТВ ИТМО / Scientific and Technical Journal of Information Technologies, Mechanics and Optics)**, follow the full rule set in `.agents/rules/ntv-itmo-paper-writing.md` and use the official reference files in `templates/ntv-itmo/`:
- Official Russian template: `templates/ntv-itmo/shablon_in_rus.docx`
- Official English template: `templates/ntv-itmo/shablon_ingl.docx`
- Author metadata form: `templates/ntv-itmo/svedobabtorahrus.docx`
- Supervisor exemplar paper (Богатырев В.А., Фунг В.К., НТВ ИТМО 2025): `templates/ntv-itmo/bogatyrev_phung_2025_23834.pdf`

Key mandatory invariants:
1. **Front matter:** `УДК` (e.g. `УДК 004.942`) $\to$ Title $\to$ Full Author Names (`Имя Отчество Фамилия`) $\to$ Structured `Аннотация` (250–400 words, 10 pt, with bold inline headings **Введение.**, **Метод.**, **Основные результаты.**, **Обсуждение.**) $\to$ `Ключевые слова` (5–15 terms, $\le 3$ words each) $\to$ `Благодарности` $\to$ English metadata block (`Paper title`, `Authors`, `Abstract`, `Keywords`, `Acknowledgements`).
2. **Body (IMRAD, 12 pt Times New Roman, single spacing, 8–12 pages in 1-column `.docx`):** **Sections are NOT numbered** (`Введение`, $\ge 2$ descriptive substantive sections, `Обсуждение`, `Заключение`, `Литература`).
3. **Bilingual captions & callouts:** All figure captions (`Рис. 1. ...` / `Fig. 1. ...`) and table titles (`Таблица 1. ...` / `Table 1. ...`) must be bilingual (Russian + English). In-text references use `(рис. 1)` and `(табл. 1)` — never `(см. рис. 1)` or `(см. табл. 1)`.
4. **Russian prose & math conventions:** Use a comma `,` for decimals in Russian text/tables (`0,998`); never replace words with bare math symbols (`=`, `<`, `>`, `<=`, `~`) in prose (write `равно`, `менее`, `более`, `не более`, `около`); never use `т.к.` or `т.н.` (spell out `так как`, `так называемый`); number only equations that are referenced in the text.
5. **References (`Литература`):** Order of appearance `[1, 2, 5–8]` per ГОСТ 7.0.5–2008 with `doi:`; $\ge 15$ references for full papers ($\ge 50$ for reviews), at least 50% in Scopus/WoS; websites and standards go in page footnotes, not `Литература`.

## Code Review & PR Iteration Rules

When performing code reviews or fixing issues raised during a review, strictly follow these rules to prevent infinite agent loops:
1. Maximum 3 Review Rounds: Never exceed 3 review-and-fix iterations on a single PR or task. If issues remain unresolved after Round 3, immediately STOP patching, report the blocker to the user, and ask to reassess the implementation approach.
2. Scope Isolation (Diff-Only after Round 1):
   - Round 1: Review the full diff / all uncommitted changes.
   - Round 2 & 3: Review ONLY the specific diff of the newly created fix commit (<commit-hash>). Do not re-scan the entire PR.
3. Specificity Required: Every reported bug or issue must explicitly cite the exact file_path and line_number.
4. Pattern Grouping & Batch Fixing:
   - Reviewer: Group similar issues by pattern rather than listing repetitive isolated nitpicks.
   - Fixer: When fixing a reported bug in one place, proactively search for and fix all identical patterns across the modified files in the same pass.
5. No Repeat Reports: Do not re-report issues that were already flagged or dismissed in previous review rounds.