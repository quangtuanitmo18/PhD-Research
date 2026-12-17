# CLAUDE.md — PhD research repository

@AGENTS.md

The rules in AGENTS.md (graphify, НТВ ИТМО manuscript rules, max-3-round review policy) apply in full. This file adds the context and hard guardrails Claude Code needs at the start of every session.

## Who and what

- Researcher: Thanh (quangtuanitmo18), PhD candidate at ITMO University, specialty 2.2.15. Supervisor: Prof. V.A. Bogatyrev. Thesis period 2026–2029.
- Thesis: stochastic performance and reliability models for LLM inference. Paper 1 = token-dependent stochastic service-time model and queueing prediction (NORMAL state). Paper 2 = degradation/recovery (CTMC, performability). Paper 3 = multi-stage workflow composition.
- Languages: talk to the researcher in Vietnamese. Manuscripts are Russian (with English metadata). Code, specs and commit messages are English.
- Researcher preference (verbatim): "Ưu tiên tư duy phản biện bằng cách xác định những sai sót, thiên kiến và/hoặc dữ liệu còn thiếu trong mọi điều tôi nói ... Tuy nhiên, hãy giữ giọng điệu thẳng thắn, tôn trọng và mang tính xây dựng." Push back when a request is unsound; do not flip recommendations just because a new hypothesis is raised. State which criterion changed if you change a recommendation.

## Repository map

