# Paper 1 pre-authorization of 2026-12-15: the main rental (caps, continue/stop rules, balance, pre-authorized decisions, deviations, rental-day sheet)

- **Status:** DRAFT, for the reviewer; not signed.
- **Plan task:** P1 of the post-signature batch plan (`docs/plans/2026-12-07-paper1-post-signature-batch-plan.md` on the code branch `feature/paper1-main-campaign-code`, `:138-144`, ruling 4c). It goes to the reviewer, then to the researcher's signature, **before any pod**. Its appendix is the rental-day sheet (§10), as the reviewer asked (plan `:204`, Q19 answer).
- **What a signature would authorize:** the caps of §3 as the authorization ceilings of the main rental, the continue/stop rules of §4, the balance rule and top-up schedule of §5, and the pre-authorized decisions of §6 for the operator session (Claude Code). It authorizes **no** spend by itself: pod creation still needs the researcher's "go" in chat with the price of the day (§10 step R1), and every top-up is the researcher's own console action (appended note of the sample-size record, `:996-1001`).
- **What it does not change:** no estimator, split, threshold, seed, run table, source digest or signed record. Where this draft would change a signed figure (caps under L6/L8.1, the balance floor), it does not: it lists the choice in §9 for the researcher.
- **Category:** B for the caps and the pre-delegation (they fix when a stage or campaign stops); the rest restates signed rules.
- **Figures:** every number below is quoted from a source with file and line, or is arithmetic on such numbers and marked **derived**. Where no source has a figure, the text says **TO BE MEASURED** and names where it will come from. Cost-model figures are not measurements (they come from `cost_model.closed_run` and the pilot-2 run table at 2.19 USD/h; server start and preflight are not priced, plan `:290`). Mac/fake-engine times (R2) are engineering evidence only (CLAUDE.md guardrail 8).

## 1. Sources (read only; none edited)

Records branch `feature/paper1-v4-run-limits` at `1393ba6` (paths under `research/paper1-stochastic-service-queueing/`; SHA-256 prefix in brackets):

| Short name | File |
|---|---|
| sample-size record (SIGNED, rev. 4) | `docs/decisions/2026-12-04-paper1-main-sample-size-draft.md` [3933d6e7] |
| R1 = record 1 (SIGNED) | `docs/decisions/2026-12-07-paper1-pre-release-campaign-amendment.md` [f9776d5b] |
| R2 = record 2 (SIGNED) | `docs/decisions/2026-12-07-paper1-pre-dev-analysis-amendment.md` [967c29f5] |
| run-limits record (SIGNED, L1–L9) | `docs/decisions/2026-11-25-paper1-v4-run-limits-and-continue-rule.md` [787aa5f1] |
| unconfirmed-stop note (SIGNED, U1–U7) | `docs/decisions/2026-11-21-paper1-v4-unconfirmed-stop-resolution-note.md` [2eefff80] |
| clarification note (SIGNED) | `docs/decisions/2026-12-08-paper1-post-signature-clarification-note.md` [9698a923] |
| FEWER record, G2 addendum, addendum 2 (SIGNED) | `docs/decisions/2026-12-09-paper1-fewer-selection-runs-record.md` [6a6fff75], `…-g2-addendum.md` [64861ca1], `docs/decisions/2026-12-14-paper1-fewer-selection-runs-addendum-2.md` [39d9d056] |
| WP5 gate-readings note (SIGNED) | `docs/decisions/2026-12-11-paper1-wp5-gate-readings-note.md` [08a54709] |
| Gap 1/6B record (SIGNED) | `docs/decisions/2026-11-09-paper1-gap1-gap6b-methodology-amendment.md` [39309d34] |

Code branch `feature/paper1-main-campaign-code` at `3d6b8de` (G1 release cut, descriptor `7038d171…`):

| Short name | File |
|---|---|
| plan | `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md` [255c64f1] |
| operator sections ("sheet A–F") | `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md` [81c03077] (DRAFT appendix of P1) |
| pilot operator guide | `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md` [2858d262] (steps C0–C13) |
| main-rental scripts | `docs/plans/2026-12-05-paper1-main-rental-scripts/` (`mr-mac.sh`, `mr_checks.py`, `mr-lib.sh`, `mr-error.sh`) |
| R2 run 4 and its Mac rerun | `docs/evidence/three-campaign-rehearsal-2026-12-15/`, `docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun/` |

## 2. Lapsed items, stated (plan `:144`)

1. The G5 extra-seed collection (about 6.3 h, cap 8.2 h; sample-size `:847`) **lapsed** (R2 §1 item 6, `:26`). Seeds 127, 131, 137 are now the replacement seeds (clarification note line 1, `:17-24`).
2. The pod wait of at most 2 h after S6 for a G5 outcome (sample-size `:846`) **lapsed** (R2 `:26`). G5 is a reported diagnostic (R2 `:15`).
3. PB2 (per-chunk token timing) is **dropped** from this campaign (clarification note line 4, `:32-34`).

## 3. Caps and expected cost

### 3.1 Signed stage caps (sample-size §6A.6, `:316-327`; they stay, `:330`)

| Stage | Cap h | Cap USD | Line |
|---|---|---|---|
| setup C1–C5 | 2.5 | 5.5 | `:318` |
| qualify | 5.2 | 11.4 | `:319` |
| estimate | 5.3 | 11.6 | `:320` |
| rehearsal (code) | 4.33 | 9.5 | `:321` |
| DEV collect (7B and 3B) | 56.7 | 124.2 | `:322` |
| DEV export and pre-FINAL gate | 2.0 | 4.4 | `:323` |
| top-ups (qualify included, clarification note line 7, `:47`) | 6.0 | 13.1 | `:324` |
| FINAL collect | 89.6 | 196.2 | `:325` |
| export reserve | 3.0 | 6.6 | `:326` |
| **whole rental** | **174.6** | **≈ 382** | `:327` |

### 3.2 Expected time and cost

