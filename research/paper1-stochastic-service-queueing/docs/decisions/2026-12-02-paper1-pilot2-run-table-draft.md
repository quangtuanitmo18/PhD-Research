# Paper 1, campaign v4: pilot 2 run table, stage caps and stop rules — revision 3, SIGNED

- **Status: revision 3, SIGNED 2026-12-03** (sign-off at the end). The reviewer confirmed it in the fourth ruling of 2026-12-03, with C1 (§8 real-pod rule) and rule 16 carrying the C2 outcome (§7.4). The researcher signed the caps of §7.2. Signing authorizes no spend: each stage still needs its own signed authorization on the day, and the rental itself needs the researcher's go (Sign 0).
- **Date:** revision 1 on 2026-12-02 (commit `647d1c0`); revision 2 on 2026-12-03 (`4a4467e`); revision 3 on 2026-12-03.
- **Class:** B. This record sets:
  - the pilot-2 run table (the signed 26-run table, unchanged);
  - the stage caps;
  - the whole-rental rule;
  - the L1 acceptance;
  - the day plan.
  It changes no estimator, split, analysis threshold or source digest.
- **Spec:** the reviewer's ruling "K1–K5 AND THE PILOT-2 RUN TABLE DRAFT", 2026-12-03, and the second ruling of the same day, "PILOT-2 REVISION 2, RENTAL-DAY SHEET AND DRY-RUN", both relayed by the researcher. §10 maps each ruling to the section that applies it.
- **Data that exist now:**
  - the rental-1 pilot (TRAIN seed 11 and SELECTION seed 47, at the old caps);
  - the step-2 natural-length probe (no queueing);
  - T9 on image 2k (fake engine on a CPU pod);
  - K1–K5 (local, `docs/evidence/k1-k5-2026-12-02/`).
  - No queueing data at M* = 1 024 exist, and no DEV or FINAL data.
- **Every duration is a planning number** derived from the sources in §0. None was measured at M*.

## What changed from revision 2

Only the edits of the second ruling of 2026-12-03 (§10.2). Nothing else changed.

1. **Balance rules (§7.3 rules 1, 5, 6; A2).** The researcher reads the balance on RunPod and types it into the script; the computed spend is a lower bound.
   - C0: balance ≥ max(70 USD, 32 h × the rate read at C0).
   - Sign 4: balance ≥ 19 h × rate, else no C9.
   - At any read: balance ≤ 10 USD is the whole-rental stop.
2. **Pre-collect snapshot (§4, §8 row 10b; A1):** a safety copy of the campaign directory to the Mac between Sign 4 and C9.
3. **KV line (§7.4 rule 2; A3):** read at the first vLLM start of qualify with the researcher present; no line found is a visible STOP-AND-READ.
4. **Supervisor statement (§8 row 0, Sign 3; A5).**
5. **Reruns before signing (§9 D4; A4)**, and a full `--gate` at HEAD.
6. **Open points of revision 2 ruled (§11).** The script set is the only source of commands on the day; the guide is reference text.

## What changed from revision 1

1. **Option B only:** the signed 26-run table on image 2k, with no source change. Option A (the 18-run list) and its arithmetic are withdrawn (ruling, "RUN TABLE").
2. **Caps table (§7.2):** qualify 19 800 s; estimate 21 600 s / 14 USD; collect 56 000 s / 35 USD; the others as in revision 1.
3. **Whole-rental rule (§7.3):**
   - no rental below a 70 USD balance;
   - a stop at 60 USD spent, watched by the researcher;
   - a check that time spent is at most 1.3 × the plan before the collect authorization;
   - RunPod's documented behaviour at a 0 USD balance.
4. **L1 (§1):**
   - condition 3 of ADD §11.6 is dropped;
   - the ceiling that counts is the client ceiling through the harness path;
   - the acceptance values are fixed.
5. **Day plan (§8):** the stage boundaries where the researcher signs, and which stages run unattended.
6. **Open points:** every open point of revision 1 is ruled (§10). The new open points are in §11.
7. **Unchanged:**
   - §2–§4 (qualify, estimate, freeze and rehearsal);
   - §6 (report);
   - §7.4 (stop rules).

## 0. Sources and planning rates

### 0.1 Source keys

| Key | File (and key/section) |
|---|---|
| AMD | `docs/decisions/2026-11-25-paper1-v4-uniform-output-cap-amendment-draft.md`, SIGNED 2026-11-25 (branch `feature/paper1-pilot-rental1`), §B3 |
| LOG | `docs/decisions/2026-11-25-paper1-v4-post-pilot-amendment-log.md` (same branch), entries 10–11 |
| B3 | `docs/evidence/post-pilot-b1-b3-2026-11-25/b3-time-scale-audit.md` (same branch), §0 table and §1 items |
| PROBE | `docs/evidence/step2-natural-length-probe-2026-11-25/mstar-table.txt` and `README.md` (same branch) |
| DR4 | `docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md` (§4 M4, §6 R4.6, §7) |
| RT1 | `docs/decisions/2026-11-16-paper1-dr4-pilot-v4-run-table.md` (rental-1 run table; §3 Q5 sampler rule) |
| RL | `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` (L2, L4–L8) |
| BS | `docs/decisions/2026-11-23-paper1-v4-budget-scope-note.md` (B1–B5) |
| D4 | `docs/decisions/2026-11-28-paper1-v4-persist-off-send-path-note.md` (§7, §9) |
| ERR | `docs/decisions/2026-11-30-paper1-v4-d4-erratum-o4-and-closed-loop.md` (§1) |
| ADD | `docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md` (§2, §5–§11.6) |
| GUIDE | `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md` ("Giá trị hiện hành" table; stage C) |
| CHK | `docs/plans/2026-11-24-paper1-rental-day-checklist-plan.md` (§4) |
| T9 | `docs/evidence/t9-2k-2026-12-01/README.md` and `step1/ceiling-*.json` |
| K | `docs/evidence/k1-k5-2026-12-02/README.md` |
| CFG | `configs/nvidia-campaign-v4-pilot.toml` (read only) |
| CON | `src/paper1/nvidia_contract.py` (read only): `v4_pilot_cell_table` `:1156-1217`, `_validate_v4` `:1233-1297`, `V4_PILOT_RUNS` / `V4_PILOT_COMPLETIONS` `:1060-1061` |
| REH | `src/paper1/nvidia_rehearsal.py:37-50` (read only): `REHEARSAL_MAX_SECONDS`, `REHEARSAL_MAX_USD`, `REHEARSAL_CELLS` |
| CAL | `src/paper1/nvidia_calibration.py` (read only): `CHECK_PROBE_WINDOW_S = 480.0` `:246`, `DEADLINE_CAL_SEGMENT_ROWS = 1100` `:1944` |
| R1-* | rental-1 results in `~/paper1-results/nvidia-campaign-v4-pilot-rental1/` (`reports-001/diagnostics_v4.json`, `measurement_report_v4.json`, `pilot-items-1-4.md`, `pod-c-logs/c-logs/c6-qualify.log`, `c7-estimate.log`); `docs/evidence/stage-c-collect-2026-11-24/README.md`; `docs/evidence/stage-c-rehearsal-2026-11-24/README.md` |
| RP | RunPod documentation, read 2026-12-03 through the RunPod MCP `search-docs`: `https://docs.runpod.io/accounts-billing/billing` ("Low balance behavior") and `https://docs.runpod.io/pods/pricing` ("Account limits") |

