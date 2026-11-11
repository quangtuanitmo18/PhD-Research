# Paper 1: everything between now and "rent the GPU, collect, write" — 2026-11-11

Status: consolidated roadmap written by the workload session at branch head 42f90f3
(`feature/paper1-workload-pool`), main at b8e91bb. It lists what is done, what is left, the
inconsistencies found while compiling it, and the order that makes the GPU campaign a
one-shot job. Nothing here changes a signed decision; items marked DECIDE need the researcher.

## 1. Where things stand

| Area | Done | Not done |
|---|---|---|
| Pool (plan Tasks 1–5) | pool-v1 sealed (B2, c* = 921), five partitions, manifests + SHA | — |
| Labeller (Task 6) | model/instruction/config frozen; downloaded; timing pilot; CUDA amendment signed by delegation with stop rule | **no complete labels yet** (Mac run stopped at 3,452 / 92,060; GPU pod not rented) |
| Hand-label gate (Task 7) | tool (`hand_sample draw/score`) | the 300-prompt CSV (needs P1A + OPEN labels), the researcher's 3–5 h, kappa, possible F2 loop |
| Slice (Tasks 9–11) | `draw_slice`, `exact_fit`, `audit_slice` coded and reviewed | effective-n in coverage-report (delegated §4); first real `write_slice`; MIX1 freeze record; fixed-length run; audit bundle |
| Campaign integration (Task 12, 12b, 12c) | nothing: v13 still serves the synthetic v2 prompt bank | release-assets-v2, campaign v3 configs, CAP-CAL on MIX1, bundle v14 (or v13.1) with the slice; pilot v3 config; sample-size rule after the pilot |
| Raw evidence (13b) | in v13 (output text persisted, first-run gate) | — |
| Degeneration detector (13c) | — | `analysis/workload/degeneration.py`, tests, record |
| Tokenizer gate (R0–R7) | record signed, edge-proximity evidence | recount at image build (R0–R2), drop rule (R3), redraw thresholds (R4) |
| Release v13 / operations | bundle v13 built and verified; run sheet for the first GPU session | G2 (Linux/amd64 Docker host, weights lock, image receipt, O05), qualify, collect |
| Branch hygiene | 30+ commits on the feature branch | branch not merged; main moved (PR #3–#7); the real-prompt amendment was edited on both sides (b6d0bee vs PR #6) → expect a merge conflict |

## 2. Inconsistencies and risks found (DECIDE where marked)

1. **DECIDE — Q2 vs D2 on the 4096 bin.** `2026-11-10-paper1-workload-pool-open-questions.md`
   Q2 (signed 2026-11-10) says: WildChat-only fallback, "no long-context dataset enters the pool",
   LongBench failed G-LIC, Qasper/GovReport not adopted. `2026-11-11-paper1-4096-mark-and-mix1-base.md`
   D2 (signed 2026-11-11) chooses option B: pursue a long-context source for F1/F2 at 4096 via
   Task 1. Both cannot hold for pool-v1: the pool is sealed and Q2 excludes new sources.
   Options: (i) keep Q2, void D2's option B, keep D1 (option A alone): 4096 mark served by the
   non-EMPTY WildChat families, H1 rejected there as pre-registered; (ii) honour D2 with a
   *separate* sealed `longctx` source outside pool-v1 (new G-LIC candidates, new download
   approval, a pool-v1.1 manifest, re-run of the partition acceptance for that source only).
   Recommendation: (i). It needs no new data, no new seal and no re-audit; D2's cost (licence
   search, download, re-seal) buys at most two cells (F1, F2 at 4096) of 64 prompts each.
2. **Image build host.** G2 requires a Linux/amd64 machine with a Docker daemon (the handoff says
   RunPod container pods cannot build images). Without such a host the campaign cannot start,
   whatever the labels say. Confirm one exists (a cloud VM for an hour is enough) before renting
   GPU time.
3. **Tokenizer gate R0 happens at image build**, after the slice is frozen: a failed R1 probe or
   < 99 % exact match forces a redraw (p1a-v2). Budget one extra day for that loop.