- `research/paper1-stochastic-service-queueing/` — Paper 1 (active). Start with its `README.md`.
- `research/llm-inference-survey/` — Russian systematic scoping review (prior-art resource; not part of Paper 1's pipeline).
- `Papers/`, `books/` — reference PDFs. `templates/ntv-itmo/` — journal templates.
- `graphify-out/` — knowledge graph (see AGENTS.md).

## Paper 1 — authoritative documents (read before changing anything)

- Design: `docs/specs/2026-09-16-paper1-research-design.md` + amendment `docs/decisions/2026-09-20-p1-a01-information-queueing-amendment.md`.
- Methodology revisions (campaign v2 is authoritative, v1 historical; RQ4b deferred): `docs/decisions/2026-11-01-paper1-methodology-revisions.md`.
- Pilot plan and active release (bundle v13, `outputs/releases/2026-11-11-transfer-bundle-v13/`, release.json `08d05cba…`, merged to `main` in PR #3 on 2026-11-11; v12 is history): `docs/plans/2026-11-02-pilot-launch-checklist.md`, `docs/plans/2026-11-02-paper1-scientific-next-steps.md`.
- Raw-evidence persistence (per-run trace segments, output text, offline verify/rebuild): `docs/plans/2026-11-09-nvidia-raw-evidence-persistence-spec.md` (with addendum 2026-11-11). Signed Category B records for Gaps 1, 6B, 7, 8B and the WP5 Q1-state contract: `docs/decisions/`.
- Measurement-integrity gaps 1–8 and their Category A (code fix) / Category B (methodology amendment) split: `reconciliation_and_gap_audit_report.md` (sections 3 and 7). Reproducer tests: `tests/analysis/test_measurement_integrity_reproducers.py`.

All paths above are relative to `research/paper1-stochastic-service-queueing/`.

## Where documents go (overrides skill defaults, e.g. superpowers' `docs/superpowers/specs/`)

Inside `research/paper1-stochastic-service-queueing/`:

- Scientific design specs (research design, workload/dataset design, runbooks) → `docs/specs/YYYY-MM-DD-<topic>-design.md`
- Implementation specs and plans (code/engineering work) → `docs/plans/YYYY-MM-DD-<topic>-{spec,plan}.md`
- Decision records (Category B sign-offs, amendments) → `docs/decisions/YYYY-MM-DD-<topic>.md`
- Audit/test evidence bundles → `docs/evidence/<name>/` (never overwrite an existing bundle)

Do not create `docs/superpowers/` or other new doc roots.

## Hard guardrails for Paper 1 (never violate without explicit approval in chat)

1. No GPU runs, model/weight downloads, Docker builds, pod rentals or any billable action.
2. Never merge, push to `main`, or modify Draft PR #2's branch. Work on a dedicated branch created from the commit named in the task.
3. Never modify the frozen releases `outputs/releases/2026-11-11-transfer-bundle-v13/` (active) and `outputs/releases/2026-11-02-transfer-bundle-v12/` (history), campaign configs (`configs/nvidia-campaign-v2-*.toml`), historical bundles/checkpoints or raw data. Raw measurements are immutable.
4. Never edit `src/paper1/` or `analysis/main/` unless the task explicitly authorizes production-code changes for named gaps.
5. Category B changes (Gap 1 N-support/censoring, Gap 6B TPOT policy, Gap 7 deadline tolerance, Gap 8B measurement origin, anything changing estimators, splits, thresholds or source digests) require a written decision record and the researcher's sign-off BEFORE implementation. Write the record and stop.
   A signature is recorded only when the researcher names that document in his own words (P1, every Category B record,
   every addendum to a signed record). A general delegation ("approve it for me", "do everything") is not a signature:
   record it as history and ask for the named confirmation (reviewer round 33 A.2, 2026-12-17).
6. Never change expected values to make a test pass. Known baseline failures are marked `@pytest.mark.xfail(strict=True, reason=...)`, not left as plain failures.
7. Never read or fit on FINAL-split data; never use SELECTION for fitting. Keep TRAIN / SELECTION / FINAL isolation.
   Every grep over the repo or an export excludes prompt and workload assets; use this model line, and paste it into
   every agent brief: `grep -rn --exclude-dir='release-assets-*' --exclude-dir=workload --exclude-dir=workloads --exclude='*.jsonl' "<pattern>" <paths>`
   (an unguarded grep printed partition unit ids on 2026-12-17; `docs/evidence/qualify-host-noise-and-eta-2026-12-17/release-assets-exposure.md`).
8. Mac/MLX evidence is engineering/pilot evidence only; never present it as main or NVIDIA evidence. Engineering readiness (hashes, tests, schemas) is not scientific adequacy.
9. The active dataset is still the synthetic v2 bank (1,344 prompts, filler text). A replacement real-prompt design (WildChat first turns + long-context source, families F1–F5, MIX1/MIX2) is SIGNED by the researcher (decision record `docs/decisions/2026-11-10-paper1-real-prompt-workload-amendment.md`; plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`, pre-registered). Offline pool/slice tasks may proceed. The supervisor delegated the decision to the researcher (reported 2026-11-11, §4 of that record), so production code, configs and assets (plan Task 12) are no longer blocked on the supervisor. When Task 12 is reached it still follows the signed tokenizer gate (`docs/decisions/2026-11-11-paper1-tokenizer-gate-before-slice.md`, Option B, recount rules R0–R7) and guardrails 1–6, and it runs on the branch where these records are committed (`feature/paper1-workload-pool`, until it is merged). Every dataset download still needs approval in chat. Never choose or revise a dataset because it makes a model look better.

## How to run things (Paper 1)

From `research/paper1-stochastic-service-queueing/`:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q --tb=short -p no:cacheprovider --basetemp=/private/tmp/p1-pytest-$(date +%s) <tests>
.venv/bin/ruff check <files>
git diff --check
```

- Runtime is Python 3.12 via `.venv` (the project supports 3.11–3.12 only; a pass on 3.14 does not count).
- Some suites take 3–6 minutes; the full suite is ~2,350 tests. Say exactly which tests you ran; never report a historical pass count as a fresh result.
- After code changes, run `graphify update .` (see AGENTS.md); if it does not finish, say so instead of claiming a refreshed graph.

## Reporting back

- Lead with the verdict, then evidence: commit hash, files changed, exact test command and counts (passed / failed / xfailed), what was NOT verified.
- Separate "verified by running" from "inferred from reading code".
- Stop at the review checkpoint named in the task; do not roll into the next phase on your own.