### 0.2 Fixed inputs

| Item | Value | Source |
|---|---|---|
| Image | `tuanquang1811/paper1-nvidia-harness@sha256:ff1e9ef0…9528` (image 2k) | GUIDE; T9 |
| Release descriptor | `ea14a2cf…24ff`, 99 files | GUIDE; T9 |
| Template | `w2dkxotzfs` (`paper1-harness-2k`) | GUIDE; T9 |
| Run table | the signed pilot v4 table: 26 runs, 17 300 completions (P05 halved by AMD A4) | RT1; AMD A4; CON `:1060-1061`, `:1156-1217` |
| Output cap | M* = 1 024 for all four MIX1 marks and both models | AMD A1 |
| λ̂_cap | μ̂(16) from closed-loop qualification at k = 16 on the TRAIN pool, mark-balanced, at least 1 600 completions, 2 replicates | AMD B2; LOG entry 11; CFG `[capacity_qualification]` |
| Check probe | 0.80 × λ̂_cap, 480 s window, 120 s sub-windows; a diagnostic that stops the stage only on hard overload | AMD B2 (X1); CAL `:246` |
| DEADLINE-CAL | ρ 0.40, 1 100 rows, seed 101 | DR4 header; CAL `:1944`; B3 item 14 |
| Pilot limits | warm-up min 100; warm-up timeout floor 1 800 s; drain 600 s; request timeout 300 s; outstanding cap 512 | CFG `[limits]`; AMD B3 |
| Timing prior | none at M*: pilot 2 runs on the warm-up floor; the B4 guard refuses a rental-1 prior | AMD B3–B4; ADD §11.4 |
| Seeds | 11 → TRAIN, 47 → SELECTION; 3B runs TRAIN only (as in the contract) | CFG; CON `:1290-1291`; ruling 5 |
| Signed records in force | RL (L1–L9, T-b), BS (B1–B5 = (a)), D4 (Q4 = b) and ERR, AMD (A–E) | as listed |

### 0.3 Planning rates under M* (derived, not measured)

Revision 1 §0.3 is unchanged. In short:
- 7B λ̂_cap 1.29 rps central (1.10 slow, 1.50 fast);
- 3B λ̂_cap 2.02 rps (1.72 slow);
- 7B S at c = 1 is 7.9 s;
- E1-P05 S is 12.4 s;
- 60 s overhead per run and 40 s per model switch.

Run time formula: `(100 warm-up + 1.1 × completions) ÷ rate + 60 s`. The A100 price is read at pod creation (C1). The reference rate, 2.19 USD/h, is rental 1's.

## 1. L1 on the A100 pod, before qualify (ruling 3)

**Condition named before the rental (N7, ADD §11.6):**
- The campaign directory is on `/workspace` of the A100 pod, as the preflight requires (`nvidia_qualification.py:486-550`).
- Rental 1's `/workspace` was a distributed FUSE filesystem (D4 §1.1).
- **The storage type of pilot 2 is read at L1-a and recorded as a condition of the measurement.**
- After D4 the disk no longer gates the send path (D4 §7; ruling 3). So the type is recorded and reported; it is not an acceptance condition.

| Step | What it measures | Size / duration | Acceptance (fixed now, independent of λ̂_cap) | Stop rule |
|---|---|---|---|---|
| L1-a | `findmnt -T` and `df -h` of `${PAPER1_REMOTE_CAMPAIGN_ROOT}` | 2 commands, under 1 min | recorded (type, source, free space) | — |
| L1-b | `persist()` median / p99 / max on that directory (`client_ceiling` `persist` block) | 200 calls, inside L1-c | **reported only** | — |
| L1-c | Client ceiling through the harness path, at 1 024 tokens (and at 32), one SSE chunk per token: closed loop, and the highest open-loop rate that is OK | ADD §11.6 (b–c); about 10 min | at 1 024 tokens, **closed-loop requests/s ≥ 10** and **highest OK open-loop rate ≥ 10 req/s**. The persist-bound field `harness_ceiling_requests_per_s` is reported only | stop, report; no qualify |
| L1-d | Dispatch lag through the harness send path (N7 tool, 3 runs × 110 requests at 4.3–6.7 req/s, campaign on that directory) | 330 requests; about 5 min | **`late_at_gate` = 0** and **lag p99 within the M4 limit (< 5 ms, DR4 §4)**, in every run. A p99 above 1 ms is reported | stop, report; no qualify |
| L1-e | `lag_probe.py` baseline on the A100 pod (AMD D3) | about 2 min | reported | — |
| L1 total | | **≈ 1 200 s** (inferred) | | |

