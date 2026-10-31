---
trigger: always_on
description: Official formatting, structure, and editorial rules for manuscripts targeting the ITMO journal «Научно-технический вестник информационных технологий, механики и оптики» (НТВ ИТМО / ntv.ifmo.ru).
---

## НТВ ИТМО Manuscript Formatting & Editorial Rules (`ntv.ifmo.ru`)

Whenever drafting, editing, reviewing, or exporting a Russian or English research paper / survey targeting **«Научно-технический вестник информационных технологий, механики и оптики» (НТВ ИТМО)** (*Scientific and Technical Journal of Information Technologies, Mechanics and Optics*, ISSN 2226-1494 / 2500-0373, `https://ntv.ifmo.ru/`), all AI agents MUST enforce the following rules verified from the official author guidelines and Word templates (`templates/ntv-itmo/`):

### 1. Local Reference Templates & Exemplar Paper
- **Official Russian `.docx` template:** `templates/ntv-itmo/shablon_in_rus.docx` (`https://ntv.ifmo.ru/file/stat/3/shablon_in_rus_(rus).docx`)
- **Official English `.docx` template:** `templates/ntv-itmo/shablon_ingl.docx` (`https://ntv.ifmo.ru/file/stat/3/shablon_ingl_(rus).docx`)
- **Official Author Information Form:** `templates/ntv-itmo/svedobabtorahrus.docx` (`https://ntv.ifmo.ru/file/stat/3/svedobabtorahrus.docx`)
- **Published Supervisor Exemplar (Prof. V.A. Bogatyrev, 2025):** `templates/ntv-itmo/bogatyrev_phung_2025_23834.pdf` (*Богатырев В.А., Фунг В.К. Оценка надежности восстанавливаемого кластера контейнерной виртуализацией // НТВ ИТМО. 2025. Т. 25, № 5. С. 988–995*).

### 2. Submission Format, Page Limits & Typography
- **Submission Files:** Single-column Microsoft Word (`.docx`) built from `shablon_in_rus.docx` (or `shablon_ingl.docx`), accompanied by a matching `.pdf` when the manuscript contains heavy mathematical formulas or figures. (Two-column layout is produced by the editorial office during final typesetting).
- **Length Limits:**
  - Full research paper (*полнотекстовая статья*): **8–12 pages** (website general rule states $\le 8$ pages; official `.docx` template specifies maximum 12 pages in single-column 12 pt format, including figures, tables, and references).
  - Brief communication (*краткое сообщение*): **$\le 3$ pages** (abstract $\approx 100$ words, no section headings).
  - Review article (*обзорная статья*): page budget agreed in advance with the editorial office.
- **Page & Font Settings:**
  - Font: **Times New Roman**, single line spacing (`1.0`), justified alignment, first-line paragraph indent `10 mm`.
  - Margins: Top `20 mm`, Left `25 mm`, Right `25 mm`, Bottom `25 mm`.
  - Main body & section headings: **12 pt** (headings bold, no empty lines separating subsection title from body).
  - Abstract (*Аннотация*), Keywords (*Ключевые слова*), Acknowledgements (*Благодарности*): **10 pt**.

### 3. Mandatory Front-Matter Ordering (Bilingual Block)
For a Russian-language submission (`shablon_in_rus.docx`), the front matter MUST appear in this exact order:
1. **УДК** code (e.g., `УДК 004.942` for computer modeling / queueing / reliability systems).
2. **Название статьи** (12 pt bold, concise, avoid abbreviations).
3. **Авторы:** Full `Имя Отчество Фамилия` (e.g., `Владимир Анатольевич Богатырев, ...`).
4. **Аннотация** (10 pt, **250–400 words**): MUST be written as a single structured paragraph retaining these exact four bold inline headings:
   - **Введение.** (problem context and scientific novelty of the proposed approach)
   - **Метод.** (concise description of the proposed mathematical/system model or method)
   - **Основные результаты.** (experimental/simulation methodology, input data, and concrete results with commentary)
   - **Обсуждение.** (comparison with existing methods, practical significance, application domains, and future work)
   *(Do NOT use abbreviations in the abstract.)*
5. **Ключевые слова** (10 pt): **5 to 15 keywords/phrases**, each phrase $\le 3$ words, primary keyword listed first, all keywords must appear in the main text.
6. **Благодарности** (10 pt): Funding sources, grant numbers, and acknowledgements.
7. **English Metadata Block** immediately following:
   - **Paper title**
   - **Authors:** `First name Surname Last name` (in full)
   - **Abstract** (250–400 words matching the structured Russian abstract)
   - **Keywords**
   - **Acknowledgements**

### 4. Main Body Structure (IMRAD) & Unnumbered Sections
- **IMRAD Structure:** `Введение` $\to$ at least two substantive sections with descriptive titles (*не допускается название типа «Основная часть»*) $\to$ `Обсуждение` (or `Обсуждение результатов и направления развития`) $\to$ `Заключение` $\to$ `Литература`.
- **Unnumbered Headings (`Разделы не нумеруются`):** Top-level sections (`Введение`, substantive section titles, `Обсуждение`, `Заключение`, `Литература`) MUST NOT be numbered (`1.`, `2.`, etc.). Subsection titles are bold and left-aligned.

### 5. Equations, Variables, Numbers & Prose Restrictions
- **Variables & Functions:** Latin variables in *italic* (`Times New Roman`); Greek letters, Cyrillic indices, parentheses, and numbers in upright (`прямой`) font; standard operators (`sin`, `cos`, `min`, `max`, `lg`, `ln`, `exp`, `Re`, `Im`) in upright font; vectors and matrices in **bold upright** (`прямой полужирный`) without overhead arrows.
- **Equation Numbering:** Number ONLY equations that are explicitly referenced in the text `(1)`, `(2)` in sequential order. Every variable must be defined upon first use.
- **Russian Prose & Decimal Rules:**
  - Use a **comma** (`,`) as the decimal separator in Russian text and tables (e.g., `0,998`, `1,5`), never a period.
  - Use `×` for multiplication, `–` (en-dash) for minus, and `∙` (`10⁻⁴`) for scientific notation.
  - **Never replace words with bare mathematical symbols in prose:** write `"равно"`, `"менее"`, `"более"`, `"не менее"`, `"не более"`, `"около"` instead of `=`, `<`, `>`, `>=`, `<=`, `~` inside sentences.
  - **Forbidden abbreviations in prose:** Do NOT write `т.к.` or `т.н.` — always spell out `так как` and `так называемый` (only `и т.д.`, `и т.п.`, `т.е.` are permitted, and avoid abbreviations in `Аннотация` and `Заключение`).
  - Use SI units (`СИ`).

### 6. Figures & Tables (Bilingual Captions Mandatory)
- **Bilingual Captions:**
  - Every figure caption MUST be provided in both Russian and English:
    `Рис. 1. ...` / `Fig. 1. ...`
  - Every table title MUST be provided in both Russian and English:
    `Таблица 1. ...` / `Table 1. ...`
- **In-Text Callouts:** Reference figures and tables in parentheses as `(рис. 1)` and `(табл. 1)` — **do NOT write** `(см. рис. 1)` or `(см. табл. 1)`.
- **Figure Formatting:** Axis labels must follow `<наименование переменной>, <единицы измерения>`. Curves must be distinguishable in grayscale (using numbered/lettered callouts or line styles rather than color alone). Original editable figure files + $\ge 300\text{ dpi}$ JPEG files are required at submission.

### 7. Bibliography (`Литература` / `References`)
- **Minimum Reference Counts:**
  - Full research paper (*полнотекстовая статья*): **$\ge 15$ references**
  - Review paper (*обзорная статья*): **$\ge 50$ references**
  - Brief communication (*краткое сообщение*): **$\ge 8$ references**
- **Quality & Recency:** At least **50% of references** must be indexed in international citation databases (**Scopus / Web of Science**). Avoid sources older than 10 years unless foundational, and avoid citing dissertation *авторефераты*.
- **Citation & Formatting Style:**
  - Numbered in **strict order of appearance** in the text `[1, 2, 5–8]`.
  - Formatted per **ГОСТ 7.0.5–2008** in the original language, always including `doi:` / `https://doi.org/...` when available.
  - Laws, GOST standards, and general websites must be placed in **page footnotes** (*пристраничные сноски*), not in the numbered `Литература` list.
