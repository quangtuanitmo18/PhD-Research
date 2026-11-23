# Amendment to the signed warm-up note W-e: measurability rule (W-1) — SIGNED 2026-11-23

- **Amends:** `docs/decisions/2026-11-23-paper1-v4-warmup-convergence-note.md` (W-e signed 2026-11-23 in
  8638d9d; implementation note appended in f0f4b42; the file's SHA-256 today is `58b92e79…15a4`). That
  file is not edited.
- **Category B:** it changes when a run is refused. Nothing is implemented before the signature.
- **Status:** signed 2026-11-23, with the per-run report of §2a added before signing. Nothing about
  the gate's ratio (1.5), its windows (first and last 50, dispatch order) or `warmup_min` changes.

## 1. What happened (T9 on image 2g, `docs/evidence/t9-2g-2026-11-23/`, W-1)

- Pilot run `external3b-OPEN-DEV-3B-RHO075` completed 100 of 100 warm-up requests (pilot
  `warmup_min` 100).
- Window 0: median per-token time 10.127 ms over 50 values. Window 1: 10.104 ms over **49** values.
- The engine was warm (ratio about 1.00), but the run was refused as
  `WARMUP_ENGINE_WARMTH_UNMEASURABLE` and marked FAILED, and the campaign stopped.
- Cause: the implementation note requires at least 100 per-token times in total. The pilot's
  `warmup_min` is exactly 100, so one request without a per-token time refuses the whole run. Such a
  request has N < 2 output tokens, or no decode time.
- The signed rule compares the medians of the first and last 50-window. The signed simulation gave
  every request a per-token time, so this case was never tested.

## 2. Proposed rule (replaces the "Refusal codes" bullet for UNMEASURABLE only)

- The windows are the **first 50 and the last 50 dispatched warm-up requests** (dispatch order, among
  the completed warm-up requests, as now).
- Each window's median is taken over the requests of that window that have a per-token time.
- `WARMUP_ENGINE_WARMTH_UNMEASURABLE` when **either window has fewer than 10 per-token times**. There
  is no total of 100.
- Unchanged:
  - `WARMUP_ENGINE_NOT_WARM` when the ratio exceeds 1.5;
  - the per-token time itself (engine decode time / (N − 1) first, else the client's
    first-token-to-last span);
  - the drifts stay diagnostic only.

## 2a. Per-run report of the missing share (added at the researcher's request before signing)

- The count of per-token times in each window (first 50, last 50) is **recorded per run** and listed
  in the pilot report. This is a diagnostic, not a gate.
- If the pilot shows a missing share **above 10 %**, that is outside the range the simulation
  checked. Its handling is then decided **in writing before the sample-size record is signed**.

## 3. Evidence (`docs/evidence/warmup-sim-w1-2026-11-23/`)

**Real-data input** (`mlx-per-token-availability.json`, script `mlx_per_token_availability.py`):
- MLX WP2a, Qwen2.5-7B, synthetic v2 prompts, three seeds: **0 of 1,360** requests lack a per-token
  time.
- By mark: 0/880 at M = 32, 0/240 at M = 128, 0/240 at M = 512. WP2a has no M = 256.
- MLX records no engine decode time, so its per-token times come from the client span, as the
  harness's fallback does.
- Upper 95 % bounds (rule of three): 0.34 % (M = 32), 1.25 % (M = 128, 512; also used for M = 256).
- Limits:
  - the prompts are synthetic, so real prompts may give shorter answers;
  - on vLLM the engine decode time may be absent for some requests.
  The sensitivity cases cover both.

**Simulation** (`w1_measurability_sim.py`; the signed study's engine model, workload and 48 cells,
imported unchanged; 1,000 trials per warm cell, 500 per cold cell; `results.json`, `summary.txt`,
`run.log`).
- Each request lacks a per-token time independently with probability q(mark).
- Scenarios: MLX upper bound; 0; 5 %; 10 %; and 75 %. At 75 % about 12 values are left per window,
  near the minimum.

Warm engine, cells (of 48) with a false-failure rate ≤ 1 % per run, for each reason:

| q | current: NOT_WARM | current: UNMEASURABLE | proposed: NOT_WARM | proposed: UNMEASURABLE |
|---|---|---|---|---|
| MLX upper bound | 48 | **24** (pilot cells 59.5–66.8 %) | 48 | **48** (max 0.000) |
| 0 | 48 | 48 | 48 | 48 |
| 5 % | 48 | 24 (up to 99.7 %) | 48 | **48** (max 0.000) |
| 10 % | 48 | 24 (up to 100 %) | 48 | **48** (max 0.000) |
| 75 % (stress) | 48 | 0 | 48 | 0 (max 34.5 %) |

- The current rule fails every pilot-size cell at realistic q. The main size (200) needs only 100 of
  200, so the main cells pass. This is the T9 finding.
- The proposed rule meets the target in all 48 cells for q up to 10 %.
  - 0 of 1,000 trials failed in every cell. The 95 % upper bound per cell is 0.3 %.
  - At q = 75 % it is UNMEASURABLE in up to 34.5 % of runs, which is what a minimum of 10 means. That
    much missing data would itself be a finding to stop on.

Cold engine (the signed study's cold model: per-token time × (1 + (f − 1) e^(−j/τ)); 7B; four load
cells; pass rate = not detected, lower is better; maximum over the four cells):

| warmup_min, f, τ | signed study (q = 0) | proposed, MLX upper bound | proposed, 10 % | proposed, 75 % |
|---|---|---|---|---|
| 100, 3, 30 | 0.076 | 0.094 | 0.112 | 0.168 |
| 100, 5, 30 | 0.000 | 0.000 | 0.000 | 0.008 |
| 200, 3, 30 | 0.000 | 0.000 | 0.000 | 0.006 |
| 100, 2, 30 | 1.000 | 1.000 | 1.000 | 0.694 |
| 100, 5, 10 | 1.000 | 1.000 | 1.000 | 0.512 |

- With the new minimum the gate's power is about the signed study's: it detects a slow, large
  coldness (f ≥ 3, τ = 30). As already in the signed study, it does not detect a fast one (τ = 10) or a
  small one (f ≤ 2).
  - The pilot check of W-e's assumption (signed item) is what covers that.
  - Missing values cost little power at realistic q.
- The "current" columns are not comparable for power: with any missing value it refuses as
  UNMEASURABLE, which is not detection (`summary.txt`).

## 4. What would change on signature (Category B, after the signature only)

- `src/paper1/nvidia_runtime.py`, `verify_warmup_result`:
  - head and tail become the first and last 50 dispatched requests;
  - the medians are taken over the present per-token times of each window;
  - UNMEASURABLE when either window has fewer than 10 (`WARMUP_MIN_PER_TOKEN_SAMPLES`, unchanged);
  - the message names the count in each window.
- Tests, each changed expectation annotated "by the signed W-1 amendment":
  - one per-token time missing in each window → measured, not refused;
  - 9 in one window → UNMEASURABLE;
  - the T9 case (99/100, warm) → PASSED.
- The implementation note of the W-e file is not edited. This amendment is the record.

## 5. Decision

- [x] Sign the proposed rule (§2) as an amendment to W-e, with the per-run report of §2a.
- [ ] Other (state the rule).

Signed by: Nguyen Quang Tuan (quangtuanitmo18) Date: 2026-11-23 (in chat: "Ký W-1 (tối thiểu 10 giá trị mỗi cửa sổ; kèm báo cáo tỉ lệ thiếu) — Nguyen Quang Tuan (quangtuanitmo18), 2026-11-23")