**Condition 3 of ADD §11.6 (2 × rate × persist p99 ≤ 0.25) is dropped.** D4 superseded it, and L1-d tests the lag through the harness path itself.

10 req/s works as a fixed value because it is about 4–5 × the highest planned open-loop rate: 0.80 × λ̂_cap(3B) = 1.62 rps central, 1.88 fast.

For comparison, T9 on the CPU pod gave (`step1/ceiling-*.json`, client block; not the A100):
- closed loop 201–211 req/s;
- open loop `highest_rate_ok` 128 req/s at 1 024 tokens, on both disks.

After L1, delete `l1-probe` and `l1-lag` before the next C-step (ADD §11.6).

## 2. qualify (A/B/C) for both models, and `lag_probe`

Unchanged from revision 1.

| Stage | What it measures | Size | Expected time (source) | Acceptance | Stop rule |
|---|---|---|---|---|---|
| KV cache check (C5, before qualify) | `GPU KV cache size` line in the vLLM log | — | — | ≥ 104 000 tokens (CHK §4: 16 × 6 485) | stop and ask before qualify |
| `paper1ctl qualify` | E0 overhead regimes A/B/C, both models. The regimes keep their caps (AMD A4; B3 item 16) | as image 2k (B3 item 16: 3 024 attempts per model) | **9 780 s** = 2 h 43 min (R1 `c6-qualify.log`: 13:26:41Z → 16:09:41Z). B3 item 16: not changed by M* | QUALIFIED report for both models | any failure record: stop and report |

## 3. estimate

Unchanged from revision 1. The order is fixed by ADD §11.1: capacity (2 replicates per model), check probe, DEADLINE-CAL, `estimate.json`.

| Step per model | Size | 7B expected (central / slow) | 3B expected (central / slow) | Acceptance | Stop rule |
|---|---|---|---|---|---|
| Capacity replicates 1 and 2 | ≥ 1 600 completions each; attempt budget 3 432 (ADD §11.2) | 1 344 / 1 576 s each | 857 / 1 005 s each | agree within **5 %**. More than 3 % apart: DEV and FINAL use **3 200** (AMD B2) | `CAPACITY_REPLICATES_DISAGREE` and `UNRESOLVED`: §7.4 rules 4–5 |
| Check probe | 480 s window + drain | 480 s + drain | 480 s + drain | reported diagnostic | §7.4 rule 6 |
| DEADLINE-CAL | 1 100 rows at ρ 0.40 | 2 132 / 2 500 s | 1 359 / 1 594 s | rc 0 | failure record: stop and report |

**Estimate total: about 9 150 s central, about 10 500 s slow.** The 0.99 share of time at c = 16 is taken from T9, which used a fake engine. On a real engine the share is not known.

## 4. freeze, rehearsal, export and Mac-side verify before collect

Unchanged from revision 1.

| Step | What | Expected time (source) | Acceptance | Stop rule |
|---|---|---|---|---|
| `candidate-main`, `freeze` | No timing prior at M*, so the warm-up limits are on the floor (1 800 s); `feasibility-report.json` written | 200 s (rental 1, R1-REH) | freeze rc 0; read the feasibility report (ADD §4) | any `freeze refused`: stop; no hand edit |
| Warm-up margins on the floor | K01: 790 s against 1 800 s, 2.28×. E1-P05: 1 240 s against 1 800 s, **1.45×**. Ruling 6 accepts the 1.45× as a known margin: the service time is fixed-length with low variance, and a timeout gets the one L5 rerun | — | — | — |
| Rehearsal (C8R1–C8R7) | The 4 base cells of REH: OPEN-DEV RHO092, NOSAMPLER RHO092, PILOT-E6 BURST075, CL-MIX1-3B K04. L7 is not applied without a prior | about 1 800 s including the Mac copy (inferred) | the go/no-go table reads `attempts`, `rerun_order`, `rehearsal_selection.l7_applied = false` (ADD §9) | stopped by its cap = INCONCLUSIVE; no PARTIAL run is rerun |
| Export the rehearsal; on the Mac, `verify-copy`, report and diagnostics (C8R6–C8R7) | Mac side, before C9 | included above | `COPY_VERIFIED`, `RELEASE-OK`, negative checks rc 2 | stop before collect |

**Pre-collect snapshot (A1, revision 3).** Between Sign 4 and C9, with no paper1 process running:
- tar the campaign directory (qualification, estimate and freeze outputs; no weights) to a path outside it;
- copy it to the Mac and compare SHA-256 on both sides;
- read-only on the campaign directory.

It is a safety copy, labelled so (`SAFETY_COPY_NOT_EXPORT`), not a replacement for C10–C12. Reason: the pod has no network volume (§7.3), and nothing leaves it for 9–10 h of collect. Without it, a pod lost overnight also loses qualify and estimate (about 7 h and 16 USD).

## 5. collect: the signed 26-run table

Each row is `(100 + attempts) ÷ rate + 60 s`, with the rates of §0.3:
- central: λ̂_cap(7B) 1.29 and λ̂_cap(3B) 2.02;
- slow: 1.10 and 1.72.

E1 service times are fixed-length, so their rows have one value.

