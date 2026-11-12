# Pre-slice audit bundle (2026-11-12)

Read-only audits run before the labelling pod (planned 2026-11-13) and the first real slice, on
`feature/paper1-slice-tooling` (base `main` 21dac60). Counts only; no prompt text, no vault ids.

- `science-audit.md` — signed records / plans / code consistency (S-01..S-17); the conditional
  rules it calls for are drafted in `docs/decisions/2026-11-12-paper1-pre-slice-conditional-rules.md`.
- `exact-fit-feasibility.md` — seeded exact-fit candidates on the real P1A text with the real
  Qwen2.5-7B tokenizer: every (L, split) block reaches needed + reserve (71 / 13), 105 s in all;
  at 4096 about 27 % of a split's supply is walked, 3.7x headroom. Failure records of too-short
  windows carry the status `SEARCH_BUDGET_EXHAUSTED` (naming inaccuracy only, noted in the ledger).
- `v3-real-tokenizer-dryrun.md` — Task 12 release path (build-assets-v3, recount-slice,
  verifiers, pod-style init_campaign) on a synthetic seven-bin slice with real counts: all six
  steps pass; B1 (generic verifier vs root `slice/`, latent, ruling R29) and B2 (relative `..`
  paths) recorded.