4. **Local full test suite** shows 110 failed / 500 errors from a missing `.venv-mlx` (MLX engine
   tests), pre-existing and unrelated to the branch. The plan's done-criterion requires "full
   suite passes on Python 3.12 (exact counts)"; either restore `.venv-mlx` or mark those suites
   as environment-gated before claiming the criterion.
5. **Hand-label gate is on the critical path and human-bound.** Kappa < 0.70 triggers up to two
   instruction revisions, each needing a fresh 300-prompt sample and another 3–5 h. Plan for
   one revision in the schedule.
6. **Vault text on a rented pod** is covered by the signed amendment (rule 5 reading, deletion
   before termination). Keep the runbook's clean-up step; do not keep a network volume.
7. **Effective-n trigger (0.25 largest-unit share)** can still force a Category B amendment before
   the first `write_slice`; the 4096 bin shows ≤ 13 %, other bins are unknown until labelled.
8. **Three post-seal facts to the supervisor** (real-prompt amendment §4) are still marked "not
   confirmed as communicated": 41.2 % excluded under B2; exclusion concentrated in the 1024 bin;
   4096 bin TRAIN 258 / SELECTION 283 / FINAL 292. Researcher's action; record the date.

## 3. Order of work (critical path first)

Legend: [R] researcher only, [A] agent, [B] Category B record needed, [$] billable.

1. [R][$] Rent the labelling pod; [A] runbook §2–§5: smoke (stop rule 19/20), full run (five
   partitions, batch 256), rsync, `compare` (≥ 0.95), `finalize` ×2, clean-up. ≈ 1–2 h pod.
2. [A] `hand_sample draw` on P1A + OPEN labels → [R] 3–5 h blind labelling → [A] `score`
   (kappa ≥ 0.70) → [B] freeze the instruction version used (record). F2 loop if needed.
3. [R] DECIDE item 2.1 (Q2 vs D2). [A] effective-n in coverage-report (Category A, tests).
4. [A] Task 9: first real `draw_slice` / `write_slice` (p1a-v1), H1 verdict, F1 log entry if
   needed, 0.25 trigger check; [B] MIX1 freeze record (shares on five partitions, per-mark
   renormalization). [A] Task 10 fixed-length (reserve ≥ 10 %, min 5, per R3). [A] Task 11 audit
   bundle (`docs/evidence/p1a-slice-audit-v1/`).
5. [A] Task 13c degeneration detector (code + tests + record), independent of 1–4.
6. [A][B] Task 12: release-assets-v2 (slice prompt bank + manifest), campaign v3 configs
   (NATURAL_EOS / MIX cells on L-bins, MIX2 OPEN-DEV + FINAL at ρ 0.75 / 0.92), CAP-CAL reads
   MIX1, `src/paper1` changes under a spec, full suite, bundle v14. Task 12c pilot v3 config.
   This is the largest remaining code block and touches guarded code: plan it with
   `superpowers:writing-plans`, TDD, review rounds.
7. [A] Merge the workload branch into main (resolve the amendment conflict), PR, CI.
8. [R][$] Campaign: Linux build host → G2 (weights lock, image, receipt, O05) → **tokenizer gate
   R0–R2 on the built image** (R4 thresholds; redraw p1a-v2 if failed) → pod → qualify → pilot v3
   (first-run raw-evidence gate) → [B] 12b sample-size rule from pilot variance → DEVELOPMENT
   runs (MIX1, E1 NATURAL_EOS) → [B] MIX2 freeze record → MIX2 OPEN-DEV runs → Task 14 H3 →
   FINAL runs → export, stop billing.
9. [A] Tasks 15–16: realism comparison, data subsection (600–900 words, Russian), threats to
   validity (B2 exclusion, CUDA labelling, batch non-invariance, EMPTY cells at 4096).

Rough wall-clock, assuming no F1/F2/R4 loops: labelling ½ day; hand-label 1 day (researcher);
slice + audit 1 day; Task 12 + 13c 3–5 days of agent work with reviews; campaign per the v2/v3
contract (multi-day pod time; the exact totals live in the configs and pilot contract).