| # | Run (seed → split) | Completions (attempts) | Rate (central) | Central | Slow | Why |
|---|---|---|---|---|---|---|
| 1–2 | main7b-E1-P02-FIXED_LENGTH, seeds 11, 47 | 200 (220) each | 1 ÷ 0.4 s (assumption) | 188 s each | 188 s | E1 |
| 3–4 | main7b-E1-P03-FIXED_LENGTH, seeds 11, 47 | 200 (220) each | 1 ÷ 1.6 s (assumption) | 572 s each | 572 s | E1 |
| 5–6 | main7b-E1-P04-FIXED_LENGTH, seeds 11, 47 | 200 (220) each | 1 ÷ 3.1 s (assumption) | 1 052 s each | 1 052 s | E1 |
| 7–8 | main7b-E1-P05-FIXED_LENGTH, seeds 11, 47 | 100 (110) each | 1 ÷ 12.4 s | **2 664 s** each | 2 664 s | the cell lost on rental 1 |
| 9–10 | main7b-CL-MIX1-K01, seeds 11, 47 | 200 (220) each | X(1) = 1 ÷ 7.9 s | **2 588 s** each | 2 588 s | μ̂(1), S₀, G under M* |
| 11–12 | main7b-CL-MIX1-K04, seeds 11, 47 | 200 (220) each | X(4) 0.459 | 757 s each | 876 s | X(4), μ̂(c) |
| 13–14 | main7b-CL-MIX1-K16, seeds 11, 47 | 200 (220) each | X(16) 1.083 | 355 s each | 406 s | X(16), R2.7 against qualification |
| 15–16 | main7b-OPEN-DEV-RHO040, seeds 11, 47 | 200 (220) each | 0.516 | 680 s each | 787 s | ρ_nom → λ/μ̂(16); send-to-QUEUED gap |
| 17–18 | main7b-OPEN-DEV-RHO075, seeds 11, 47 | 200 (220) each | 0.968 | 391 s each | 448 s | as 15 |
| 19 | main7b-OPEN-DEV-RHO092-seed11 | 200 (220) | 1.187 | 330 s | 376 s | as 15; M4 at 0.92 |
| 20 | main7b-OPEN-DEV-RHO092-S-seed47 | 500 (550) | 1.187 | 608 s | 702 s | as 19 |
| 21 | main7b-OPEN-DEV-LONG-RHO075-seed11 | 5 000 (5 500) | 0.968 | **5 848 s** | 6 848 s | τ̂ at 0.75 (DR4 R4.6; ruling 4) |
| 22 | main7b-OPEN-DEV-LONG-RHO092-seed47 | 5 000 (5 500) | 1.187 | **4 779 s** | 5 594 s | τ̂ at 0.92 (DR4 R4.6) |
| 23 | main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | 1 000 (1 100) | 1.187 | 1 071 s | 1 246 s | the sampler pair (RT1 §3 Q5; ruling 9) |
| 24 | main7b-PILOT-E6-BURST075-seed11 | 1 000 (1 100) | 0.968 | 1 300 s | 1 515 s | M4 under Gamma(0.5) arrivals (DR4 §7) |
| 25 | external3b-CL-MIX1-3B-K04-seed11 | 200 (220) | X₃B(4) 0.745 (assumption) | 490 s | 563 s | the cell lost on rental 1; timing prior for DEV |
| 26 | external3b-OPEN-DEV-3B-RHO075-seed11 | 1 000 (1 100) | 1.515 | 852 s | 990 s | 3B ρ_nom → λ/μ̂(16) |
| | Model switches | — | — | 80 s | 80 s | |
| | **Total** | **17 300 completions** (CON `:1061`) | | **33 849 s ≈ 9.4 h** | **37 076 s ≈ 10.3 h** | |

Notes:
- The four E1-P05 and K01 runs take 10 504 s, 31 % of the central total. The two long runs take another 10 627 s, also 31 %.
- 3B K16 is not in the table: the two 3B qualification replicates are closed-loop k = 16 runs on the TRAIN pool (ruling 1).

## 6. Report after the rental

Unchanged from revision 1, §6, except that **τ̂ at 0.75 now comes from run 21** (ruling 4).

## 7. Budget caps, the whole-rental rule and stop rules

### 7.1 Rules applied (unchanged)

- Size each cap before its stage starts.
- Checkpoint at about 1.5 × expected: report, and continue if the logs advance.
- Hard cap at about 2–2.5 × expected, as a hang guard; never below 1.5 × (RL L8.1).
- Never restart a running stage over a cap (RL L8.1).
- A stage that finished but is over its cap at the final check keeps its result (`BUDGET_OVERRUN_KEPT`). The next authorization must cover the overrun (RL L8.3; ADD §2).
- Each authorization counts only its own time (BS B1). Idle time between stages is billed to the previous stage's authorization (ADD §2).

### 7.2 Cap table (ruling 11)

USD figures are at the reference rate of 2.19 USD/h. **The real rate is read at C1.** A USD cap is reported before signing when its seconds would cost more than its USD at that rate (§11, open point 1).

| Stage | Expected (central / slow) | Checkpoint (≈ 1.5×) | Authorization (hard cap) | Hard cap ÷ expected | Enforced by |
|---|---|---|---|---|---|
| Setup C1–C5 (pod, weights, assets, preflight) | 4 526 s (rental 1) | 6 800 s | 9 000 s (≈ 5.5 USD) | 2.0× | the researcher (no paper1 authorization) |
| L1 + `lag_probe` | 1 200 s (inferred) | 1 800 s | 2 700 s (≈ 1.6 USD) | 2.25× | the operator |
| qualify | 9 780 s (R1 log) | 14 700 s | **19 800 s / 12.1 USD** (USD = 19 800 s at 2.19 USD/h, rounded up; open point 1) | 2.0× (AMD B3: at least 1.5 × 9 900 s) | qualify authorization (checked during the stage, RL L8.2) |
| estimate | 9 150 s / 10 500 s | 15 750 s | **21 600 s / 14 USD** | 2.36× central, 2.06× slow | estimate authorization (AMD B3 minimum) |
| freeze | 200 s | 300 s | 600 s | 3× | billed to the previous authorization (ADD §2) |
| rehearsal + Mac verify | 1 800 s (inferred) | 2 700 s | 15 600 s / 10 USD, fixed in code (REH `:37-38`) | 8.7× | the rehearsal (code); in practice the whole-rental rule binds first |
| collect | 33 849 s / 37 076 s | 50 800 s | **56 000 s / 35 USD** | 1.65× central, 1.51× slow | collect authorization (operator cost approval at C8). **L6:** expected slow is 37 076 ÷ 56 000 = **66 %** of the authorization, within 70 % |
| export, copy, `verify-copy`, terminate (C10–C13) | 2 400 s (rental 1) | 3 600 s | 4 800 s (≈ 2.9 USD) | 2.0× | the operator |
| **Sum of expected** | **62 905 s ≈ 17.5 h ≈ 38.3 USD central; 67 482 s ≈ 18.7 h ≈ 41.1 USD slow** | | | | |

