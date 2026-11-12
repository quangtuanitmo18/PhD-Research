# Paper 1 study-contract amendment: real-prompt workload, MIX2, pool partitioning — 2026-11-10

**Status: SIGNED by the researcher in chat on 2026-11-10 ("oke chốt"). Supervisor delegated the
decision to the researcher (reported 2026-11-11, see §4). Not yet implemented.**

Category B (changes the workload, splits and campaign cells). Design:
`docs/specs/2026-11-09-paper1-workload-dataset-design.md`. Plan (pre-registered 2026-11-10):
`docs/plans/2026-11-10-paper1-workload-dataset-plan.md`.

## 1. What is decided

1. **Prompt source.** The v2 prompt bank (`environment/nvidia/release-assets-v1/workloads/prompt-bank.json`,
   filler text) is retired as Paper A's prompt source. It stays frozen and untouched for audit history.
   Paper A uses a frozen slice of a thesis-wide pool built from WildChat-1M (ODC-BY) English first
   user turns, plus long-context material for L≈4096 that passes license gate G-LIC.
2. **Task families** F1 short answer, F2 transform, F3 open writing, F4 code, F5 math/reasoning;
   OTHER excluded from Paper A. Labels from prompt text only, by a pinned local model different
   from the measured Qwen models; reliability gate kappa ≥ 0.70 on 300 hand labels before any GPU run.
   The length model's task-class one-hots refer to F1–F5 instead of the v2 task classes.
3. **L handling.** NATURAL_EOS and MIX cells use L-bins (target ± 25 %, design table);
   FIXED_LENGTH cells use real text cut to the exact target L. Caps M are unchanged per cell.
4. **Splits and partitions.** The whole pool is partitioned once by hashed user id and MinHash
   near-duplicate clusters into P1A (40 %), VAULT-B, VAULT-P2, VAULT-P3, OPEN (15 % each).
   Vaults are sealed until the corresponding paper freezes its method. Any earlier paper's data
   may be reused as TRAIN/SELECTION later; a FINAL set comes only from the paper's own vault.
5. **Mixes.** MIX1: four marks equal weight, family weights from WildChat shares.
   MIX2 ("polarized", high CV(N)): at each mark, lowest- and highest-median-N families from
   pilot/DEVELOPMENT TRAIN E1 NATURAL_EOS runs, 50/50; frozen by a separate record before any MIX2 run.
6. **New campaign cells.** MIX2 at rho ∈ {0.75, 0.92}: 5 DEVELOPMENT + 3 FINAL seeds per rho
   (16 runs); 10,000-completion tail sampling only for FINAL rho = 0.92, 2,000 otherwise
   (≈ 56k completions, ≈ +11 % of 492k).
7. **Pre-registered hypotheses** H1 (coverage), H2 (kappa ≥ 0.70), H3 (CI lower bound of
   CV(N|MIX2)/CV(N|MIX1) > 1.25) and falsification rules F1–F3 as written in the plan.

8. **Text degeneration (minimal).** Generated text of every request is persisted in bundle v13;
   a pre-registered detector (finish_reason = length and repeated-4-gram share >= 0.50 in the
   last 128 tokens) is validated once on DEVELOPMENT; Paper A reports the rate per family.
   Degenerate requests are never excluded from main results.

9. **Isolated-cell sample sizes.** E1 and E5 sequential cells follow the pre-registered precision
   rule in plan Task 12b (FIXED_LENGTH: smallest n in {300, 500, 1000, 2000} meeting 2 % mean /
   10 % p99 CI half-width targets; NATURAL_EOS: one pass over prompts + 10 % repeat; seed 11 keeps
   2,000 as tail anchor). Queueing cells, E2 cells and seed counts unchanged. Signed by the
   researcher in chat on 2026-11-11 ("chốt cho tôi đi", delegating the choice).

10. **Pilot redesign (pilot v3, plan Task 12c).** The pilot uses the frozen Paper A slice and
    bundle v13; Task 12b's between-run variance is pooled across pilot E1 cells on the relative
    scale; qualification adds KV capacity, prefix-cache-hit = 0, EOS-counting and power-capping
    permission checks; one optional 16-client diagnostic cell. Blocked with Task 12 until the
    supervisor's no-objection. Signed by the researcher in chat on 2026-11-11 ("ừ làm đi").

