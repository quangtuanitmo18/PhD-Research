# Resolution of the Russian-language audit

Date: 2026-08-31

The source manuscript was revised against `data/russian-language-audit-2026-08-31.md`.

## Resolved critical items

- C-01: Paper 1 now uses the common completion-time boundary `T = W + S + H + O`; reduction to `T = W + S` requires an explicit inclusion of handoff/orchestration in `S`.
- C-02: Paper 2 now uses `{NORMAL, DEGRADED, RECOVERING, DOWN}` or an explicitly justified subset.

## Resolved consistency items

- Russian and English abstracts now use the synchronized 2026-08-31 counts and natural full-text-assessment wording.
- Both abstracts exceed the provisional CRM minimum of 250 words.
- Active-batch notation is standardized as `\mathcal B(t)` and `\mathcal B_k=\mathcal B(t_k)`.
- Serial workflow composition now separates `H_j` (handoff) and `O_j` (orchestration).
- The GAP-003 measurement boundary includes waiting, service, handoff, and orchestration.
- Resource-state names are introduced with one Russian/English dictionary and used consistently in the mathematical program.
- Methodology, service, queueing, reliability, workflow, gap, limitations, and conclusion prose was revised to remove avoidable English calques while retaining formal model names, system names, search strings, and standard abbreviations.
- The first definition of performability now states that it is a joint characteristic of reliability and performance.

## Deliberately retained terms

`LLM`, `prefill`, `decode`, `KV-cache`, `TTFT`, `TBT`, `TPOT`, `SLO`, `CTMC`, `M/G/1`, `fork--join`, named systems, BibTeX metadata, and exact English search strings remain unchanged where translation would reduce reproducibility or international recognizability.

This is a source-language audit only. Visual typesetting review remains deferred with MacTeX/PDF compilation.