**Pre-collect checks against the new authorization** (GUIDE C7 and C9, recomputed for 56 000 s / 35 USD):
- the collect ETA printed by estimate must be **≤ min(39 200 s, 24.5 USD ÷ rate × 3 600 s)**, that is 0.7 × 56 000 s and 0.7 × 35 USD;
- at 2.19 USD/h the limit is 39 200 s (10.9 h), and the expected cost must be ≤ 24.5 USD;
- if either is over the limit: stop and ask before freeze.

Collect's checkpoint at 1.5 × (50 800 s) is below its hard cap (56 000 s), so the checkpoint is reached first.

### 7.3 Whole-rental rule (ruling 2)

**What RunPod does at a 0 USD balance (RP, read 2026-12-03).**
- The documentation says: "When your balance reaches \$0, Runpod automatically stops all of your running Pods."
- Billing runs every 5 minutes.
- A pod with a network volume is stopped, and its data stays on the volume.
- **A pod without a network volume is terminated, and its data cannot be recovered.**
- Pilot 2's pod has no network volume. A100 SXM data centers have none, and the template uses a 200 GB volume disk.
- **So a zero balance during pilot 2 deletes the campaign directory, with every run not yet exported.** The rules below are sized against this.
- Also documented (RP): a default spend limit of 80 USD/h, which does not bind here. Low-balance e-mail notifications are an optional account setting the researcher may turn on.

**Rules.**
1. **No rental below a balance of max(70 USD, 32 h × the rate read at C0)** (revision 3, A2).
   - The expected cost is 38–41 USD. 70 USD covers 1.5 × the slow case (about 62 USD) plus an export reserve.
   - At 2.19 USD/h, 32 h × rate = 70.08 USD, so the minimum is **70.1 USD**; at a higher rate it rises with the rate.
   - The researcher reads the balance on RunPod at C0, on the day, and types it into `p2-mac.sh c0`; the script refuses below the minimum.
2. **Whole-rental stop at 60 USD spent**, watched by the researcher.
   - BS B5 (b) would need code and is not done now. BS B5 (a) does not bound this rental, because the sum of the hard caps (about 69 USD at 2.19 USD/h) is above the stop.
   - Spent = hourly rate × hours since the pod was created. It is read at every sign point and at every unattended check (§8).
   - This figure is a **lower bound**: it leaves out the disk charge and any other line on the bill. The balance read on RunPod is what counts (rules 5 and 6).
   - At 2.19 USD/h, 60 USD is reached **27.4 h after pod creation**.
   - At the stop:
     1. stop the running stage (SIGTERM; billed at its elapsed time, RL L8.4);
     2. export, copy and `verify-copy`;
     3. terminate (C10–C13).
   - Starting from 70 USD, 10 USD remain for export and copy, about 4.6 h at 2.19. On rental 1, export to terminate took 0.66 h.
3. **Before collect is authorized (C8): if the time spent so far exceeds 1.3 × the plan, stop and report instead of authorizing.**
   - Plan up to C8 = setup 4 526 + L1 1 200 + qualify 9 780 + estimate 9 150 = **24 656 s**.
   - The limit is therefore **32 053 s ≈ 8 h 54 min after pod creation**.
   - Elapsed time is counted from the pod creation time recorded at C1.
5. **Balance at Sign 4 (revision 3, A2).** Before the "go" for C9, the researcher reads the balance on RunPod and types it in. It must be **≥ 19 h × rate**: 56 000 s (the collect cap) + 4 800 s (C10–C13) + 2 h reserve = 68 000 s ≈ 18.9 h, rounded up to 19 h. At 2.19 USD/h that is **41.6 USD**.
   - Otherwise: **no C9.** Export what exists, copy, `verify-copy`, terminate (C10–C13).
   - Arithmetic, not measured: starting from 70.1 USD with the stages before C9 on plan (about 7.6 h, about 16.6 USD of compute plus disk), the balance at Sign 4 is about 53 USD, which passes.
6. **Balance ≤ 10 USD at any read** (C0, each sign point, each unattended check) **is the whole-rental stop**, with the same actions as rule 2 (revision 3, A2). The researcher types the balance at each read; the script stops at ≤ 10 USD.
   - Starting from 70 USD, rules 2 and 6 meet: 60 USD spent leaves 10 USD. With a larger starting balance, rule 2 binds first; with charges the computed spend misses, rule 6 does.
7. Where the rules bind (arithmetic at 2.19 USD/h, not measured):
   - Every stage on plan and collect running to its full 56 000 s authorization gives 7.5 h + 15.6 h + 0.7 h export ≈ 23.8 h ≈ 52 USD. That is below the stop.
   - So the 60 USD stop binds only when the stages before collect overrun, and rule 3 catches most of those overruns first.

### 7.4 Stop rules

Unchanged from revision 1 (§7.4, rules 1–14), with these edits: rule 1 refers to the L1 acceptance of §1; rule 12 is the whole-rental stop of §7.3; revision 3 edits rules 2 and 12 and adds rule 15; the third ruling of 2026-12-03 adds rule 16.

1. **L1 not met** (§1, L1-c or L1-d): stop; no qualify (ADD §11.6).
2. **KV cache below 104 000 tokens** at the first vLLM start of qualify (revision 3; the researcher is present): stop qualify and ask (CHK §4). Preflight at C5 starts no vLLM, so the line cannot be read there. **No line found within the watch window is a visible STOP-AND-READ** for the researcher, never a silent pass (A3).
3. **qualify** writes any failure record: stop and report (RT1 §4).
4. **`UNRESOLVED`** capacity: stop.
   - Copy `estimate-failure.json`, `capacity-<m>.json` and the replicate bundles.
   - Read `share_time_at_k`. A low share means the client could not hold k = 16: a load-generator limit, not a server number (ADD §11.3, §11.6).
