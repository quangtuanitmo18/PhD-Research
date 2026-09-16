# Cross-database screening QA — 2026-09-12

## Scope

This quality-control note covers AI-assisted title/abstract triage of the
deduplicated exports from ACM Digital Library, arXiv, CyberLeninka, IEEE Xplore,
and ScienceDirect. The proposals do not replace the researcher's screening
decision and have not been propagated to the source screening sheets or PRISMA
counts.

## Accounting

- Deduplicated clusters assessed: 5,682.
- Existing-corpus matches: 70.
- Previously full-text reviewed: 40 (37 include, 3 exclude).
- New title/abstract include proposals: 788.
- New title/abstract exclude proposals: 3,986.
- Pending cases: 798.
- Deterministic stratified exclusion-audit sample: 430.

Every cluster occurs exactly once in the master proposal table. Researcher
decision fields remain blank. The pending table is an exact subset of the
master table, and all 40 full-text decisions override heuristic classification.

## Boundary tests added during QA

The classifier was tested against recurring false-positive and false-negative
patterns observed in the exports:

- training-only work versus failures in inference frameworks;
- answer correctness or hallucination versus system reliability;
- privacy/security uses of the word “inference” versus request serving;
- kernel, accelerator, compression, pruning, and quantization work without
  request-level service evidence;
- quantized or cache-compressed systems that do expose queues, concurrent
  requests, serving workloads, tail latency, or throughput;
- LLMs used to generate HPC or machine-scheduling decisions versus scheduling
  of LLM inference requests;
- generic system names whose abstracts explicitly establish LLM-serving scope;
- transferable queueing/performability methods versus domain repair models
  with no relevant queueing object;
- missing abstracts: clearly out-of-scope titles may be excluded at title stage,
  while direct system/foundational titles remain pending.

The exclusion audit identified four potentially unsafe classifications. The
rules were corrected and regression tests were added before regenerating the
tables. ScienceDirect metadata was then enriched through a separate sidecar:
172 of 183 records received verified DOI/year metadata and 57 now have an
abstract. The immutable database export was not modified.

The complete project suite contains 97 tests and all pass. The full discovery
run still emits one non-failing Python `ResourceWarning` from the pre-existing
OpenAlex HTTP-429 retry fixture; it does not involve live retrieval or alter any
screening output.

## Interpretation

`TITLE_ABSTRACT_INCLUDE` means “retrieve or inspect full text”; it does not mean
that the paper is already accepted as evidence. `TITLE_ABSTRACT_EXCLUDE` is a
proposal subject to researcher confirmation and the stratified audit.
`PENDING_REVIEW` deliberately preserves uncertain records instead of forcing a
low-confidence exclusion.

Pending cases are separated by reason in
`cross-database-uncertain-review-2026-09-12.csv`:

- 454 direct-scope titles with weak or incomplete evidence in the abstract;
- 316 ambiguous scope/evidence cases;
- 15 titles with a possible systems signal but no abstract;
- 13 direct-scope titles without an abstract.

## Balanced full-text priority shortlist

`fulltext-screening-priority-2026-09-12.csv` contains the first 200 retrieval
and review candidates. Selection is score-based but reserves minimum coverage
for degradation/recovery (30), workflow composition (30), and stochastic
foundations (20) before filling remaining positions by global score. Actual
coverage in the shortlist is 75 degradation/recovery, 30 workflow composition,
36 stochastic-foundation, 131 service-process, and 187 queueing/scheduling
tags; papers may carry multiple tags. This is a reading priority list, not an
inclusion quota.

## Approval boundary

Before propagation, the researcher should confirm the screening policy and
approve bulk acceptance of the proposal set after reviewing the pending queue
and the deterministic exclusion-audit sample. Only after that confirmation may
the source sheets, full-text retrieval queue, Zotero routing, or PRISMA counts be
updated.
