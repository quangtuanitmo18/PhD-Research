# Paper 1 decision record: MIX2 weight rules fixed before data (2026-11-13)

**Status: SIGNED by the researcher in chat on 2026-11-13 ("Ký theo đề xuất"), before any pilot v3
run. Contains no data.** Signs the proposals for OD-M1–OD-M5, OD-R2 and the draft choices 2b, 2e,
2f made in `docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §5 and in chat.

- Authority: `docs/specs/2026-11-09-paper1-workload-dataset-design.md` (MIX2 "polarized"
  algorithm, anti-cherry-picking rule), plan `docs/plans/2026-11-10-paper1-workload-dataset-plan.md`
  (H3/F3, Task 14). The algorithm itself (lowest and highest median N per mark, 50/50, TRAIN
  E1 NATURAL_EOS, N only) is unchanged; this record fixes what the design left open.
- Replaces §2 a–g of `docs/decisions/2026-11-13-paper1-mix2-weights-freeze-draft.md` (that file
  remains the fill-in template for §3–§5).
- Category B (adds rules that change asset digests once applied). Does not change H1–H3, F1–F3,
  thresholds, splits, seeds or cells.

## 1. Facts the rules rely on (read from the repository, not run)

1. `configs/nvidia-campaign-v3-*.toml`: `temperature = 0.0`; NATURAL_EOS TRAIN runs pass over the
   same frozen TRAIN prompts in the pilot and in DEVELOPMENT. N is therefore close to a
   deterministic function of the prompt: DEVELOPMENT TRAIN adds prompts per family, not new
   randomness about N.
2. Pilot v3 cells P02–P05 have (L, M) equal to the four MIX marks 64|32, 256|128, 1024|256,
   4096|512; pilot `ordinary_completion_target = 200`.
3. `src/paper1/nvidia_workload.py` loads `mix2-weights.json` with the MIX1 loader: schema
   `p1a-mix1-weights-v1`, exactly the four marks, every non-EMPTY family listed, weights ≥ 0
   summing to 1 within 1e-9. A mark cannot be omitted.
4. `analysis/workload/slice_p1a.mix1_weights` raises when a mark has no non-EMPTY family, so a
   slice with such a mark is never built.

## 2. Rules

**M-a (input set; was 2a, OD-M2).** Conditional on counts only, never on N values:
- Count, in the pilot v3 TRAIN seed 11 E1 NATURAL_EOS runs (completed rows with raw evidence
  CAPTURED), the distinct prompts per (mark, non-EMPTY family).
- If every (mark, non-EMPTY family) has ≥ 30 distinct prompts → input = **pilot TRAIN seed 11**.
- Otherwise → input = **DEVELOPMENT TRAIN seeds 11 and 29** E1 NATURAL_EOS runs.
- The tool computes and writes the counts and the resulting choice **before** it reads any N
  value; the choice is recorded in the filled record.

**M-b (minimum prompts; was 2b).** A family with < 30 distinct prompts at a mark in the chosen
input is ineligible for MIX2 at that mark (weight 0; still listed, as the loader requires).

**M-c (ordering and ties; was 2c, extended by OD-M4).**
- Lowest: smallest median N; ties → smaller mean N; ties → smaller cap-hit share; ties → lower
  family index (F1 < … < F5).
- Highest: largest median N; ties → larger mean N; ties → larger cap-hit share; ties → lower
  family index.
- Mean N and cap-hit share are computed with cap-hit rows at N = cap (M-e).

**M-d (degenerate marks; was 2d, OD-M1 and OD-M4).**
- Exactly one eligible family at a mark → that family 1.0, all other non-EMPTY families 0.
- Two or more eligible families and lowest = highest after M-c (all tie-breaks equal) → the mark
  uses the MIX1 weights of that mark unchanged (`mix1-weights.json`).
- No mark is dropped. Each case is flagged in the record.

**M-e (cap hits; was 2e).** Cap-hit rows (finish_reason = length) are included with N = cap; the
cap-hit share per (mark, family) is reported.

**M-f (mark 64; was 2f).** The algorithm applies at mark 64 as at the other marks, with M-c.

**M-g (was 2g).** Deleted: a mark with no non-EMPTY family cannot reach the writer (§1.4).

**M-h (consequence for H3, OD-M1; no change to H3).** If a mark among 256 / 1024 / 4096 falls
under M-d, R_m = 1 at that mark by construction and counts as not exceeding 1.25. H3 ("≥ 2 of 3
marks") is kept unchanged; it then effectively requires both remaining marks. This is accepted
as stricter, and stated here before data.

**M-i (descriptive SELECTION-only ratio, OD-M5).** Because the MIX2 pair is chosen on TRAIN-prompt
N and H3 is measured on TRAIN + SELECTION runs, Task 14 also reports R_m per mark computed on
SELECTION prompts only, with the same bootstrap. Descriptive; it does not decide H3 or F3.

**M-j (pinning, OD-R2).** The tools pin the SHA-256 of the signed rule files — this record and
`docs/decisions/2026-11-13-paper1-task12b-rule-amendment.md` — not of the filled records. The
isolated-cell sample-size template needs no separate signature: all its rules are in the signed
Task 12b amendment (R1–R9).

## 3. Consequences (applied 2026-11-13)

1. `docs/decisions/2026-11-13-paper1-mix2-weights-freeze-draft.md` §2 points here.
2. Plan Task 14: M-i added as a descriptive item; changelog line added.
3. Spec `docs/plans/2026-11-13-paper1-pre-pilot-tools-and-rehearsal-spec.md` §0.6, §2.2–§2.3, §5
   updated.
4. Scheduling: under M-a's pilot branch, the MIX2 record is filled between the pilot (S2) and
   DEVELOPMENT (S3), in the same pause as Task 12b, and both feed one asset rebuild and bundle.
   Under the DEVELOPMENT branch, S3 needs the planned pause described in the template.

## Sign-off

- Rules M-a to M-j: SIGNED by the researcher (Thanh) in chat on 2026-11-13 ("Ký theo đề xuất"),
  before any pilot v3 run.
- Not signed by this record: OD-R1 (headline display items draft), session cost ceilings, PD-1,
  the pre-registration snapshot rebuild.