| Part | Expected h | USD (2.19/h) | Source |
|---|---|---|---|
| setup, qualify, estimate, rehearsal (pilot-2 actuals) | 6.2 | | sample-size `:307` |
| + one CAP-QUAL replicate per model at estimate | 0.60 | 1.32 | R1 §8 `:136` |
| DEV collect, 7B and 3B | 43.6 + 6.58 = **50.2** | ≈ 110 | R1 §8 `:141` |
| — of which DEV (7B) campaign | **37.33** (derived: E1 2.17 + K01 7.18 + K02–K12 10.55 + K16 4.78 + OPEN-DEV 10.45, sample-size `:871`, + RHO020 2.20, R1 `:131`) | 81.8 (derived) | |
| — of which DEV-3B campaign | **12.82** (derived: CL-3B 7.72 + OPEN-DEV-3B 0.72, `:871`, + 2.03 + 1.34 + 0.64 + 0.37, R1 `:132-135`) | 28.1 (derived) | |
| DEV export and copy, pre-FINAL gate (pod idle) | 0.5 | | sample-size `:309` |
| FINAL qualify: A/B/C once + two k = 16 repeats per model | **3.92** (1.20 in R1 §8 `:137` + 2.72) | 8.58 | clarification note line 6 `:42`; plan `:221`, `:239` |
| FINAL collect (E3 58.4, E5 5.9, E6 3.4, S6 1.2) | 68.9 | | sample-size `:311` |
| FINAL export, copy, verify, terminate | 1.0 | | sample-size `:312` |
| **Whole rental, signed basis** | **≈ 128.6** | **≈ 282** | R1 §8 `:144` |
| **Whole rental with FINAL qualify at 3.92 h** | **≈ 131.3** (derived: 128.6 + 2.72) | **≈ 287.6** (derived) | |

Not in the expected total (contingent):

| Contingent stage | Figure (cost model, not measured) | Source |
|---|---|---|
| top-up qualify, 7B only / 3B only / both models | 3.46 h / 3.18 h / 3.92 h, plus the topped-up runs (not priced: depends on the cells the gate names) | plan `:221`; sheet B.4 `:133` |
| replacement qualify (7B, always full self-qualification, Q38) | 3.46 h / 7.57 USD | plan `:299` |
| one replacement run, RHO040 / RHO075 / RHO092 (n = 2 000) | 1.06 h / 2.31 USD; 0.57 h / 1.24 USD; 0.47 h / 1.02 USD | plan `:299` |
| worst case, three RHO040 replacements | 6.63 h / 14.52 USD | plan `:299` (replaces R1 §6.1 (a) "≤ about 1 h", `:115`) |
| host change: E0 + CAP-CAL requalification | about 5 h, about 11 USD | sample-size `:550` |
| waiting for the researcher at a stop-and-ask point (pod idle) | 2.19 USD per hour of wait; not in any source total | derived from the rate |

### 3.3 Caps against run-limits L6 and L8.1 (plan Q11 `:161`, Q12 `:162`; clarification note line 5 `:35-37`)

The signed clarification note line 5 says that P1 sets caps such that every campaign's cost approval and stage caps satisfy **L6** (`freeze` refuses when the expected total exceeds 70 % of the authorization; run-limits `:123`; code `FEASIBILITY_MAX_SHARE = 0.70`, `src/paper1/nvidia_feasibility.py:289`) and **L8.1** (each stage cap at least 1.5 × its worst-case expected time and cost; run-limits `:137`), and that FINAL's qualify stage has its own cap line.

The signed §6A.6 caps do not meet these rules everywhere. Derived check, taking the cost-model expected figure as the basis (no source gives a "worst-case expected" figure; see §9 item 6):

| Stage | Expected h | Signed cap h | Cap / expected | Minimum under L8.1 (1.5 ×) | Minimum under L6 (expected / 0.70) | Met? |
|---|---|---|---|---|---|---|
| setup | 0.6 (`:882`) | 2.5 | 4.2 | 0.9 | 0.86 | yes |
| qualify (DEV, DEV-3B) | 2.6 (`:883`) | 5.2 | 2.0 | 3.9 | 3.7 | yes |
| estimate | 3.25 (R1 `:142`) | 5.3 | 1.63 | 4.9 | 4.6 | yes |
| rehearsal | 0.35 (`:885`) | 4.33 | 12.4 | 0.5 | 0.5 | yes |
| DEV collect (7B + 3B) | 50.2 | 56.7 | **1.13** (R1 `:141`) | **75.3** | **71.7** | **no** |
| — DEV (7B) campaign alone | 37.33 (derived) | (shared) | | 56.0 | 53.3 | — |
| — DEV-3B campaign alone | 12.82 (derived) | (shared) | | 19.2 | 18.3 | — |
| DEV export, gate | 0.5 | 2.0 | 4.0 | 0.75 | 0.71 | yes |
| top-ups (qualify incl.) | ≥ 3.92 + runs | 6.0 | ≤ 1.53 before any run | ≥ 5.9 + 1.5 × runs | | **no once any run is added** |
| FINAL qualify | 3.92 | **none** (Q12) | — | 5.9 | 5.6 | **no cap line** |
| FINAL collect | 68.9 | 89.6 | 1.30 | **103.4** | **98.4** | **no** |
| export reserve | 1.0 | 3.0 | 3.0 | 1.5 | 1.4 | yes |
| **whole rental** | **131.3** (derived) | **174.6** | **1.33** | **197.0** | **187.6** | **no** |

Two facts the reviewer should weigh:
- **What L6 actually compares.** `freeze` computes the expected total from the estimator's ETA upper bound plus the per-run warm-up and drain times (`nvidia_feasibility.build_feasibility_report`, `:330-392`), not from the cost model. The sample-size record says the estimator's ETA understates closed-loop and sequential runs about 7.8 × and ignores warm-up (`:897`). So an L6 pass at freeze does **not** show that the cost-model expected fits the approval; it is a weaker check than the table above. The ETA value is **TO BE MEASURED** at the DEV, DEV-3B and FINAL `estimate`/`freeze` steps on the pod (`feasibility-report` written by `freeze`).
- **Which authorization a campaign's `cost-approval.json` carries** (Q11) is not fixed by any source. It is open decision §9 item 5.

### 3.4 TO BE MEASURED (no source figure exists)

1. **S11 at the full reference design** (Plan D Task 16). Not timed; the planning run took about 20 min per part, 4 parts (plan `:356`); to be timed once on the Mac for P1 (plan `:374`). Comes from Task 16, after the image build and T9 (order G1 → image → T9 → Task 16 → rental, plan `:374`). Mac time, not GPU cost, but it sets the earliest rental date.
2. **Gap 1/6B TRAIN-only report, §1.4 TOST at B = 2 000, on the main DEV rows.** Projection 8–11 h with `--workers 8`, not measured (sheet E.3 `:278`; plan `:402`). Measured only on tiny data (1 253 s, R2 run 4 README `:33`) and on pilot-2 rows at B = 10/40 (plan `:402`). Comes from the real run on the Mac during FINAL collection. If FINAL is shorter, `evaluate` waits (plan `:402`).
3. **Server start and preflight time per campaign** (not priced by the cost model, plan `:290`). Comes from the DEV, DEV-3B and FINAL ledgers on the main rental.
4. **Top-up run time for the cells the pre-FINAL gate names.** Not priced; comes from the cost model once the selection file exists (sheet B.2 `:97-105`), before the top-up stage is authorized.
5. **The estimator ETA and the L6 feasibility share** per campaign (§3.3); from each `freeze` on the pod.
6. **The Runpod balance before the rental and the A100 SXM price of the day.** The §6C plan assumed about 26.5 USD before the rental (`:530`) and 2.19 USD/h; both are read on the day (C0/C1, §10).
7. **Mac-side `wp5-attest` G3/G6 and `fit-dev` times at main size.** Measured only on the synthetic W3 world tree (62 s, 64 s, 230 s; sheet E.3 `:271-279`); the main DEV has more rows (`:267`).
8. **Image digest, T9 result and analysis code hash** of the main-rental image (sample-size 6D.11 item 12, `:806`). Recorded after the build and T9; §10 step R1 names the template only after that.