5. **`CAPACITY_REPLICATES_DISAGREE`** (replicates more than 5 % apart): estimate stops before DEADLINE-CAL and freeze refuses. Stop and report; the reviewer decides before DEV (AMD B2; ADD §11.3).
6. **`CHECK_PROBE_HARD_OVERLOAD`**, including `CHECK_PROBE_EXCEPTION: <type>`: no `estimate.json`; stop and report. `CHECK_PROBE_FAIL_RECORDED`: continue and log it (AMD B2 X1; ADD §11.3).
7. **`CLIENT_TIMEOUT_UNCONFIRMED`**: the campaign stops. Do not resume.
   - Report λ/μ̂(16), the admission trace and the timed-out request's timings.
   - Run `resolve-unconfirmed-stop` only after the reviewer has read them (ERR §1; ADD §11.6).
8. **`CLIENT_TIMEOUT_CONFIRMED_STOP`**: the run is PARTIAL, class B. L4 continues if the checks pass. The run is not rerun (D4 §2.3; RL L5).
9. **Local run failure** (warm-up timeout, warm-up request failed, attempt ceiling, engine not warm, drain failed): run the L4 quiescence checks, and continue if they pass.
   - **3 consecutive failures**: PARTIAL stop (`CONSECUTIVE_RUN_FAILURES`).
   - `POST_FAILURE_CHECKS_FAILED`: run `stop-owned`, then `resolve-unconfirmed-stop` (rc 0, a new `<n>.json`), before any `collect` (ADD §6, §8).
10. **Rerun (RL L5):** only `WARMUP_TIMEOUT`, once, at the end of the campaign, with the same seed. Never a run that failed after measurement started.
11. **Budget:** `BUDGET_CEILING_EXCEEDED` stops the stage.
    - Never restart a running stage over a cap.
    - An overrun found at the final check is kept, and the next authorization covers it (RL L8; ADD §2).
    - A rehearsal stopped by its cap is INCONCLUSIVE (ADD §9).
12. **Whole-rental stop at 60 USD spent, or at a balance ≤ 10 USD** (§7.3 rules 2 and 6): stop the running stage and go straight to C10–C12. Terminate only after `COPY_VERIFIED`.
13. **During collect:** no `rsync`, `tail -f` or `paper1ctl status` on the campaign directory from another session. A process that refers to the directory at the moment a run fails makes the quiescence checks fail (ADD §7).
14. **Not stops (reported after the run):**
    - `record_age_max_ms` above 30 000 ms (D4 §7);
    - an M4 FAIL on a run (DR4 §4: "fix before DEV");
    - a SAMPLER_PAIR INCONCLUSIVE (RT1 §3).
15. **Balance at Sign 4 below 19 h × rate** (§7.3 rule 5; revision 3): no C9; C10–C13.
16. **Pod restart or reboot during the rental** (third ruling of 2026-12-03, B3; outcome from C2 of the fourth ruling). After a host reboot every budgeted stage refuses with a fail-closed clock-session error (`clock session changed across restart … failing closed`), first seen as O-1 (`docs/evidence/pilot2-rev3-additions-2026-12-03/README.md`). It is correct behaviour; do not work around it. Action, for any restart or reboot: C11 (`c11-stop`, then `c11-incident` and `c11-incident-copy`), then export what exists (C10), copy and `verify-copy` (C12), terminate (C13). No new `init` on that rental without the reviewer.
    - **C2 outcome (executed once, 2026-12-03, `docs/evidence/pilot2-rule16-c2-2026-12-03/`):** on the kept B1 campaign after a Docker Desktop VM restart (host `btime` 1796311386 → 1796323764), the production budget watchdog opened on a copy refused with the clock-session error. `c11-stop`, `c11-incident`, `c11-incident-copy` (SHA equal), `c10` (export rc 0) and `c12` (`COPY_VERIFIED`) all returned rc 0. **Export works after a reboot**, so "export what exists" stands; the incident tar and the pre-collect snapshot are additional copies, not the path.
    - A container-only restart (`docker restart`) kept the host `btime` and boot id (observed), so the clock session does not change and, by the code (`_resolve_clock_session_id`: `linux_btime`), no stage would refuse; no budgeted stage was run after it. A RunPod pod restart that keeps the host would behave the same; the action above applies to it as well.

## 8. Day plan

Times are elapsed from pod creation (C1), on the central plan; slow figures are in brackets where they differ. The "Who" column uses three terms:
- **Sign**: the researcher signs or says "go" in person.
- **Present**: the researcher is at the keyboard.
- **Unattended**: the stage runs in `tmux` on the pod, and the researcher may sleep or be away.

**Real-pod rule (fourth ruling of 2026-12-03, C1).** On a real pod the balance, the sign phrases, the two Sign-3b statements and the Sign-4 go are typed by the researcher in person. No `expect`, pipe or other automation answers these prompts outside the dry-run guard. Claude Code may run the non-sign steps.

Checks during an unattended stage are read-only and never touch the campaign directory (stop rule 13). They read only:
- the elapsed time and the spend (rate × hours, §7.3);
- `tmux ls` on the pod;
- the stage's own log file under `/workspace/p2-logs/`, which is outside the campaign directory.