11. **H3 within marks.** H3/F3 use within-mark CV(N) ratios for the marks with cap >= 128
    (256, 1024, 4096); supported if the CI lower bound exceeds 1.25 in at least 2 of 3. Decided
    before any data, after a synthetic simulation. Chosen by Claude at the researcher's request in
    chat on 2026-11-11 ("b thấy nên làm thế nào"), delegating the choice.

## 2. What this record authorizes now

- Offline pool and slice work, plan Tasks 1–11 and 13: license verification, dataset downloads
  (each still needs approval in chat: name, source, size), pool extraction, clustering,
  partitioning, labelling, slice drawing, exact-fit prompts, audit, Mac diagnostic. These tasks
  create new files under `analysis/workload/`, `tests/analysis/workload/`, `data/raw/external/`,
  `data/interim/pool-v1/`, `data/processed/pool-v1/`, `docs/evidence/`.

## 3. What stays blocked

- Plan Task 13b (text persistence in `src/paper1/nvidia_runtime.py`) is a v13 code change: it follows the v13 raw-evidence spec process (addendum + sign-off), not this record.
- Plan Task 12 (new `release-assets-v2`, `configs/nvidia-campaign-v3-*.toml`, changes in
  `src/paper1/nvidia_workload.py`, `nvidia_contract.py`, `nvidia_calibration.py`, bundle v13
  integration) until the supervisor's no-objection is recorded below.
- Any GPU run. v1 assets, v2 configs and bundle v12 are never modified.
- If the supervisor requires synthetic-only prompts: the source switches to the design's option B
  (meaningful synthetic, v3); items 2–7 stay as decided; this record is amended, not replaced.

## 4. Supervisor response

- **Date:** 2026-11-11. This is the date the researcher reported the response in chat. The form
  of the exchange with the supervisor was not stated.
- **Response:** no verbatim supervisor text exists. The source is the researcher's statement in
  chat, quoted verbatim: "tôi hỏi lại thầy rồi, thầy cho tôi toàn quyền quyết định với bạn". This
  is *as reported by the researcher; it is not the supervisor's own words*.
- **Interpretation:** the supervisor delegated the decision on question 5 (Track S document) to the
  researcher. The researcher keeps the signed design: real prompts, WildChat first turns. This
  delegation is treated as the no-objection required by §3.
- **Communicated (researcher's statement in chat, 2026-11-12: "đã báo"):** the supervisor was told the three facts that arose after the seal:
  - 41.2 % of the English first-turn pool is excluded under B2;
  - the exclusion is concentrated in the 1024 bin;
  - the 4096 bin holds TRAIN 258 / SELECTION 283 / FINAL 292 prompts.

  Reported by the researcher on or before 2026-11-12; no objection recorded. They are reported in
  threats to validity regardless.
- **Effect:**
  - The Task 12 block in §3 that comes from this record is lifted for code, configs and assets,
    when Task 12 is reached.
  - GPU runs, downloads and any other billable action still need the researcher's explicit
    approval in chat (CLAUDE.md guardrail 1). That rule is unchanged.

## 5. Interactions with other records

- `2026-11-09-paper1-gap1-gap6b-methodology-amendment.md` (Gap 1, 1-A): unchanged in substance;
  the cap-invariance check (§1.5) needs prompts shared between P02 and P06 — the new slice must keep
  one prompt set per L-bin shared across caps for that check.
- Research design §161 (class assigned without observing the response) is satisfied by item 2.

## Sealing record (pool-v1, 2026-11-11)

The `pool-manifest.json` SHA-256 is `6734830e15ff671fdf00bcbe9e4b84a7df36d42f768acf415e323a6da477d804`. The partition manifest SHA-256s are:

| Manifest | SHA-256 |
|---|---|
| P1A | `a80926f7…` |
| VAULT-B | `feac5de2…` |
| VAULT-P2 | `96b14e6f…` |
| VAULT-P3 | `84200aa7…` |
| OPEN | `68042461…` |

The full record is in the balance amendment's sealing section.