## 4. Continue / stop rules (restated; signed sources)

| # | Event | Rule | Who decides | Source |
|---|---|---|---|---|
| 4.1 | capacity replicates differ, d > 0.05 (`CAPACITY_REPLICATES_DISAGREE`), at the DEV opening or at FINAL start | the report stops before DEADLINE-CAL (DEV) or that model's FINAL block is not collected (FINAL); reported | DEV: researcher (stop and ask); FINAL: rule (go on with the other model, sheet C `:159`) | R1 §2 `:18`; sheet C `:159` |
| 4.2 | d > 0.03 | the next qualification size is 3 200 instead of 1 600 | rule (code) | R1 §2 `:18` |
| 4.3 | FINAL-start / DEV-opening capacity ratio outside 1 ± 0.05 | stop before that model's FINAL block; report; go on with the other model | rule | R1 §9 item 4 `:158`; sheet C `:159` |
| 4.4 | top-up or replacement start ratio outside 1 ± 0.05 | that model's top-up / the replacement is not collected; the gate stays failed / the run stays lost; reported | rule | clarification note line 7 `:45`; sheet A.4 `:70`, B.4 `:131` |
| 4.5 | unsealed admission receipt at the first server stop at qualify | the campaign stops before DEV | researcher | sample-size 6D.12 item 3 `:841` |
| 4.6 | a run fails with a class B or C reason (warm-up timeout, warm-up request failed, attempt ceiling, engine not warm / unmeasurable, drain failed) | the harness runs the L4 checks itself; all pass → continue with the next run; any fails → campaign PARTIAL | rule (code); a PARTIAL stop → researcher | run-limits L4 `:89-101` |
| 4.7 | 3 consecutive failed runs | campaign PARTIAL (circuit breaker) | researcher | run-limits `:101` |
| 4.8 | budget exhaustion, signal, client disconnect, fingerprint change, failed server start | stop at once | researcher | run-limits `:100` |
| 4.9 | a run failed **before** measurement with `WARMUP_TIMEOUT` | rerun once at the end of the same campaign, same seed (L5). The code reruns automatically **only** `WARMUP_TIMEOUT` (`nvidia_campaign.py:284-285`, `RERUN_AUTOMATIC_REASONS`, `MAX_ATTEMPTS = 2`); a drain failure or any other reason is **never** rerun, although L5 would permit it. Corrected 2026-12-15 (reviewer round 19 A) | rule (code) | run-limits L5 `:107-113` |
| 4.10 | a run failed **after** measurement started | never rerun; reported FAILED/PARTIAL | rule | run-limits `:112` |
| 4.11 | a measured request reaches 300 s | the campaign stops with an **unconfirmed stop**; ledger PARTIAL `BUDGET_CEILING_EXCEEDED` + `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`; this is **not** budget exhaustion (watchdog and client timeout both 300 s; the watchdog fires first) | procedure §6 items 6.3–6.4 | plan item 50 (c)(1) `:371`; FEWER addendum 2 `:5` |
| 4.12 | a lost run, by split | SELECTION: replaced only when `CLIENT_TIMEOUT_CONFIRMED_STOP` (record 1 §6.1 (a)); else FEWER_SELECTION_RUNS (addendum 2 `:9-11`); TRAIN: top-up seed 113; FINAL: never replaced, flagged and reported | rule | R1 §6.1 `:115-117`; plan item 50 (b) `:371` |
| 4.13 | a stage over its cap only at its final check | it keeps its result; the overrun is recorded; the next stage's authorization must cover it | researcher (next authorization) | run-limits L8.3 `:139` |
| 4.14 | a stage cut by its cap mid-way | nothing resumes without a new authorization; a new authorization is a new signature | researcher | unconfirmed-stop note U7 `:125-126`; run-limits L8.1 `:137` ("never stopped and restarted over a cap") |
| 4.15 | host change (pod lost) | a new host may continue after requalification within 5 % of the DEV λ̂_cap; verdicts at 0.85 and 0.92 from runs after the change are **marked** and fall under S7; to be avoided | researcher (it needs a new pod, a billable create) | sample-size 6D.9 `:757-760`; §6A.5 `:297` |
| 4.16 | FINAL progress | every 3 h one line from the spool listing only (unit count, elapsed time, balance); during FINAL no vLLM log, drain-evidence file or bundle content is opened | rule | sample-size 6D.12 item 5 `:851-852` |
| 4.17 | spool | pull about every 2 h (`rsync --bwlimit`, `nice`), each pull logged; **no unit pulled for 12 h of collection → floor action** | rule | 6D.12 item 1 `:821-830`; `mr_checks.py:26` |
| 4.18 | `MU_HAT_USED_HAS_NULL` at the 7B `fit-dev` | stop before FINAL `init-campaign` and ask | researcher | plan Q33 (f) `:255`, `:260`, `:308`; sheet C.1 `:164-174` |
| 4.19 | admission evidence defects after a campaign's export | `stop-owned`, export once more to a new destination, check again; still defects → stop and ask before the pod is returned | rule, then researcher | plan item 54 `:399`; sheet E.1 item 6 `:229-244` |
| 4.20 | Gap 1/6B §1.5 match rate below 0.95 (`STOP_AND_ASK_BEFORE_FREEZE`) | ask before `freeze` | researcher | plan round 13 `:384`; sheet E.2 `:261` |
| 4.21 | any `wp5-contract` refusal; a μ̂ check at freeze that disagrees with fit-dev | stop and report; nothing edited by hand | researcher | sheet C.2 `:189`, C.3 `:199` |
| 4.22 | `QUALIFY_NOT_AFTER_LATEST_RESTART` at a FINAL, top-up or replacement collect | run that model's `qualify --model` again, then collect, nothing in between | rule | sheet C `:158`, A.4 `:71`, B.4 `:132` |

## 5. Balance and top-up schedule

### 5.1 Signed rule (unchanged by this draft)