| # | Elapsed (central) | Step | Who | Boundary |
|---|---|---|---|---|
| 0 | before | C0: balance ≥ max(70 USD, 32 h × rate), typed in; stock read; the Mac's `release.json` = `ea14a2cf…`; the researcher confirms that the supervisor e-mail was sent (A5) | Present | **Sign 0: "tạo"** (the MCP create) |
| 1 | 0:00–0:05 | C1: pod created; start time, data center and price recorded | Present | — |
| 2 | 0:05–0:15 | C2–C3: SSH and host checks (`probe_vcpu` ≥ 16, RAM ≥ 64 GB, `nofile` hard ≥ 2 304, `cpu.max`) | Present | a failure → terminate (no paper1 data yet) |
| 3 | 0:15–1:00 | C4: weights, assets, receipt, sign helpers, tests bundle | **Unattended** (about 40 min) | — |
| 4 | 1:00–1:15 | C5: init, preflight | Present | read `preflight.json` |
| 5 | 1:15–1:35 | C4b: L1 a–e | Present | **Sign 1: L1 accepted (§1); qualify authorization signed** |
| 6 | 1:35–4:18 | C6: qualify (checkpoint 4 h 05 min after its start). **The KV line is read at the first vLLM start, about 1:35–1:45, with the researcher present** (revision 3) | Present for the KV line, then **Unattended** | KV < 104 000 tokens or no line: stop qualify and read (rule 2) |
| 7 | 4:18–4:25 | Read the qualify result | Present | **Sign 2: estimate authorization** |
| 8 | 4:25–6:58 (7:20) | C7: estimate | **Unattended** | — |
| 9 | 6:58–7:05 | Read `estimate.json`. Checks: collect ETA ≤ 39 200 s and ≤ 24.5 USD; **the 1.3 × check (elapsed ≤ 8:54)**; spend; balance typed | Present | **Sign 3: operator cost approval (56 000 s / 35 USD), human approvals, main authorization; freeze.** The two Sign-3b statements are typed by the researcher, true as typed; the script suggests no wording (A5) |
| 10 | 7:05–7:35 | C8R1–C8R7: rehearsal, export, Mac verify, report, go/no-go table; balance typed | Present (the Mac steps need the researcher's Mac) | **Sign 4: "go" for C9, only with balance ≥ 19 h × rate** (§7.3 rule 5) |
| 10b | 7:35–7:50 | Pre-collect snapshot (§4, A1): tar, copy to the Mac, SHA-256 on both sides | Present | SHA differs: copy again before C9 |
| 11 | 7:50–17:15 (18:15) | C9: collect | **Unattended** (overnight) | — |
| 12 | 17:15–17:55 (18:15–18:55) | C10–C13: stop-owned, export, copy, `verify-copy`, terminate | Present | **Terminate only after `COPY_VERIFIED`** |

- **Presence:** about 2 h at the keyboard before collect, in four blocks (0:00–0:15, 1:00–1:45, 4:18–4:25, 6:58–7:50), then 40 min at the end. Revision 3 adds about 25 min: the KV line at the start of qualify (about 10 min) and the snapshot (about 15 min, inferred; its real duration depends on the size of the campaign directory and the pod's upload speed, not measured).
- **Suggested start:** about 12:00–13:00 local time. Collect then starts at about 19:50–20:50 and ends at about 05:15–07:45 the next morning (central to slow). Export runs in the morning.
- **Latest points if the stages run slow:** Sign 3 must come no later than 8:54 elapsed (§7.3 rule 3). The 60 USD stop is 27.4 h after creation.

## 9. Before the rental: the rental-day sheet and its dry-run (D0–D3)

| Step | What | Where | Acceptance |
|---|---|---|---|
| D0 | The pilot-2 rental-day sheet as one script set: every command from C0 to C13, L1 a–e, the sign steps and the Mac-side steps. The pod and the dry-run execute the same text | Mac: `docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md` and its scripts | reviewed before the dry-run |
| D1 | Dry-run of every pod command, with its exact flags and paths, in the image-2k container against the T3 fake vLLM, as for T9 (`docs/evidence/t9-2k-dryrun-2026-11-30/`) | Mac, image 2k container | every step's rc as expected. M8 rule: any manual step is a finding |
| D2 | Mac-side steps on the dry-run export: `verify-copy`, report, diagnostics, `timing-prior` | Mac | rc 0; the negative checks rc 2 |
| D4 (revision 3) | The additions A1–A5 in the script set, each dry-run with its negative checks; the final-text reruns at HEAD (c4, c5; c8 prepare, sign-cost, sign, freeze on a copy of the scratch campaign; c5-retry with a forced first failure); the KV parser on a real rental-1 vLLM line (pass) and on the same line edited below 104 000 (stop); the watcher run once to its final line; one full `pytest --gate` at HEAD on the Mac | Mac, image 2k container | every rc as expected; the gate fails only the 15 baseline ids. Evidence in a new bundle |
| D5 (revision 3) | The Mac prompts (the typed phrases and the two statements) typed once by the researcher against the dry-run container. Nothing is signed with the researcher's name on scratch data | Mac | the researcher's report |
| D3 | The renting rule of 2026-11-30 (SHEET §16) | — | the researcher's "go" |

Cost: 0 USD. The dry-run report went to the reviewer with revision 2. Revision 3, the D4 reruns and the D5 typing session go to the reviewer next. The caps of §7.2 are signed after the reviewer has confirmed them (second ruling of 2026-12-03).

## 10. Rulings of 2026-12-03 and where they are applied

### 10.1 First ruling ("K1–K5 AND THE PILOT-2 RUN TABLE DRAFT")

| Ruling | Text (short) | Applied in |
|---|---|---|
| RUN TABLE | Option B; the 18-run list withdrawn | §5; "What changed" |
| 1 | Option B; 3B K16 not needed (the qualification replicates are closed-loop k = 16 runs) | §5 notes |
| 2 | No rental below 70 USD; 60 USD whole-rental stop watched by the researcher; 1.3 × plan check before the collect authorization; RunPod's zero-balance behaviour written down | §7.3; §8 |
| 3 | ADD §11.6 condition 3 dropped; the client ceiling through the harness path counts; both ceilings at 1 024 tokens ≥ 10 req/s; L1-d needs 0 late sends and lag p99 within M4; a p99 above 1 ms is reported | §1 |
| 4 | τ̂ at 0.75 from OPEN-DEV-LONG RHO075 | §5 run 21; §6 |
| 5 | Seeds as in the contract | §0.2 |
| 6 | E1-P05 margin of 1.45× accepted without a floor change, recorded as a known margin | §4 |
| 7 | Highest planned rate covered by the fixed 10 req/s | §1 |
| 8, 12 | Assumptions noted; pilot 2 measures them | §0.3, §3, §5 |
| 9 | Sampler pair kept | §5 run 23 |
| 10 | Guide current-values table updated to the signed AMD B3 values before the rental | GUIDE "Giá trị hiện hành" (2026-12-03) |
| 11 | Collect 56 000 s / 35 USD; qualify 19 800 s; estimate 21 600 s / 14 USD; the others as in revision 1 §7.2 | §7.2 |

### 10.2 Second ruling ("PILOT-2 REVISION 2, RENTAL-DAY SHEET AND DRY-RUN")

| Item | Text (short) | Applied in |
|---|---|---|
| KV line | Read at the first vLLM start of qualify, researcher present; below 104 000 tokens → stop qualify and ask | §7.4 rule 2; §8 row 6 |
| L1-d | Runs with the t3-venv; ADD §11.6 (d) corrected | ADD §11.6 (d) (2026-12-03); §1 |
| Commands | On the day the script set is the only source of commands; the guide is reference text | §9 D0; GUIDE header |
| Qualify USD | 19 800 ÷ 3 600 × rate, rounded up to 0.1 USD | §7.2 (open point 1 closed) |
| 1.3 × check | Made once, at C8 | §7.3 rule 3 (open point 2 closed) |
| Rule 13 | Overrides the guide's "copy `raw/` during collect" | §7.4 rule 13 (open point 3 closed) |
| A1 | Pre-collect snapshot between Sign 4 and C9 | §4; §8 row 10b |
| A2 | Balance typed by the researcher: C0 ≥ max(70, 32 h × rate); Sign 4 ≥ 19 h × rate; ≤ 10 USD at any read is the whole-rental stop | §7.3 rules 1, 5, 6; §7.4 rules 12, 15; §8 |
| A3 | KV parser tested on a real rental-1 line; no line → STOP-AND-READ; watcher run to its final line once | §7.4 rule 2; §9 D4 |
| A4 | Final-text reruns at HEAD; the researcher types the Mac prompts once on the container | §9 D4, D5 |
| A5 | C0 keeps "supervisor e-mail sent" as a condition the researcher confirms; the Sign-3b statement must be true as typed; no suggested wording | §8 rows 0 and 9 |
| ALSO | One full `--gate` at HEAD; keep the dry-run container and scratch until A4 is done | §9 D4 |

### 10.3 Third ruling ("PILOT-2 REVISION 3 AND A1–A5")

| Item | Text (short) | Applied in |
|---|---|---|
| B1 | Final-text tail run at HEAD: c8r1–c8r9, sign4, c8s-snapshot, c9-check, c9-run, status during C9, c10, c12, post, c13 | §9 D4 |
| B2 | Outside the dry-run guard `P2_BALANCE` and `P2_SUPERVISOR_CONFIRM` are refused; on a pod both are typed | sheet §3; `p2-mac.sh` |
| B3 | Stop rule 16: pod restart or reboot → C11, export, copy, verify, terminate; no new init without the reviewer | §7.4 rule 16; sheet §4 |
| B4 | The researcher's typing session (D5) is not run at the same time as B1 | §9 D5 |

### 10.4 Fourth ruling ("PILOT-2 — reviewer ruling, 2026-12-03 (fourth)")

| Item | Text (short) | Applied in |
|---|---|---|
| C1 | On a real pod the balance, sign phrases, Sign-3b statements and Sign-4 go are typed by the researcher in person; no automation outside the dry-run guard | §8 (real-pod rule); sheet §1 |
| C2 | Rule 16's action executed once on the kept B1 campaign after a container restart; rule 16 carries the outcome | §7.4 rule 16 |

## 11. Open points for the reviewer (new in revision 2)

Revision 3: points 1–3 are ruled (§10.2). Point 4 stands as information. Point 5 stands, with one addition: the snapshot's duration (§8 row 10b).

1. **USD cap for qualify.** Ruling 11 gives qualify 19 800 s without a USD value.
   - This revision proposes 12.1 USD: the cost of 19 800 s at 2.19 USD/h, rounded up. At that rate the time cap then binds before the USD cap.
   - At C1 the real rate sets the USD value as 19 800 ÷ 3 600 × rate, rounded up to 0.1 USD. If the rate is above 2.19, the USD value rises with it.
   - Confirm this rule, or give a fixed USD value.
2. **Where the 1.3 × check is made.** Ruling 2 says "before collect is authorized".
   - The authorization is signed at C8, before freeze, so this revision checks at Sign 3 (C8).
   - The rehearsal then adds about 30 min before C9 starts collect.
   - Confirm that no second check at C9 is wanted.
3. **Conflict in GUIDE: copying `raw/` during collect.**
   - The guide's header still says that `raw/` is copied to the Mac during collect.
   - Stop rule 13 (ADD §7) forbids any process on the campaign directory during collect.
   - The rental-day sheet follows rule 13: no copy until C10. The guide line is marked as superseded.
4. **The C4 weights download** runs unattended for about 40 min on a running A100, about 1.5 USD. This is the same as on rental 1. It is listed only because it is billable time that no stage authorization covers.
5. **Not verified:**
   - every duration (planning numbers, §0.3);
   - the share of time at c = 16 on a real engine;
   - the A100 price on the day;
   - RunPod's zero-balance behaviour, which comes from its documentation and was not observed.

## Sign-off

| Role | Name | Date | Choice |
|---|---|---|---|
| Reviewer | reviewer ruling "PILOT-2 — reviewer ruling, 2026-12-03 (fourth)", relayed by the researcher | 2026-12-03 | Confirmed for signature: revision 3 with C1 and rule 16 carrying the C2 outcome |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-03 | Signed in chat ("3 kí"): revision 3 and its caps (§7.2) |
