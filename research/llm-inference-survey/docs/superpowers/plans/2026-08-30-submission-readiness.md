# Survey Submission Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Convert the approved Gate 7 current synthesis into a corpus-frozen, reproducible manuscript that is ready to move into a Russian journal template.

**Architecture:** Keep `data/literature-matrix.csv` as the analytical source of truth and add one append-only post-Gate full-text evidence file for the remaining records. Process papers in risk-ranked batches, rerun the failed/update searches, then freeze counts and regenerate narrative artifacts. Zotero/BibTeX synchronization and PDF compilation remain separate final checks because they depend on desktop applications.

**Tech Stack:** CSV/BibTeX, Python standard library validators, XeLaTeX/Biber after MacTeX installation, official publisher/arXiv full text, Zotero Desktop.

**Spec:** `data/gate7-finalization-summary.md`

## Global Constraints

- Do not treat AI summaries, SciSpace, Consensus, or Sider results as citable evidence without checking original full text.
- Preserve Zotero plus CSV/BibTeX as the durable corpus; do not make any search assistant the sole store.
- Use bounded novelty wording tied to databases, inclusion criteria, and the search cutoff.
- Do not compile PDF until MacTeX is installed; source-only validation remains mandatory.
- Do not commit, push, or merge without explicit user authorization; the survey directory is currently untracked in the parent Git repository.

## Current execution status (2026-08-31)

- Tasks 1--3 are complete: every retained record has a full-text decision or an explicit `FULL_TEXT_UNAVAILABLE` outcome, and the PRISMA/manuscript artifacts are synchronized.
- Task 4 is complete for all accessible routes: SciSpace/Consensus update searches, published-version checks, and OpenAlex backward/forward snowballing were run. Six Sider routes and direct eLIBRARY/CyberLeninka attempts failed for documented access reasons and contributed zero records.
- Task 5 metadata checks are complete locally; Zotero Desktop/collection synchronization is intentionally deferred by the user.
- Task 6 has a provisional target (Computer Research and Modeling), an official-source requirements audit, source mapping, and a pre-submission inquiry draft. Template conversion, MacTeX, PDF compilation, and visual inspection are intentionally deferred pending target confirmation and user approval.

---

### Task 1: Record Gate 7 approval and create the post-Gate audit

**Files:**
- Modify: `README.md`
- Modify: `data/gate7-finalization-summary.md`
- Create: `data/submission-fulltext-evidence.csv`
- Modify: `data/README.md`

**Interfaces:**
- Consumes: approved Gate 7 counts and `literature-matrix.csv` paper IDs.
- Produces: an append-only evidence table keyed by `paper_id`.

- [x] Mark Gate 7 approved on 2026-08-30.
- [x] Create the evidence CSV with the same extraction fields used by Gate 3--6 plus decision, priority, official full-text URL, gap impact, and notes.
- [x] Add the schema and status rules to the data dictionary.
- [x] Parse the CSV with Python and reject malformed or duplicate paper IDs.

### Task 2: Screen the gap-risk batch

**Files:**
- Modify: `data/submission-fulltext-evidence.csv`
- Modify: `data/literature-matrix.csv`
- Modify when evidence changes a claim: `data/claim-ledger.csv`, `data/gap-ledger.csv`, `sections/08-comparative-analysis.tex`, `sections/09-research-gaps.tex`

**Interfaces:**
- Consumes: official full text for records most likely to narrow or contradict GAP-001--003.
- Produces: verified inclusion/exclusion decisions and explicit gap-impact notes.

- [x] Screen the first priority set: P0103, P0121, P0185, P0228, P0236, P0242, P0260, P0336, and P0389.
- [x] Verify title, version, venue, DOI, assumptions, validation, and limitations from the original source.
- [x] Include only records that satisfy the locked protocol; otherwise record a full-text exclusion reason.
- [x] Recheck all three bounded gap statements against the new evidence.
- [x] Run Gate 3--7 validators after applying the batch.

### Task 3: Screen the remaining retained records in thematic batches

**Files:**
- Modify: `data/submission-fulltext-evidence.csv`
- Modify: `data/literature-matrix.csv`
- Modify: `data/prisma-counts.json`, `figures/prisma-flow.tex`, `sections/02-methodology.tex`

**Interfaces:**
- Consumes: the remaining `TITLE_ABSTRACT_INCLUDED` records.
- Produces: zero records left at the title/abstract stage and final full-text exclusion reasons.

- [x] Process Paper 1 service/queueing candidates.
- [x] Process Paper 2 reliability/recovery candidates.
- [x] Process Paper 3 workflow/foundational candidates.
- [x] Resolve duplicate versions before counting studies.
- [x] Recompute PRISMA counts from the matrix and search log.
- [x] Verify that no `TITLE_ABSTRACT_INCLUDED` record remains before corpus freeze.

### Task 4: Rerun failed and update searches

**Files:**
- Modify: `data/search-log.csv`
- Modify: `appendices/search-strategies.tex`
- Modify when new studies are found: `data/literature-matrix.csv`, `bibliography/references.bib`

**Interfaces:**
- Consumes: the three failed Sider queries, published-version checks, and forward citation chains.
- Produces: a new dated search snapshot with exact counts and deduplication decisions.

- [x] Attempt Sider Scholar as new dated routes; preserve six failed rows because the connector/security check was unavailable rather than inventing results.
- [x] Run backward/forward snowballing for the closest-prior-art seeds.
- [x] Check accessible IEEE/ACM/arXiv/official publisher records; disclose unavailable institutional/database routes.
- [x] Replace preprints with verified published versions when available.
- [x] Re-evaluate every novelty/gap claim after deduplication.

### Task 5: Freeze metadata and Zotero

**Files:**
- Modify: `bibliography/references.bib`
- Modify: `data/literature-matrix.csv`
- Modify: `README.md`

**Interfaces:**
- Consumes: final included paper IDs and verified metadata.
- Produces: Zotero collection `90_Included`, stable BibTeX keys, and a frozen corpus date.

- [ ] Open Zotero Desktop and create/verify the approved collection hierarchy.
- [ ] Import only verified records and attach accessible PDFs.
- [ ] Synchronize `90_Included` to `references.bib` without changing stable citation keys unexpectedly.
- [ ] Check DOI and BibTeX-key uniqueness plus orphan citations.
- [ ] Record the corpus-freeze date in README and Methodology.

### Task 6: Journal and PDF readiness

**Files:**
- Modify after journal selection: `main.tex` and journal-template files.
- Create after compilation: `build/main.pdf`

**Interfaces:**
- Consumes: corpus-frozen manuscript and selected Russian journal requirements.
- Produces: compiled, visually checked submission package.

- [x] Rank Russian journal targets from official sources and select CRM provisionally; supervisor/editor confirmation remains required before an irreversible submission choice.
- [x] Map the neutral manuscript structure to the CRM requirements at source level; template conversion remains deferred until confirmation.
- [ ] Install MacTeX only after user approval.
- [ ] Compile with `latexmk -xelatex main.tex` and Biber.
- [ ] Inspect title pages, bilingual abstracts, tables, PRISMA, equations, citations, and bibliography visually.
- [x] Run final Russian-language proofreading and English-abstract consistency review at source level.