| Item | Value | Source |
|---|---|---|
| at pod creation | ≥ 79 USD | §6C `:526`; `mr_checks.py:21` |
| level not to fall below during the rental | 53 USD; reads every 3 h | §6C `:527` |
| alert | first read below about 60 USD | 6D.9 `:754` (from §6C point 3, `:548`) |
| floor action | first read at or below about 33 USD: stop at the end of the current run, export, copy | 6D.9 `:755` |
| floor | 26 USD | §6C `:528` |
| missed read | if the gap since the last read exceeds 3 h, the next read applies the floor action at **26 + 2.19 × (hours since the last read) USD** | 6D.9 `:781`; 6D.12 item 2 `:836` |
| auto-pay | not enabled (researcher, 2026-12-05); top-ups by hand at the §6C clock times; last top-up 53 USD (option A) | appended note `:996-1001`; 6D.12 item 2 `:833` |
| second channel | Runpod low-balance e-mail at 53 USD (researcher's console action) | appended note `:1001`; 6D.9 `:764`, `:779` |
| Mac awake | `caffeinate -ims` plus the app's keep-awake, on mains power; reads are made by the operator session only | 6D.9 `:776-780` |
| why it matters | at 0 USD all running pods stop, and a pod without a network volume is **terminated with its data unrecoverable**; the main pod has no network volume | §6C point 2 `:547` |

### 5.2 The 120 h table no longer covers the expected rental

The §6C table assumed about 120 h (`:530`): top-ups of 53 USD before creation and at about 12, 36, 60 h, and the last at about 84 h (`:534-538`). The expected rental is now 128.6 h (R1 §8) or 131.3 h with FINAL qualify at 3.92 h (§3.2, derived). The plan already notes (`:141`, inferred there): after the 84 h top-up the balance is about 105.5 USD and crosses 60 USD near 105 h and 33 USD near 117 h, i.e. the floor action would stop the campaign about 12–14 h before its expected end.

**Proposed baseline (derived; keeps every signed level):** continue the 24-hourly 53 USD pattern while the pod runs — before creation, then at about 12, 36, 60, 84 and **108 h** (one added), and at 132 h if the rental runs longer. With the §6C arithmetic (each 24 h step costs 52.6 USD, `:541`) the balance after the 108 h top-up is about 105.5 USD; at 131.3 h it is about 105.5 − 2.19 × 23.3 ≈ 54.5 USD, so the 60 USD alert fires near 128.8 h and the 33 USD floor action is not reached before the expected end. Leftover credit then is about 54 USD instead of the 26–33 USD option A expected (6D.12 `:835`); it is kept for the next rental and cannot be withdrawn (`:835`). Total top-ups six × 53 = 318 USD against a starting balance that is **TO BE MEASURED** (§3.4 item 6).

### 5.3 Milestone top-ups (options for the researcher; not decided)

All derived from §3.2; each keeps the signed levels of §5.1:

- **M1 — before DEV collect** (at about 6.8 h): top up so that the balance covers DEV collect (50.2 h ≈ 110 USD, R1 `:141`) plus the 33 USD floor-action level: about **143 USD** at DEV collect start.
- **M2 — before FINAL** (at about 57.5 h): FINAL qualify + collect + export = 3.92 + 68.9 + 1.0 = 73.8 h ≈ 161.7 USD, plus 33: about **195 USD** at FINAL start.
- With M1/M2 the 3-hourly reads stay (they catch overruns and missed top-ups, 6D.9 `:766`); the clock-time top-ups in between become unnecessary unless a phase overruns.
- Trade-off: fewer moments where a missed top-up matters, against more non-refundable credit exposed if the rental ends early.

## 6. Pre-authorized decisions (operator session; each takes effect only with the researcher's signature of this record)

1. **Continue after a failed run** when the harness's own L4 checks pass (no re-ask). Source: run-limits L4 `:89-99`.
2. **Rerun once a run that failed before measurement with `WARMUP_TIMEOUT`**, at the end of the same campaign, by the L5 rule only; the code does this automatically and reruns no other reason (drain failures included; `nvidia_campaign.py:284-285`). Source: run-limits L5 `:107-113`. Corrected 2026-12-15 (reviewer round 19 A).
3. **Unconfirmed stop, self-resolve once per campaign.** The operator session may run `stop-owned` → `resolve-unconfirmed-stop` → resume with the campaign's own collect command without asking, when every U2 check passes (no launcher lock or stop fence, no process referencing the campaign, no GPU compute process, the vLLM port closed, the ledger carries the flag; U2 `:51-71`) and the campaign has **no** resolution record yet. Sources: plan round 12 `:378` (line accepted with an immediate notice), correction `:380`, round 13 `:384`; sheet F `:289-303`.
4. **"Once per campaign" is enforced by counting records**, not by `ALREADY_RESOLVED`: before resolving, count the campaign's resolution records (`manifest/unconfirmed-stop-resolutions/*.json` and `manifest/unconfirmed-stop-resolution.json`); 0 → proceed under item 3; ≥ 1 → stop and wait for the researcher. Source: plan item 53 (1) `:398`; sheet F `:291-298`.
5. **Immediate notice.** Every unconfirmed stop and every self-resolve is reported to the researcher in chat at once, with the stop reason, the run id and the resolution record's SHA-256. Source: plan round 12 `:378`.
6. **Stop and wait for the researcher** (no self-resolve) when: the resolve refuses; the stop reason is not `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`; a second unconfirmed stop occurs in the same campaign (a new stop under L9, the data collected stay; plan `:380`, `:384`); and — **pending §9 item 1** — the cut run is a FINAL run. Sources: draft D6 lines accepted in round 12 `:378`; L9 `:144`; sheet F `:297-298`.
7. **Lost runs follow the rule, never operator choice:** an unconfirmed-stop loss is not replaced (FEWER_SELECTION_RUNS for SELECTION, addendum 2 `:9-11`; top-up for TRAIN; FINAL never). Source: plan item 50 (b) `:371`; R1 §6.1 `:115-117`.
8. **Replacement campaign** (sheet A) if a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss ever occurs: lost runs ordered by DEV's run table, seeds 127 → 131 → 137, full self-qualification. Expected never to run with this harness (§7 item 1). Sources: R1 §6.1 (a) `:115`; plan Q35 `:283`, Q38 `:299`; sheet A `:19-87`.
9. **Top-up campaign** (sheet B) when the pre-FINAL coverage gate names a failed cell: one round, seed 113, at most one extra seed per gate and cell; selection file with exactly the named cells; self-qualifies per model; within the top-up cap (see §9 item 7). Sources: R1 §6.1 (b) `:116`; clarification note lines 2, 7 `:25-27`, `:43-47`; sheet B `:89-133`.
10. **Per-model FINAL blocks without the researcher present:** qualify `--model` then collect `--model`, 7B then 3B; a stopped model's block is skipped and the other model goes on; no retry of the stopped one. Source: plan Q19 answer `:204`; R1 §9 items 4–5 `:158-159`; sheet C `:135-162`.
11. **Re-qualify after a restart** (`QUALIFY_NOT_AFTER_LATEST_RESTART`): run that model's `qualify --model` again, then collect. Source: sheet C `:158`.
12. **Admission defects:** one `stop-owned` + re-export to a new destination per campaign, then the check again. Source: plan item 54 (1) `:399`; sheet E.1 item 6 `:236`.
13. **Floor action** at the first read at or below about 33 USD, or under the missed-read formula, or after 12 h without a pulled spool unit: write `STOP_AFTER_RUN` (token line + reason), let the current run end, `stop-owned`, export, copy, verify. Sources: 6D.9 `:755`, `:781`; 6D.12 item 1 a `:821`; `mr-mac.sh` `floor_action`.
14. **Gap 1/6B TRAIN-only report** started in the background on the Mac as soon as the 7B TRAIN set is final; `freeze` does not wait; `evaluate` runs only after the report exists. Source: plan item 51 (2)–(3) `:396`; sheet E.1 item 5 `:221-227`, E.4 `:283`.
15. **G5 is a diagnostic:** no extra collection and no pod wait for a G5 outcome (§2). Source: R2 `:15`, `:26`.

## 7. Deviations (each one line; the researcher's signature of P1 confirms them)

1. **The record 1 §6.1 (a) replacement rule cannot trigger with this harness**: its only replaceable reason, `CLIENT_TIMEOUT_CONFIRMED_STOP`, is not reachable because the 300 s request watchdog fires before the 300 s client read timeout; the replacement code stays, unused. Source: plan item 50 (c)(2) `:371`.
2. **First deviation from the signed G2 addendum §5** (`:37-45`): "through FROZEN_WP5" is shown by the world ELIGIBLE run (`run_world(wp5="gates")`), not by R2 on T3 data. Source: plan Q47 (3) `:338`; R2 run 4 README `:119`.
3. **Second deviation from the signed G2 addendum §5**: the replacement path is shown only by two installed-layout probes (`name-replacement` NAMED RHO040 seed 47 → 127; `replacement_plan` with `PAPER1_RELEASE_ROOT`) and unit tests. Source: plan item 50 (c)(3) `:371`; plan `:364` (R2 run 2 probes); R2 run 4 README `:120`.
4. **Replacement price**: record 1 §6.1 (a)'s "≤ about 1 h" (`:115`) and R1 §8's "≤ about 1 h each, at most three" (`:146`) are replaced by the cost-model figures of §3.2 (3.46 h qualify; 0.47–1.06 h per run; worst case 6.63 h). Source: plan Q38 `:299`.
5. **FINAL qualification time**: R1 §8's 1.20 h (`:137`, `:161`) becomes 3.92 h (A/B/C once + repeats). Source: clarification note line 6 `:42`.
6. **Gap 1/6B §1.5 cap-invariance check is NOT_APPLICABLE in v4**: no prompt runs under two caps at concurrency 1 (the only concurrency-1 NATURAL_EOS TRAIN cell is CL-MIX1 K01 at cap 1024), so the report prints `NOT_APPLICABLE`, `n_pairs` 0, never PASS; the signed check (Gap 1/6B §1.5 `:125-131`, threshold 0.95 `:278`) is not evaluated. Source: plan round 13 `:384`, progress `:388`; sheet E.2 `:261`.
7. **6B-2 NOT_COMPUTABLE (conditional)**: if the v4 raw evidence lacks `mean_itl_ms`, 6B-2 prints NOT_COMPUTABLE and this line applies. Expected computable (pilot 2: 19 030 / 19 030 observations carry it; R2 run 4: COMPUTED, 0 anomalies / 550 observations). Sources: plan round 13 `:384`, `:388`; R2 run 4 README `:33`.
8. **§6C top-up table**: written for about 120 h (`:530`); this draft adds a 108 h top-up (§5.2). Source: plan `:141`, `:177`.
9. **Stage caps vs L6/L8.1**: the signed §6A.6 caps fail L8.1 and L6 for DEV collect, FINAL collect, the top-ups and the whole rental (§3.3); whichever way §9 items 5–8 are decided, either the caps or the rule is departed from, and the record must say which. Source: clarification note line 5 `:35-37`; plan Q11 `:161`.
10. **Mac stand-in for the GPU-process probe**: R2's `resolve-unconfirmed-stop` ran with a faked "no GPU compute process" answer on the Mac (process scan and port checks real). Source: plan item 58 `:419`; R2 run 4 README `:48-57`.

## 8. Residual risks

1. **The ELIGIBLE branch on pod data first runs on the real DEV.** No rehearsal reached FROZEN_WP5 → freeze → evaluate on pod-format data (the world tree did, §7 item 2). A defect in `wp5-contract` or `freeze` surfaces after the pod is returned but before FINAL is opened, and is fixable as Category A. Source: plan Q47 (4) `:338`.
2. **The GPU-process check of the resolve procedure (U2 item 3) first runs for real on the main rental's A100**, and only if an unconfirmed stop happens. It ran on an A100 once before, in rental 1 (2026-11-24, image 2h, the earlier one-record version: `docs/evidence/stage-c-collect-2026-11-24/README.md:21`, `c11-resume-checks-c9c-1.json` `no_gpu_compute_process: true`). The current code was exercised only with the Mac stand-in (R2) and, at T9, on a CPU pod, which has no GPU (plan item 58 `:419`). Source: plan item 58 `:419`.
3. **A request reaching 300 s halts the campaign.** Pilot 2's largest T was 42.7 s in 19 030 rows (plan `:369`); the rule-of-three bound allows P(≥ 1 timeout) ≤ 22 % per 2 200-attempt run and ≤ 73 % per 11 366-attempt run at the upper bound (R1 `:104`). One self-resolve per campaign is pre-authorized (§6 item 3); a second stop waits for the researcher with the pod billing at 2.19 USD/h.
4. **Balance reads depend on the Mac and the session.** Nothing on the pod reads the balance (6D.9 `:776`); a missed floor can terminate the pod and lose every run not yet pulled or exported (§6C `:547`); the spool bounds the loss to about 5 h of data (6D.12 `:830`).
5. **The TRAIN-only report may outlast FINAL** (projection 8–11 h, not measured, §3.4 item 2). It delays `evaluate`, not the pod.
6. **L6 is a weak check** (ETA understates about 7.8 ×, `:897`): a campaign can pass `freeze` and still run past its approval; L8's in-stage checks and the caps are the binding guard (run-limits `:137-138`).
7. **Cost figures are cost-model, not measured**; server start and preflight are not priced (plan `:290`); R2 run 2 showed 88 % of DEV collect time in the 200-completion warm-up on the fake engine (R2 run 4 README `:14`), which says nothing about the A100 but shows the warm-up is a large unpriced-risk term.
8. **G6 INCONCLUSIVE** exists in code (`wp5_attest.g6_from_sims`, `84899b0`) but not in the signed gate-readings note §3. Reviewer round-19 item 70: keep the code, no addendum; it is never the deciding gate (case (i) out of support: G3 has already failed, decision UNSUPPORTED; case (ii) fewer than 200 attempts in the second half: impossible for a COMPLETE SELECTION run, floor 2 000). Tests `1bfca70`; listed in §8a.
9. **A host change** costs about 5 h and 11 USD and marks the 0.85/0.92 verdicts; a 1 % capacity error moves those errors by 5–12 percentage points (6D.9 `:757-760`).
10. **Storage type is a measurement condition** (ruling 2026-11-28, N7): the campaign root must be on the storage type the pilot-2 run table names; otherwise stop before qualify. Source: pilot guide C4b `:275-279`.
11. **`MU_HAT_USED_HAS_NULL` appeared at every c for both models at tiny size** (R2 run 4 README `:85`); at main size it is unknown. If it appears, FINAL waits for the researcher with the pod idle (§4.18).
12. **§1.5 stop-and-ask vs "freeze does not wait".** The §1.5 result is printed in the TRAIN-only report, which may finish after the 7B freeze would otherwise run. In v4 §1.5 is expected to be NOT_APPLICABLE (§7 item 6), so the conflict should not bite; if the report's §1.5 is not yet printed at freeze time, the operator waits for it (reading of sheet E.2 `:261` together with E.1 item 5 `:221`; see §9 item 10).

## 8a. Tool behaviour (what the code does in edge cases; pinned by tests, code branch `feature/paper1-main-campaign-code`)

1. **A reading of DR-1 H1b with a missing input** (reviewer round-19 ruling item 66, commit `4c3b357`). When a K01 run of H1b (main7b, CL-MIX1, TRAIN, seed 11 or 29) is lost (ledger PARTIAL or FAILED, and no L5 rerun is still due), `h1b_scv1` writes a `NOT_EVALUATED` report with reason `H1B_K01_RUN_LOST` naming the run, its ledger status and reason; SCV1 is not computed on other data (no top-up or other-seed rows). The 7B `freeze` accepts that report as `--pre-final-gate`, and `evaluate` reports H1b `NOT_EVALUATED` with the reason. A K01 run with no rows that is not lost (an L5 rerun still due, or not started) is refused: DEV is not complete. Tests: `tests/analysis/test_h1b_scv1.py`, `tests/analysis/test_h1b_lost_k01_end_to_end.py` (through fit-dev, freeze and evaluate).
2. **G3 FAIL with G6 INCONCLUSIVE gives `UNSUPPORTED_SUPPORT_OR_TELEMETRY`** (item 70, commit `1bfca70`): the G1–G3 failure branch comes before the INCONCLUSIVE branch, for an eligible kernel and without one. Test: `tests/analysis/test_wp5_attest.py::test_g3_fail_with_g6_inconclusive_is_unsupported`; also a row of the wp5-attest criteria table (`docs/plans/2026-12-11-paper1-wp5-attest-gate-table-plan.md`).
3. **G6 case (ii), fewer than two drift blocks, cannot occur at the SELECTION attempt floor** (item 70, commit `1bfca70`): at 2 000 attempts (the floor of the DEV and replacement configs) the second half gives 10 blocks of 100; the case needs 398 attempts or fewer. Test: `tests/analysis/test_wp5_attest.py::test_case_ii_fewer_than_two_drift_blocks_cannot_occur_at_the_selection_floor`; same table row.

## 9. Open decisions for the researcher

1. **Drop the "wait when the cut run is FINAL" condition?** The reviewer proposed dropping it (plan round 12 `:378`; "the researcher decides when reading P1"). If dropped, an unconfirmed stop on a FINAL run is self-resolved under §6 item 3 like any other (the cut FINAL run stays PARTIAL and is never replaced, R1 §6.1 (c)). If kept, FINAL waits for the researcher with the pod billing.
2. **Balance stop: the researcher asked on 2026-12-15 to lower it from about 33 USD to 10 USD.** Recorded, not adopted. Facts:
   - The 26 USD floor is **signed** (§6C `:528`); the 33 USD first-read action and the missed-read formula are signed (6D.9 `:755`, `:781`; 6D.12 item 2). Changing them needs a signed amendment to the sample-size record.
   - At 0 USD all running pods stop and a pod without a network volume is **terminated with its data unrecoverable**; the main pod has none (§6C point 2 `:547`).
   - The signed margin arithmetic (§6C point 4 `:549`): read lag ≤ 6.6 USD + finishing the current run ≤ 7.0 USD + export, copy and terminate about 2.2 USD = 15.8 USD. From 26 USD that leaves about 10 USD above 0; **from 10 USD it would leave about −5.8 USD (derived), i.e. the pod could reach 0 before the export ends.**
   - Alternatives that keep the floor (none decided here): (a) a larger up-front top-up; (b) milestone top-ups before DEV and before FINAL (§5.3); (c) intermediate FINAL exports (proposed but never decided, §6C point 6 `:551`; it would need the export to handle a partial `sealed-final/`, not checked; the spool already bounds a loss to about 5 h, 6D.12 `:830`); (d) recompute the expected cost after DEV from the measured DEV ledger and set the FINAL top-ups from it.
3. **Who signs on the pod.** Stage authorizations, the cost approval, `human-approvals.json` and the closing authorization need a signer string. Pilot 2 delegated these to Claude Code by the researcher's decision (delegation erratum `2026-12-04-paper1-pilot2-delegation-erratum.md` §1). No source says whether the main rental uses the same delegation and which signer string.
4. **Pod creation and pod deletion.** Creation is billable and needs the researcher's "go" with the price (pilot guide C1 `:230-237`). Deleting (terminating) the pod destroys its disk; this draft makes it a researcher-confirmed step after every `verify-copy` passes (§10 step R30). Confirm, or pre-authorize deletion after the checks pass.
5. **Which authorization each campaign's `cost-approval.json` carries** (plan Q11 `:161`): per campaign (DEV, DEV-3B, FINAL, top-up, replacement) the stage cap, or a per-campaign share of the whole-rental cap, and whether the L6 test is read against the cost-model expected (stricter) or only the ETA the code uses (§3.3).
6. **"Worst-case expected" for L8.1** (run-limits `:137`) has no figure in any source. Options: the cost-model expected (as in §3.3), the cost-model expected at the 1.3 × cap basis of §7 (`:886-888`), or a stated margin per stage.
7. **Raise the caps or accept the departure** (§3.3; §7 item 9). Derived minima under L8.1 with the cost-model basis: DEV collect 75.3 h, FINAL collect 103.4 h, FINAL qualify 5.9 h, top-ups 5.9 h plus 1.5 × the topped-up runs; whole rental about 197 h (≈ 431 USD, derived) against the signed 174.6 h / ≈ 382 USD. Also: is the top-up cap of 6.0 h (qualify included) meant to allow any run at all once qualify alone is 3.46–3.92 h?
8. **FINAL qualify cap line** (plan Q12 `:162`; clarification note line 5 `:37`): a separate line inside the FINAL block (expected 3.92 h) or part of FINAL collect (89.6 h), and the closing (S6) authorization `MR_FINAL_CLOSING_S` / `_USD` (sheet C `:140`; S6 1.2 h expected, sample-size `:311`). Replacement caps `MR_REPL_*` (sheet A.5 `:77`) and top-up qualify caps `MR_TOPUP_QUALIFY_*` (sheet B.3 `:112`) also have no figure.
9. **Main-rental code rehearsal.** §6A.6 keeps a rehearsal stage (4.33 h, `:321`), but the operator sections have no main-rental rehearsal section and the R2 driver's pinned order has none (`tests/test_rehearsal_contingent_stages.py:93-104`). Run a C8R-style rehearsal (pilot guide `:377-557`) on the main rental, or drop the stage?
10. **§1.5 timing** (§8 item 12): wait for the report's §1.5 line before the 7B freeze, or accept freezing first because §1.5 is expected NOT_APPLICABLE.
11. **Host change** (§4.15): is creating a replacement pod after a pod loss pre-authorized (billable create), or always a fresh "go"?
12. **Reviewer items 66-70: closed** by the round-19 ruling (2026-12-15) and code commits `4c3b357` (66), `f495721` (67), `b849cf9`/`5bea521` (68), `1bfca70` (70) on the code branch; see §8a and §10. Open from that work: the expected digest for `analysis.adapter schedule-hashes --expected-asset-manifest-sha256` (the FINAL copy's own workload manifest, not the release descriptor's `workload_assets_v2` digest) awaits the reviewer's confirmation.
13. **A deliberate GPU-probe check on the A100** (§8 item 2): run `resolve-unconfirmed-stop`'s probe once on the main pod before DEV (no source asks for it; it would show the check works before it is needed), or rely on rental 1 and T9.

## 10. Rental-day sheet (appendix; order from pod creation to pod deletion, then the Mac)

Command groups: pilot guide steps (`C0`–`C13`), operator sections (`A`–`F`), the pinned R2 step names (`tests/test_rehearsal_contingent_stages.py:90-104`), and `mr-mac.sh` subcommands. "Rented" = the pod exists and bills. "Decides" = who decides at that step's stop point (op = the operator session under §6; R = the researcher). Throughout every collect: `mr-mac.sh spool-pull` about every 2 h, `mr-mac.sh balance` + `progress` every 3 h (§4.16–4.17, §5.1).

| # | Step | Command group | Rented | Decides at a stop | Cap / time source |
|---|---|---|---|---|---|
| R0 | Before the rental: image built and T9 passed; Task 16 (hash freeze, S11 timed); balance read and top-up to ≥ 79 USD; stock and price read; Mac free space ≥ 5 × export; low-balance e-mail set | C0; `mr-mac.sh creation`, `free-space` | no | R (top-up, e-mail are console actions) | §6C `:526`; plan `:374`; §3.4 items 1, 6, 8 |
| R1 | Create the pod (MCP, `minVcpuCountPerGpu` 20, no network volume), after the researcher's "go" with the hourly price | C1 | **yes (billing starts)** | R | pilot guide `:230-237`; setup cap 2.5 h `:318` |
| R2 | Machine checks (GPU name, `probe_vcpu` ≥ 16, RAM ≥ 64 GB, disk, `nofile` hard ≥ 2304); fail → terminate | C2, C3 | yes | op (terminate a failing pod), R informed | guide `:241-257` |
| R3 | Assets, weights, `REVISION`, signing helpers; storage-type condition N7 | C4, C4b | yes | R if the storage type differs | guide `:259-279`; setup cap |
| R4 | DEV: init, preflight, stage/install/sign qualify, `qualify`; **first server stop: unsealed receipt → stop before DEV** | C5, C6; `DEV.init … DEV.qualify` | yes | R | qualify cap 5.2 h `:319`; 6D.12 item 3 `:841` |
| R5 | DEV `estimate` (two replicates, seeds 1101/1102; d rules) | C7; `DEV.stage-estimate … DEV.estimate` | yes | R on `CAPACITY_REPLICATES_DISAGREE` | estimate cap 5.3 h `:320`; R1 §2 `:16-18` |
| R6 | DEV cost approval, `candidate-main`, approvals, main authorization, `freeze` (L6 feasibility report) | C8; `DEV.candidate-main … DEV.freeze` | yes | R on an L6 refusal; signer per §9 item 3 | run-limits L6 `:123`; §9 items 5–8 |
| R7 | Code rehearsal (if kept, §9 item 9) | C8R pattern | yes | R (GO) | rehearsal cap 4.33 h `:321` |
| R8 | DEV collect (7B), spool on; unconfirmed stop → sheet F | `DEV.collect`, `stop-owned`, `verify`; `mr-mac.sh collect-start` | yes | op under §6 items 3–6, else R | DEV collect cap 56.7 h `:322` (shared with R9); expected 37.33 h (derived) |
| R9 | DEV-3B: init, preflight, qualify, estimate, `copy-calibration-from-dev`, `source-preflights`, candidate-main, approvals, freeze, collect, stop-owned, verify | `DEV_3B.*` (pinned order) | yes | as R4–R8 | qualify/estimate caps; DEV collect cap; expected 12.82 h (derived) |
| R10 | DEV and DEV-3B export; **admission-defect check per campaign**; Mac copy and `verify-copy` | `DEV.export`, `DEV_3B.export`; E.1 items 1, 6 | yes | op (one re-export), then R | DEV export cap 2.0 h `:323`; sheet E.1 `:211`, `:229-244` |
| R11 | Replacement campaign, only on a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss (expected not to occur, §7 item 1) | sheet A | yes | rule; R for caps | `MR_REPL_*` (§9 item 8); figures §3.2 |
| R12 | Mac: pre-FINAL gate — `coverage_gates_v4`, `h1b_scv1` (writes `MR_PRE_FINAL_GATE`) | E.1 item 3 | yes (pod idle) | rule (top-up if a cell fails) | 0.5 h expected `:309`; coverage 0.5 s world tree (E.3 `:271`) |
| R13 | Mac: 7B `fit-dev`; **`MU_HAT_USED_HAS_NULL` → stop before FINAL init** | C.1 (A.6 command) | yes (pod idle) | **R** | 230 s world tree (E.3 `:272`) |
| R14 | Top-up campaign if R12 names a failed cell: selection file, init, preflight, plain qualify, copies, candidate-main, freeze, per model `qualify --model` + `collect --model`, stop-owned, verify, export, defect check, copy, `verify-copy`; Mac: coverage again with `--topup-campaign-dir`, `fit-dev` again with the top-up flags | sheet B; E.1 item 3 | yes | rule; R4.4 / B.4 stops by rule | top-up cap 6.0 h `:324` (§9 item 7) |
| R15 | Mac: start the Gap 1/6B TRAIN-only report in the background (B = 2 000, `--workers 8`) | E.1 item 5 | yes (runs during FINAL) | none (not a gate); §1.5 stop at R26 | TO BE MEASURED (§3.4 item 2) |
| R16 | FINAL: server restart at the DEV/FINAL boundary; init, preflight, stage/install/sign qualify, **plain `qualify` (A/B/C, both models)**, `copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes`, `copy-e3-sizes-record`, candidate-main, approvals, main authorization, `freeze` | sheet C item 1; `FINAL.init … FINAL.freeze` | yes | R on any refusal | FINAL qualify 3.92 h (§9 item 8); sample-size `:409` (restart) |
| R17 | **7B block:** `qualify --model main7b` → at once `collect --model main7b` (E3, E6); ratio or d stop → skip block, go on | sheet C item 2 | yes | rule (§6 item 10) | FINAL collect cap 89.6 h `:325`; E3 58.4 + E6 3.4 h `:311` |
| R18 | **3B block:** `qualify --model external3b` → at once `collect --model external3b` (E5) | sheet C item 3 | yes | rule | E5 5.9 h `:311` |
| R19 | S6: `stage --scope closing` → install → sign → `closing-check` | sheet C item 4 | yes | R on refusal | S6 1.2 h `:311`; `MR_FINAL_CLOSING_*` (§9 item 8) |
| R20 | FINAL `stop-owned`, export, **admission-defect check**, Mac copy, `verify-copy`; FINAL inventory never printed | `FINAL.stop-owned`, `FINAL.export`; E.1 item 6 | yes | op (one re-export), then R | export reserve 3.0 h `:326`; 6D.12 item 1 d `:828` |
| R21 | **Last check before the pod is returned:** every campaign exported, defect check rc 0, every copy `verify-copy` PASS, spool verified (`mr-mac.sh verify-spool`) | E.1 items 1, 6 | yes | R if any fails | sheet E `:207` |
| R22 | **Delete (terminate) the pod**; read billing later (the first read lags) | C13 | **yes → no** | **R** (§9 item 4) | guide `:702`; rental-1 billing lag (stage-c README `:58`) |
| R23 | Mac: **wp5-attest group 1 (7B): G1, G3-dry-run, G6, G4, G7** (after the pod is returned, before `freeze`) | E.2 | no | R on any refusal | E.3 `:273-277` (world tree) |
| R24 | Mac: WP5 decision (`wp5_gates`) | E.2 | no | rule | E.3 `:279` |
| R25 | Mac: `wp5-contract`: ELIGIBLE → dry run → **WP5 re-sign record (`docs/decisions/<date>-paper1-wp5-resign-values.md`, signed by the researcher only)** → write; else the UNSUPPORTED branch (no re-sign) | C.2 | no | **R signs the re-sign record** | C.2 `:176-195`; plan Q45 (a) `:327`, ruling `:337` |
| R26 | Mac: if the TRAIN-only report's §1.5 says `STOP_AND_ASK_BEFORE_FREEZE` → ask; `analysis.adapter schedule-hashes` and the sealed-FINAL inventory digest (`MR_FINAL_SCHEDULE_HASHES`, `MR_SEALED_FINAL_INVENTORY_SHA256`): sheet C.3 lines `sealed_final digest` and `analysis.adapter schedule-hashes` (item 68) | C.3; E.2 `:261`; §9 item 10 | no | R | — |
| R27 | Mac: 7B `freeze` (`--pre-final-gate` = the H1b report); μ̂ check must agree with R13 | C.3 | no | R on refusal or disagreement | C.3 `:197-203` |
| R28 | Mac: 3B `fit-dev` → **wp5-attest group 2: G1-3B** → `freeze-3b` (sheet C.4 lines, item 68); no eligible 7B kernel → `--external3b-not-frozen` | C.4; E.2 | no | rule; R on refusal | — |
| R29 | Mac: wait until the TRAIN-only report exists and is not empty | E.4 `:283` | no | none | §3.4 item 2 |
| R30 | Mac: `evaluate` (the single FINAL opening, logged once) → display | E.4 | no | R on refusal | E.4 `:281-287` |

Position of the WP5 re-sign record: **after the WP5 decision (R24) and before the 7B freeze (R27)**, after the pod is returned (sheet C.2 `:178`; plan round 11 point 4 `:373`). The two wp5-attest groups (R23, R28) both run after the pod is returned; the checks that can still change a pod action (pre-FINAL gate, μ̂, admission defects) run while it is rented (R10–R14, R20–R21) (sheet E `:207`).

**Inputs no command writes** (reviewer round-19 ruling item 68.3; the writer test `tests/test_operator_sheet_file_writers.py` `KNOWN_UNWRITTEN` holds only these):

| Input | Made by | Step |
|---|---|---|
| `qualify-authorization.json`, `human-approvals.json`, `main-authorization.json` of the replacement, top-up and FINAL campaigns | operator session: `stage` → `install_active_stage_manifest` → `p1_sign_auth` / `p1_sign_approvals`, as in DEV; signer per §9 item 3 | R11 (replacement), R14 (top-up), R16 (FINAL) |
| `operator-cost-approval.json` of the replacement and top-up campaigns | operator session under the caps of §3.1 and §9 item 8 | R11, R14 (before `candidate-main`) |
| `prepared-assets-receipt.json` | operator session: `prepare-assets`, once per pod, before any `init-campaign` | R3 |
| `$MR_WP5_RESIGN_RECORD` | the researcher only (signed re-sign values record) | R25 |
| `$MR_FINAL_ARCHIVE`, `$MR_FINAL_COPY_RECEIPT` | copy step: FINAL export, Mac copy, `verify-copy` | R20 |

## 11. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
