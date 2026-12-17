# Paper 1 pre-authorization of 2026-12-15: the main rental (caps, continue/stop rules, balance, pre-authorized decisions, deviations, rental-day sheet)

- **Status:** DRAFT, for the reviewer; not signed. Revised for the reviewer's round-20 ruling (2026-12-15; plan `:676-697` on the code branch at `d49d74a`): C.1 items 1–13 and C.2 (1)–(6) are written in as **proposals that the researcher's signature decides**; every changed row is marked "round 20". **Round 22** (reviewer, 2026-12-15, plan "Round-22 ruling" on the code branch at `351503d`; rehearsal-cap record SIGNED 2026-12-15, records `5ea69c4`): the rehearsal row, the qualify citation, the interim per-campaign qualify/estimate caps, the expected range and the whole-rental cap, and the answers to §9 items 2–5 and 8 are written in; every such change is marked "round 22".
- **When it is signed (round 20, C.2 (6)):** after T9 and Task 16, when §1 and §3.4 item 8 record the final release cut, the image digest, the T9 result and the analysis code hash. Order (round 20 D, plan `:697`): rehearsal fix → re-sync → G1 → image build → container dry-run → T9 → Task 16 → revised P1 to the reviewer → researcher's signature → A100 rental. These P1 edits do not block the image build.
- **Plan task:** P1 of the post-signature batch plan (`docs/plans/2026-12-07-paper1-post-signature-batch-plan.md` on the code branch `feature/paper1-main-campaign-code`, `:138-144`, ruling 4c). It goes to the reviewer, then to the researcher's signature, **before any pod**. Its appendix is the rental-day sheet (§10), as the reviewer asked (plan `:204`, Q19 answer).
- **What a signature would authorize:** the caps of §3 as the authorization ceilings of the main rental, the continue/stop rules of §4, the balance rule and top-up schedule of §5, and the pre-authorized decisions of §6 for the operator session (Claude Code). It authorizes **no** spend by itself: pod creation still needs the researcher's "go" in chat with the price of the day (§10 step R1), and every top-up is the researcher's own console action (appended note of the sample-size record, `:996-1001`).
- **What it does not change:** no estimator, split, threshold, seed, run table, source digest or signed record. Round 20: the stage caps of §3.3 replace the §6A.6 caps for DEV collect, FINAL collect, the top-ups and the whole rental under line 5 of the clarification note (§7 item 9); that change, and the split of the qualify and estimate caps, take effect only with the researcher's signature. The signed balance levels are kept (§5).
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
| rehearsal-cap record (SIGNED 2026-12-15, option (b); round 22) | `docs/decisions/2026-12-15-paper1-dev-rehearsal-cap-record.md` [c37b3b54] (records `5ea69c4`; copied byte-identically to the code branch, `7cbba55`) |

Code branch `feature/paper1-main-campaign-code` at `3d6b8de` (G1 release cut, descriptor `7038d171…`):

| Short name | File |
|---|---|
| plan | `docs/plans/2026-12-07-paper1-post-signature-batch-plan.md` [255c64f1] |
| operator sections ("sheet A–F") | `docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md` [81c03077] (DRAFT appendix of P1) |
| pilot operator guide | `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md` [2858d262] (steps C0–C13) |
| main-rental scripts | `docs/plans/2026-12-05-paper1-main-rental-scripts/` (`mr-mac.sh`, `mr_checks.py`, `mr-lib.sh`, `mr-error.sh`) |
| R2 run 4 and its Mac rerun | `docs/evidence/three-campaign-rehearsal-2026-12-15/`, `docs/evidence/three-campaign-rehearsal-2026-12-15-mac-rerun/` |

Round-20 citations (round 20) are read on the code branch at `d49d74a` (code worktree, read only): the round-20 ruling (plan `:676-697`), the signing helpers `docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh`, the pilot-2 scripts `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/`, the pilot-2 evidence `docs/evidence/pilot2-rental-2026-12-04/`, `src/paper1/`, `environment/nvidia/prepare-operator-inputs.py`. Where an operator-sections line moved since `3d6b8de`, the `d49d74a` line is given. Round 22: the rehearsal constants changed (`033d780`) and the release was re-synced (`aee0083`, descriptor `b248208d…`, build code `2553b120…`, 104 files); that descriptor is not yet through G1 and is not the final cut below.

**Final cut, recorded before signature (round 20, C.2 (6)); all TO BE FILLED after T9 and Task 16:** release cut (commit, descriptor SHA-256): —; image digest: —; T9 result (evidence path, verdict): —; analysis code hash (Task 16): —.

## 2. Lapsed items, stated (plan `:144`)

1. The G5 extra-seed collection (about 6.3 h, cap 8.2 h; sample-size `:847`) **lapsed** (R2 §1 item 6, `:26`). Seeds 127, 131, 137 are now the replacement seeds (clarification note line 1, `:17-24`).
2. The pod wait of at most 2 h after S6 for a G5 outcome (sample-size `:846`) **lapsed** (R2 `:26`). G5 is a reported diagnostic (R2 `:15`).
3. PB2 (per-chunk token timing) is **dropped** from this campaign (clarification note line 4, `:32-34`).

## 3. Caps and expected cost

### 3.1 Signed stage caps (sample-size §6A.6, `:316-327`; they stay, `:330`)

Round 20: the rows DEV collect, top-ups, FINAL collect and whole rental are replaced by the §3.3 cap table (proposal, §7 item 9); qualify and estimate are set per campaign (§3.3 note A; round 22: 3.9 h / 4.9 h each, interim); the others stay. Round 22: the rehearsal row is amended by the signed rehearsal-cap record (not by this draft).

| Stage | Cap h | Cap USD | Line |
|---|---|---|---|
| setup C1–C5 | 2.5 | 5.5 | `:318` |
| qualify | 5.2 | 11.4 | `:319` |
| estimate | 5.3 | 11.6 | `:320` |
| rehearsal (code) | 4.33 → **5.17** (round 22) | 9.5 → **11.5** (round 22) | `:321`; amended by the signed rehearsal-cap record §3 item 3 (18 600 s / 11.5 USD) |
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
| **If DEV-3B repeats DEV's qualify and estimate** (round 20; see §3.3 note A) | **≈ 137.2** (derived: 131.3 + 2.6 + 3.25) | **≈ 300.4** (derived) | qualify runs both models in every normal qualify, production path `src/paper1/nvidia_qualification.py:3501-3511` (round 22; `nvidia_commands.py:3965-3974` is the injected-backend branch) |
| + DEV rehearsal of the round-20 set instead of the pilot's 0.35 h (round 22) | **+ 1.63** (derived: 1.98 − 0.35; expected 7 144.9 s, rehearsal-cap record §1) | + 3.6 | rehearsal-cap record §3 item 3 |
| **Whole rental, round 22 (the reviewer's range)** | **≈ 132.9–138.8** (derived: 131.27 + 1.63 = 132.90; 137.12 + 1.63 = 138.75) | **≈ 291–304** (derived) | plan "Round-22 ruling" B (1) |

Not in the expected total (contingent):

| Contingent stage | Figure (cost model, not measured) | Source |
|---|---|---|
| top-up qualify, 7B only / 3B only / both models | 3.46 h / 3.18 h / 3.92 h, plus the topped-up runs (not priced: depends on the cells the gate names) | plan `:221`; sheet B.4 `:133` |
| replacement qualify (7B, always full self-qualification, Q38) | 3.46 h / 7.57 USD | plan `:299` |
| one replacement run, RHO040 / RHO075 / RHO092 (n = 2 000) | 1.06 h / 2.31 USD; 0.57 h / 1.24 USD; 0.47 h / 1.02 USD | plan `:299` |
| worst case, three RHO040 replacements | 6.63 h / 14.52 USD | plan `:299` (replaces R1 §6.1 (a) "≤ about 1 h", `:115`) |
| host change: E0 + CAP-CAL requalification | about 5 h, about 11 USD | sample-size `:550` |
| waiting for the researcher at a stop-and-ask point (pod idle) | 2.19 USD per hour of wait; not in any source total | derived from the rate |

### 3.3 Cap table (round 20; replaces the "Met?" table; plan `:693` C.1 items 5–8; clarification note line 5 `:35-37`)

The signed clarification note line 5 says that P1 sets caps such that every campaign's cost approval and stage caps satisfy **L6** (`freeze` refuses when the expected total exceeds 70 % of the authorization; run-limits `:123`; code `FEASIBILITY_MAX_SHARE = 0.70`, `src/paper1/nvidia_feasibility.py:289`) and **L8.1** (each stage cap at least 1.5 × its worst-case expected time and cost; run-limits `:137`), and that FINAL's qualify stage has its own cap line. The round-20 ruling fixes how (proposals; the researcher's signature decides):

- **Reading of L8.1 (C.1 item 5 (1)).** "Worst-case expected" in L8.1 is read as the cost model's expected figure for that stage (§3.2). This is a **reading**, stated as one; no source gives a separate worst-case figure.
- **Stage cap (item 5 (2)).** cap = max(signed cap of that stage, if any; 1.5 × expected), rounded **up** to 0.1 h. Hours bind. USD = hours × the day's rate; in the table at 2.19 USD/h, rounded **up** to 0.1 USD so that the USD limit is never reached before the hour limit (see note B).
- **Each campaign has its own cost approval (item 5 (3)).** Other stages keep their signed caps.
- **Top-up (item 6 (4)).** cap = 1.5 × (qualify of the named models + cost-model time of the named runs), computed at R14 once the selection file exists; pre-authorized up to **11.9 h** = 1.5 × (3.92 h + 4 h); above that, ask the researcher.
- **Replacement (item 6 (5)).** 10.0 h = 1.5 × 6.63 h (three RHO040 runs, the worst case).
- **Whole rental (item 7 (6)).** An operator rule, not a stage call: 1.5 × expected.
- **Check (item 7 (7)).** expected / cap ≤ 0.70 on every row (L6 at the cost-model basis); the column below shows it.

Seconds = hours × 3 600. "Proposed name" = an `MR_*` variable that no script sets yet; the operator sets it from this table before the stage call (operator sections `:7`: "`MR_*` variables are set by P1").

| # | Stage call or cost approval | Flag or variable | Expected h (source) | Cap h | --max-seconds | Cap USD at 2.19 | expected / cap |
|---|---|---|---|---|---|---|---|
| 1 | setup C1–C5 (operator rule, no stage call) | — | 0.6 (sample-size `:882`) | 2.5 (signed `:318`) | — | 5.5 (signed) | 0.24 |
| 2 | DEV `stage --scope qualify` | `--max-seconds/--max-usd` = `MR_DEV_QUALIFY_S/_USD` (proposed name) | 2.6 (both models, `:883`; note A, round 22) | **3.9** (round 22, interim) | 14 040 | 8.6 | 0.67 |
| 3 | DEV `stage --scope estimate` | `MR_DEV_ESTIMATE_S/_USD` (proposed name) | ≤ 3.25 (R1 `:142`; per-campaign table pending, note A, round 22) | **4.9** (round 22, interim) | 17 640 | 10.8 | ≤ 0.66 |
| 4 | DEV rehearsal (code, C.0) | `REHEARSAL_MAX_SECONDS` / `REHEARSAL_MAX_USD` = 18 600 s / 11.5 USD (`src/paper1/nvidia_rehearsal.py:47-48` at `033d780`, code constants; round 22) | **1.98** (7 144.9 s; worst 3.43 h = 12 336.9 s; rehearsal-cap record §1, pilot-2 prior, cost model, not measured) | **5.17** (signed rehearsal-cap record) | 18 600 | 11.5 (code; signed record) | 0.38 (worst 0.66) |
| 5 | DEV cost approval (`operator-cost-approval.json` `max_seconds`/`max_usd`) → DEV main authorization | `MR_DEV_COST_S/_USD` (proposed name) | 37.33 (§3.2, derived) | **56.0** | 201 600 | **122.7** (reviewer 122.6; note B) | 0.67 |
| 6 | DEV-3B `stage --scope qualify` | `MR_DEV3B_QUALIFY_S/_USD` (proposed name) | 2.6 (both models; note A, round 22) | **3.9** (round 22, interim) | 14 040 | 8.6 | 0.67 |
| 7 | DEV-3B `stage --scope estimate` | `MR_DEV3B_ESTIMATE_S/_USD` (proposed name) | ≤ 3.25 (per-campaign table pending; note A, round 22) | **4.9** (round 22, interim) | 17 640 | 10.8 | ≤ 0.66 |
| 8 | DEV-3B cost approval → DEV-3B main authorization | `MR_DEV3B_COST_S/_USD` (proposed name) | 12.82 (§3.2, derived) | **19.3** | 69 480 | 42.3 | 0.66 |
| 9 | DEV export and pre-FINAL gate (operator rule) | — | 0.5 (`:309`) | 2.0 (signed `:323`) | — | 4.4 (signed) | 0.25 |
| 10 | replacement `stage --scope qualify` (contingent; covers plain `qualify` and `qualify --model main7b`, sheet A `:63`, `:72`) | `MR_REPL_QUALIFY_S/_USD` (sheet A `:63`) | 3.46 (plan `:299`) | **5.2** (not in the ruling; derived by item 5 (2)) | 18 720 | 11.4 | 0.67 |
| 11 | replacement cost approval (contingent) | `MR_REPL_COST_S/_USD` (proposed name) | 6.63 worst case (plan `:299`) | **10.0** | 36 000 | 21.9 | 0.66 |
| 12 | top-up `stage --scope qualify` (contingent; both models named) | `MR_TOPUP_QUALIFY_S/_USD` (sheet B `:131`) | 3.92 (7B only 3.46 → 5.2 h / 11.4 USD; 3B only 3.18 → 4.8 h / 10.6 USD; plan `:221`) | **5.9** | 21 240 | 13.0 | 0.66 |
| 13 | top-up cost approval (contingent) | `MR_TOPUP_COST_S/_USD` (proposed name) | cost-model time of the named runs, computed at R14; pre-authorized up to 4.0 | **≤ 6.0** pre-authorized (1.5 × named runs) | ≤ 21 600 | ≤ 13.2 | 0.67 at the limit |
| 14 | FINAL `stage --scope qualify` (plain A/B/C + both `qualify --model`) | `MR_FINAL_QUALIFY_S/_USD` (proposed name) | 3.92 (plan `:221`) | **5.9** | 21 240 | **13.0** (reviewer 12.9; note B) | 0.66 |
| 15 | FINAL cost approval → FINAL main authorization (E3 + E6 + E5) | `MR_FINAL_COST_S/_USD` (proposed name) | 67.7 (58.4 + 3.4 + 5.9, sample-size `:311`) | **101.6** | 365 760 | **222.6** (reviewer 222.5; note B) | 0.67 |
| 16 | FINAL `stage --scope closing` (S6) | `MR_FINAL_CLOSING_S/_USD` (sheet C `:159`, `:169` at `d49d74a`) | 1.2 (`:311`) | **1.8** | 6 480 | **4.0** (reviewer 3.9; note B) | 0.67 |
| 17 | export reserve (FINAL export, copy, verify, terminate; operator rule) | — | 1.0 (`:312`) | 3.0 (signed `:326`) | — | 6.6 (signed) | 0.33 |
| — | **Planned rows 1–9, 14–17 (sum)** | | **≈ 132.9–138.8** (round 22; §3.2) | **214.9** (round 22, derived; was 206.9) | | **471.4** (round 22, derived; the round-20 figure 454.1 recomputes to 454.3) | |
| — | **Contingent rows 10–13 (sum)** | | 10.09 + 7.92 | 15.2 + 11.9 = **27.1** | | 33.3 + 26.2 = 59.5 | |
| — | **Whole rental (operator rule, item 7 (6))** | operator stops and asks the researcher before the projected total passes it | **132.9–138.8** (round 22, §3.2) | **208.2** (round 22: 1.5 × the upper bound 138.8; was 197.0) | — | **456.0** (round 22, derived: 208.2 × 2.19 = 455.96, rounded up) | 0.67 at the upper bound |

The whole-rental cap is below the sum of the planned stage caps (round 22: 208.2 h against 214.9 h): it binds as an operator rule; a single stage may use its full cap only if others stay under theirs.

**Note A — the qualify and estimate split, and a finding against it (round 20).** The ruling asks to split the signed qualify (5.2 h) and estimate (5.3 h) caps between DEV and DEV-3B so that each part is at least 1.5 × its expected. The split above (halves) meets that **only if the signed expected figures (2.6 h qualify, 3.25 h estimate) cover both campaigns together**, as the sample-size table assumed (`:883`; the 6.2 h line `:307` counts one qualify and one estimate). The code says otherwise:
- `qualify` runs both models in every campaign: the production path loops over `("main7b", "external3b")`, `src/paper1/nvidia_qualification.py:3501-3511` (round 22; the round-20 cite `nvidia_commands.py:3965-3974` is the injected-backend branch); both DEV configs list both models (`configs/nvidia-campaign-v4-dev.toml:75-81`, `configs/nvidia-campaign-v4-dev-3b.toml:74-80`).
- R2 run 4 (fake engine, engineering evidence only) gives the same step times in both campaigns: DEV qualify 823 s, DEV-3B qualify 802 s; DEV estimate 982 s, DEV-3B estimate 978 s (`docs/evidence/three-campaign-rehearsal-2026-12-15/pod/driver-full.log:8,12,80,84`).
- Pilot 2 ran one campaign with both models, so its 2.6 h and 2.65 h are **one** campaign's qualify and estimate.

If DEV-3B repeats the work (inferred from code, not measured on an A100), each campaign's expected is 2.6 h qualify and 3.25 h estimate, and no split of the signed caps meets item 5 (7): each campaign needs **3.9 h** qualify (8.6 USD; 14 040 s) and **4.9 h** estimate (10.8 USD; 17 640 s), together 7.8 h and 9.8 h against the signed 5.2 h and 5.3 h. Under item 5 (2) (max(signed, 1.5 × expected)) the caps would then be 3.9 / 4.9 h per campaign. Consequences: planned expected ≈ 137.1–137.2 h (≈ 300 USD); planned stage caps 214.0 h / 469.9 USD; whole-rental cap 1.5 × 137.2 = **205.8 h / 450.8 USD** instead of 197.0 h / 431.5 USD. **Open for the reviewer (§9 item 5).** Recommendation: take the code reading (3.9 / 4.9 h per campaign), because the halves would give expected/cap ≈ 1.0 on rows 2–3 and 6–7 if the code reading is right, and a stage cut by its cap mid-way needs a new signature (U7).

**Round 22 (reviewer, plan "Round-22 ruling" B (1)).** (i) Qualify runs both models in every normal qualify: the production path is `src/paper1/nvidia_qualification.py:3501-3511` (the loop over `("main7b", "external3b")`); `nvidia_commands.py:3965-3974`, the round-20 cite, is the injected-backend branch. (ii) Estimate calibrates only the models with runs in the campaign (`src/paper1/nvidia_commands.py:4748-4749`), so DEV-3B does not necessarily repeat 3.25 h; R2's fake-engine times are no A100 evidence. (iii) **To do:** list from the code what qualify and estimate of each campaign (DEV, DEV-3B) run, and compute each part's expected time with the cost model, as for FINAL (3.92 h). (iv) **Until then:** per-campaign caps **3.9 h qualify and 4.9 h estimate** (rows 2–3, 6–7); with the rehearsal of the signed record, expected **about 132.9–138.8 h (about 291–304 USD)**; whole-rental cap = 1.5 × the upper bound = **208.2 h** (456.0 USD at 2.19 USD/h). Derived observation, not a ruling: since (i) is confirmed, DEV-3B's qualify repeats in any case, so the lower end of the range is at least 131.27 + 1.3 + 1.3 + 1.63 ≈ 135.5 h if the signed 2.6 h is one campaign's qualify; the per-campaign table (iii) settles it.

**Note B — numbers that differ from the reviewer's (round 20; USD rounded up accepted, round 22 B (4)).** All hours agree with the ruling (56.0, 19.3, 5.9, 101.6, 1.8, 11.9, 10.0, 197). Four USD figures differ because the ruling rounds hours × 2.19 to the nearest 0.1 USD, which for these rows is **below** hours × rate, so the USD limit would stop the stage a few minutes before the hour limit, against "hours bind": DEV collect 56.0 × 2.19 = 122.64 → 122.7 (reviewer 122.6); FINAL qualify 5.9 × 2.19 = 12.921 → 13.0 (12.9); FINAL collect 101.6 × 2.19 = 222.504 → 222.6 (222.5); closing 1.8 × 2.19 = 3.942 → 4.0 (3.9); whole rental 197.0 × 2.19 = 431.43 → 431.5 ("about 431"). The top-up total 26.2 USD here (13.0 + 13.2, each part rounded up) against the reviewer's 26.1 (11.9 × 2.19 = 26.06) is the same effect. The ruling's figures are kept in brackets; either set satisfies ≤ 0.70.

**Note C — what L6 actually compares (kept).** `freeze` computes the expected total from the estimator's ETA upper bound plus the per-run warm-up and drain times (`nvidia_feasibility.build_feasibility_report`, `:330-392`), not from the cost model. The sample-size record says the estimator's ETA understates closed-loop and sequential runs about 7.8 × and ignores warm-up (`:897`). An L6 pass at freeze is therefore weaker than the expected/cap column above; the ETA value is **TO BE MEASURED** at each `freeze` (§3.4 item 5).

### 3.3a L6 collect caps after estimate (round 30 C; DRAFT — in force only with the researcher's signature of P1)

Why: with §3.3's DEV 56.0 h / DEV-3B 19.3 h, L6 (freeze refuses when ETA upper + warm-up + drain > 0.70 × the cost
approval) refuses DEV under readings (i) and (iii) of the cost model (ratio ETA / limit 1.41 / 1.10) and is marginal under
(ii) (1.03); DEV-3B under (i) (1.44). Batch plan round-28 D and round-30 C; `docs/evidence/qualify-host-noise-and-eta-2026-12-17/c-eta.md`.

1. **Rule (DEV and DEV-3B only).** Right after `estimate` (R5) and before `candidate-main` (R6), the operator runs
   `mr_checks.py l6-cap <estimate.json> <table_h> <ceiling_h> --timing-prior <prior> --campaign-config <config>` (code
   `cf87ac0`): collect cost-approval cap = max(§3.3 table value, 1.02 × (`eta_estimate.upper_planning_seconds` + Σ expected
   warm-up + Σ expected drain) / 0.70), rounded up to 0.1 h. The operator signs it under §6 item 16 up to the **ceiling: DEV
   75.0 h, DEV-3B 27.5 h** (round 31 B.2; they cover reading (i), 74.5 / 27.3 h; `mr_checks.L6_CEILING_H`, `8f15f59`). Above the ceiling (`ABOVE_CEILING_ASK`,
   exit 3): stop and ask the researcher. R5 prints the computed cap and the ETA limit beside the estimate (round 30 D(1)).
   The order is not blocked: only `candidate-main` reads the cost approval (`prepare-operator-inputs.py:2253`).
2. **FINAL, top-up, replacement: unchanged** (101.6 h; ≤ 6.0 h; 10.0 h). `estimate` is refused for them, so L6 sees ETA = 0
   and only warm-up + drain (shares 0.037 / 0.52 / 0.054); it cannot refuse these caps. A top-up given the timing prior
   needs a cost approval ≥ 4.6 h, because freeze sums warm-up + drain over the whole config table, not the selection
   (finding F1, `nvidia_commands.py:8573`; read from code, not run); so top-up cap = max(1.5 × named runs, 4.6) h, ≤ 6.0 h.
3. **Whole-rental cap = sum of the stage caps** (rule, round 31 B.3; replaces "1.5 × expected"): **242.1 h / 530.2 USD at
   2.19 USD/h** with the ceilings above (was 208.2 h / 456.0 USD; before the qualify change of round 31 A, which will add
   to it if chosen). Expected time and cost unchanged (132.9–138.8 h). §5 balance levels, top-up
   formula and the §5.4 checkpoint use expected hours and do not change; the worst-case signed spend rises.
4. **Main prediction: reading (iii)** (round 31 B.3): DEV 31.43 h, DEV-3B 9.37 h (pilot-2 λ̂ through the release's
   `estimate_campaign_eta_from_probes`). Bounds: (i) 40.56 / 17.03, (ii) 29.50 / 10.35. The real value is the pod's
   `estimate.json`.

### 3.3b Qualify rows after the 12-block gate (signed addendum `2026-12-17-paper1-qualify-overhead-gate-12-blocks-addendum.md` §3; replaces the qualify caps of §3.3 rows 2, 6, 10, 12, 14 and the whole-rental line)

| Row | Stage | Expected h | Cap h (1.5 ×, up 0.1) | `--max-seconds` | USD at 2.19 |
|---|---|---|---|---|---|
| 2 | DEV qualify (both models) | 5.13 | **7.7** | 27 720 | 16.9 |
| 6 | DEV-3B qualify (both models) | 5.13 | **7.7** | 27 720 | 16.9 |
| 10 | replacement qualify (7B, contingent) | 4.93 | **7.4** | 26 640 | 16.3 |
| 12 | top-up qualify (both models, contingent; 7B only 4.93 -> 7.4 h, 3B only 4.24 -> 6.4 h) | 6.45 | **9.7** | 34 920 | 21.3 |
| 14 | FINAL qualify | 6.45 | **9.7** | 34 920 | 21.3 |
| R2, R6, R14 | **re-qualify** (at most one per campaign, addendum §1 item 2; same cap as the campaign's qualify) | — | 7.7 / 7.7 / 9.7 | as the row | as the row |

Expected whole rental **140.5–146.4 h** (≈ 308–321 USD). Whole-rental cap = sum of the stage caps: **253.5 h / 555.2 USD**
without the re-qualify rows, **278.6 h / 610.2 USD** with them; `MR_RENTAL_CAP_H = 278.6` (code `7d75e1d`, `mr-caps.env`
and `tests/test_main_rental_caps.py`). The operator signs a re-qualify under §6 only after a `BA_FIDELITY_OUT_OF_BOUNDS_*`
refusal and only once per campaign; a second refusal: stop and ask the researcher. `mr-mac.sh host-screen` runs after every
qualify, description only.

### 3.4 TO BE MEASURED (no source figure exists)

1. **S11 at the full reference design** (Plan D Task 16). Not timed; the planning run took about 20 min per part, 4 parts (plan `:356`); to be timed once on the Mac for P1 (plan `:374`). Comes from Task 16, after the image build and T9 (order G1 → image → T9 → Task 16 → rental, plan `:374`). Mac time, not GPU cost, but it sets the earliest rental date.
2. **Gap 1/6B TRAIN-only report, §1.4 TOST at B = 2 000, on the main DEV rows.** Projection 8–11 h with `--workers 8`, not measured (sheet E.3 `:278`; plan `:402`). Measured only on tiny data (1 253 s, R2 run 4 README `:33`) and on pilot-2 rows at B = 10/40 (plan `:402`). Comes from the real run on the Mac during FINAL collection. If FINAL is shorter, `evaluate` waits (plan `:402`).
3. **Server start and preflight time per campaign** (not priced by the cost model, plan `:290`). Comes from the DEV, DEV-3B and FINAL ledgers on the main rental.
4. **Top-up run time for the cells the pre-FINAL gate names.** Not priced; comes from the cost model once the selection file exists (sheet B.2 `:97-105`), before the top-up stage is authorized.
5. **The estimator ETA and the L6 feasibility share** per campaign (§3.3); from each `freeze` on the pod.
6. **The Runpod balance before the rental and the A100 SXM price of the day.** The §6C plan assumed about 26.5 USD before the rental (`:530`) and 2.19 USD/h; both are read on the day (C0/C1, §10).
7. **Mac-side `wp5-attest` G3/G6 and `fit-dev` times at main size.** Measured only on the synthetic W3 world tree (62 s, 64 s, 230 s; sheet E.3 `:271-279`); the main DEV has more rows (`:267`).
8. **Image digest, T9 result and analysis code hash** of the main-rental image (sample-size 6D.11 item 12, `:806`). Recorded after the build and T9; §10 step R1 names the template only after that. Round 20 (C.2 (6)): written into §1 "Final cut" before the researcher signs; P1 is not signed while any of the four is blank.
9. **Expected and worst-case time of the DEV rehearsal** (round 20, C.0 points 1–3, plan `:684-688`): computed by the rehearsal fix as described at the top of `nvidia_rehearsal.py` (`:25-36` at `d49d74a`) for the new set (first run in plan order of each stage family + the L7 runs); if 1.5 × worst exceeds 15 600 s, stop and report. Round 22: computed (rehearsal-cap record §1; pilot-2 prior, cost model): expected 7 144.9 s, worst 12 336.9 s, 1.5 × worst 18 505.4 s > 15 600 s; the signed record raised the cap to 18 600 s / 11.5 USD. The A100 time stays TO BE MEASURED (on the rental; T9 S5 runs the fake engine).
10. **Per-campaign qualify and estimate time** (round 20, §3.3 note A): whether DEV-3B's qualify and estimate repeat DEV's; from the DEV and DEV-3B ledgers. Round 22: qualify repeats (both models, `nvidia_qualification.py:3501-3511`); estimate only for the models with runs (`nvidia_commands.py:4748-4749`); the per-campaign cost-model table is to do (§3.3 note A (iii)).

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
| 4.15 | host change (pod lost) | a new host may continue after requalification within 5 % of the DEV λ̂_cap; verdicts at 0.85 and 0.92 from runs after the change are **marked** and fall under S7; to be avoided | researcher: **a host change after losing a pod always needs a new "go"** with the price (round 20, C.1 item 11) | sample-size 6D.9 `:757-760`; §6A.5 `:297`; plan `:693` |
| 4.16 | FINAL progress | every 3 h one line from the spool listing only (unit count, elapsed time, balance); during FINAL no vLLM log, drain-evidence file or bundle content is opened | rule | sample-size 6D.12 item 5 `:851-852` |
| 4.17 | spool | pull about every 2 h (`rsync --bwlimit`, `nice`), each pull logged; **no unit pulled for 12 h of collection → floor action**. Round 20 (C.2 (1)(i)): the 2-hourly pull is made by a timed loop on the Mac that runs without the operator session (§10a) | rule | 6D.12 item 1 `:821-830`; `mr_checks.py:26`; plan `:695` |
| 4.18 | `MU_HAT_USED_HAS_NULL` at the 7B `fit-dev` | stop before FINAL `init-campaign` and ask. Round 20 (C.2 (4)): **7B** — μ̂ is null at some c, so the 7B L1 / L1-const are `NOT_EVALUATED_NO_MU_HAT` and H1 / H4 `NOT_EVALUATED`; nothing refuses; the researcher is asked one question: collect FINAL anyway (those rows stay NOT_EVALUATED; the pod bills while he decides) or stop before FINAL and return the pod. **3B** — its `fit-dev` needs the 7B freeze and runs only after FINAL, so a 3B null is reported (3B L1 / L1-const NOT_EVALUATED_NO_MU_HAT), never a stop; no question is asked for 3B | researcher (7B only) | plan Q33 (f) `:255`, `:260`, `:308`; sheet C.1 `:183-195` (at `d49d74a`); `analysis/main/pipeline_v4.py:4649-4660` |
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

### 5.2 Top-up rule (round 20, C.1 item 2; plan `:693`; proposal, the researcher's signature decides)

The §6C table assumed about 120 h (`:530`): top-ups of 53 USD before creation and at about 12, 36, 60 h, and the last at about 84 h (`:534-538`). The expected rental is now 131.3 h (§3.2), or about 137.2 h if DEV-3B repeats qualify and estimate (§3.3 note A); round 22: about 132.9–138.8 h with the rehearsal of the signed record (the worked example below keeps the round-20 bases; the formula is unchanged); with the 84 h top-up as the last, the balance would cross 33 USD near 117 h (plan `:141`). The ruling:

1. **Levels unchanged:** 26 / 33 / 53 / 60 / 79 USD (§5.1). 15.8 USD is needed to finish safely from the moment the floor action starts (§6C point 4 `:549`: read lag ≤ 6.6 + current run ≤ 7.0 + export, copy and terminate about 2.2).
2. **Up to about hour 84:** top up 53 USD about every 24 h, as §6C (before creation, then about 12, 36, 60, 84 h).
3. **From about hour 84**, each top-up (about every 24 h) is

   `top-up = min(53, R × rate × 1.1 + 33 − B)`, rounded up to 5 USD; **none if ≤ 0**,

   where R = expected remaining hours (the §3.3 expected of every stage not yet done; after DEV, the re-projection of §5.4), rate = the day's A100 SXM price, B = the balance just read.
4. **The operator prints the formula with each balance read** (every 3 h, `mr-mac.sh balance`): the time since pod creation, B, R, rate, the formula value, and the top-up due at the next top-up time (or "none"). The top-up itself stays the researcher's console action (§6 item 16, not delegated).
5. **M1 / M2 milestone top-ups: dropped** (round 20).

**Rounding order (accepted, round 22 B (3)).** As written ("min(53, …), rounded up to 5 USD") a value between 50 and 53 USD rounds to 55, above the 53 USD maximum. This draft applies the cap last: `min(53, ceil_5(R × rate × 1.1 + 33 − B))`, so a top-up is never above 53 USD. Round 22: accepted as drafted (round up to 5 USD, then cap at 53).

**Worked example (derived; §6C arithmetic: about 105.5 USD after the 84 h top-up, 52.6 USD per 24 h step, `:541`; 2.19 USD/h):**

| Time | B before | R (131.3 h basis) | Formula | Top-up | R (137.2 h basis) | Formula | Top-up |
|---|---|---|---|---|---|---|---|
| ≈ 84 h | ≈ 52.5 | 47.3 | 113.9 + 33 − 52.5 = 94.4 | 53 | 53.2 | 128.2 + 33 − 52.5 = 108.7 | 53 |
| ≈ 108 h | ≈ 52.9 | 23.3 | 56.1 + 33 − 52.9 = 36.2 | **40** | 29.2 | 70.3 + 33 − 52.9 = 50.4 | **53** (55 capped) |
| ≈ 132 h | ≈ 40.4 / 53.4 | 0 | 33 − 40.4 < 0 | none | 5.2 | 12.5 + 33 − 53.4 < 0 | none |
| at expected end | ≈ 41.9 (131.3 h) | | | | | | ≈ 41.9 (137.2 h) |

On the 131.3 h basis the 60 USD alert fires near 123 h and the 33 USD floor action is not reached before the expected end; leftover credit is about 42 USD (kept for the next rental; it cannot be withdrawn, 6D.12 `:835`). Starting balance: **TO BE MEASURED** (§3.4 item 6).

### 5.3 Milestone top-ups M1 / M2: dropped (round 20, C.1 item 2)

The options M1 (before DEV collect) and M2 (before FINAL) of the earlier draft are withdrawn; §5.2 replaces them.

### 5.4 Cost checkpoint after DEV (round 20, C.2 (2); plan `:695`)

Before FINAL `init-campaign` (§10 step R16), the operator reports in chat: actual vs expected hours of DEV and of DEV-3B. The ratio is taken on collect (main-authorization elapsed seconds in each campaign's `manifest/budget-usage.json` against §3.3 rows 5 and 8: 37.33 h and 12.82 h), because the qualify/estimate expected depends on §3.3 note A; qualify, estimate and rehearsal actuals are reported beside it. FINAL is re-projected as FINAL expected (§3.3 rows 14–17: 3.92 + 67.7 + 1.2 + 1.0 = 73.8 h) × the larger of the two collect ratios. **If actual/expected > 1.3 for DEV or for DEV-3B, stop and ask before FINAL init.** Otherwise continue; R for §5.2 is then the re-projection.

## 6. Pre-authorized decisions (operator session; each takes effect only with the researcher's signature of this record)

**Signing rule (round 33 A.2, 2026-12-17).** No pre-authorization below covers a signature. P1, every Category B record and
every addendum to a signed record is signed only when the researcher names that document in his own words in chat; a general
delegation ("duyệt giúp tôi", "làm hết") is recorded as history, never as a signature.

1. **Continue after a failed run** when the harness's own L4 checks pass (no re-ask). Source: run-limits L4 `:89-99`.
2. **Rerun once a run that failed before measurement with `WARMUP_TIMEOUT`**, at the end of the same campaign, by the L5 rule only; the code does this automatically and reruns no other reason (drain failures included; `nvidia_campaign.py:284-285`). Source: run-limits L5 `:107-113`. Corrected 2026-12-15 (reviewer round 19 A).
3. **Unconfirmed stop, self-resolve once per campaign.** The operator session may run `stop-owned` → `resolve-unconfirmed-stop` → resume with the campaign's own collect command without asking, when every U2 check passes (no launcher lock or stop fence, no process referencing the campaign, no GPU compute process, the vLLM port closed, the ledger carries the flag; U2 `:51-71`) and the campaign has **no** resolution record yet. Round 20 (C.1 item 1): this includes FINAL — one self-resolve per campaign, FINAL included. Sources: plan round 12 `:378` (line accepted with an immediate notice), correction `:380`, round 13 `:384`; sheet F `:289-303`.
4. **"Once per campaign" is enforced by counting records**, not by `ALREADY_RESOLVED`: before resolving, count the campaign's resolution records (`manifest/unconfirmed-stop-resolutions/*.json` and `manifest/unconfirmed-stop-resolution.json`); 0 → proceed under item 3; ≥ 1 → stop and wait for the researcher. Source: plan item 53 (1) `:398`; sheet F `:291-298`.
5. **Immediate notice.** Every unconfirmed stop and every self-resolve is reported to the researcher in chat at once, with the stop reason, the run id and the resolution record's SHA-256. Source: plan round 12 `:378`.
6. **Stop and wait for the researcher** (no self-resolve) when: the resolve refuses; the stop reason is not `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`; a second unconfirmed stop occurs in the same campaign (a new stop under L9, the data collected stay; plan `:380`, `:384`). Round 20 (C.1 item 1): the former condition "the cut run is a FINAL run" is **dropped**; a cut FINAL run stays PARTIAL and is never replaced (R1 §6.1 (c)). Sources: draft D6 lines accepted in round 12 `:378`; L9 `:144`; sheet F `:297-298`.
7. **Lost runs follow the rule, never operator choice:** an unconfirmed-stop loss is not replaced (FEWER_SELECTION_RUNS for SELECTION, addendum 2 `:9-11`; top-up for TRAIN; FINAL never). Source: plan item 50 (b) `:371`; R1 §6.1 `:115-117`.
8. **Replacement campaign** (sheet A) if a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss ever occurs: lost runs ordered by DEV's run table, seeds 127 → 131 → 137, full self-qualification. Expected never to run with this harness (§7 item 1). Sources: R1 §6.1 (a) `:115`; plan Q35 `:283`, Q38 `:299`; sheet A `:19-87`.
9. **Top-up campaign** (sheet B) when the pre-FINAL coverage gate names a failed cell: one round, seed 113, at most one extra seed per gate and cell; selection file with exactly the named cells; self-qualifies per model; within the top-up cap of §3.3 rows 12–13, pre-authorized up to 11.9 h; above that, ask the researcher (round 20, C.1 item 6). Sources: R1 §6.1 (b) `:116`; clarification note lines 2, 7 `:25-27`, `:43-47`; sheet B `:89-133`.
10. **Per-model FINAL blocks without the researcher present:** qualify `--model` then collect `--model`, 7B then 3B; a stopped model's block is skipped and the other model goes on; no retry of the stopped one. Source: plan Q19 answer `:204`; R1 §9 items 4–5 `:158-159`; sheet C `:135-162`.
11. **Re-qualify after a restart** (`QUALIFY_NOT_AFTER_LATEST_RESTART`): run that model's `qualify --model` again, then collect. Source: sheet C `:158`.
12. **Admission defects:** one `stop-owned` + re-export to a new destination per campaign, then the check again. Source: plan item 54 (1) `:399`; sheet E.1 item 6 `:236`.
13. **Floor action** at the first read at or below about 33 USD, or under the missed-read formula, or after 12 h without a pulled spool unit: write `STOP_AFTER_RUN` (token line + reason), let the current run end, `stop-owned`, export, copy, verify. Sources: 6D.9 `:755`, `:781`; 6D.12 item 1 a `:821`; `mr-mac.sh` `floor_action`.
14. **Gap 1/6B TRAIN-only report** started in the background on the Mac as soon as the 7B TRAIN set is final; `evaluate` runs only after the report exists. Round 20 (C.1 item 10): the 7B `freeze` **waits for the report's §1.5 line** (it runs after the pod is returned, so the wait costs nothing). Source: plan item 51 (2)–(3) `:396`; sheet E.1 item 5 `:221-227`, E.4 `:283`.
15. **G5 is a diagnostic:** no extra collection and no pod wait for a G5 outcome (§2). Source: R2 `:15`, `:26`.
16. **Signing on the pod and the Mac within the cap table** (round 20, C.1 item 3; plan `:693`). The operator session may sign stage authorizations (`p1_sign_auth`), cost approvals (`operator-cost-approval.json` `approved_by`), `human-approvals.json` (`p1_sign_approvals`) and closing authorizations, each **within §3.3's cap table** (the `--max-seconds` / `--max-usd` / `max_seconds` / `max_usd` of the row, at the day's rate). Each signing is reported in chat at once with the signed file's SHA-256. The signer string, the string pilot 2 used and what the code binds to it: §6.1. **Not delegated** (the researcher only): this record (P1); the WP5 re-sign record (§10 R25); the "go" that creates a pod (§10 R1, and every host change, §4.15); every top-up (§5.2); any cap above §3.3's table (including a top-up above 11.9 h).
17. **Pod deletion** (round 20, C.1 item 4; the reviewer advises it): the operator session may delete (terminate) the pod without asking when §10 R21 passes in full **and** the pod log bundle is copied to the Mac with matching SHA-256 (pod-side and Mac-side `shasum -a 256` equal). Otherwise the deletion waits for the researcher. Pod **creation** always needs the researcher's "go" with the price. Round 22 (B (6)): **the researcher decides this pre-authorization when he signs P1** (accept this item, or keep deletion as his own step); until then it is not in force.
18. **DEV rehearsal** (round 20, C.0 points 2 and 5; plan `:687`, `:690`): rehearse only DEV (7B), with the round-20 set (§7 item 11). Pass criterion as pilot 2's C8R: pass → the operator continues without asking; fail → stop and ask. No rehearsal for DEV-3B or FINAL.
19. **Cost checkpoint after DEV** (round 20, C.2 (2)): §5.4; continue only if both collect ratios are ≤ 1.3.

### 6.1 Signer string and what the code binds to it (round 20, C.1 item 3)

**Pilot 2 used, verbatim** (from Sign 2 on; Sign 1 was the researcher's own): "Claude Code, delegated by Nguyen Quang Tuan (quangtuanitmo18), chat 2026-12-03; reviewer approval reported by the researcher" (`docs/evidence/pilot2-rental-2026-12-04/README.md:50`; `rental-note.md:14`; set as `P2_SIGNER_DELEGATE`, `docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/p2-lib.sh:13-15`, default `Nguyen Quang Tuan (quangtuanitmo18)`). The delegation erratum (`docs/decisions/2026-12-04-paper1-pilot2-delegation-erratum.md:27-29`) corrects its meaning — the delegation was the researcher's decision, not a reviewer approval — and leaves the signed files as written. The two C8 statements of pilot 2 (researcher and supervisor approval texts, 386 bytes in `c8-statements.txt`, `rental-note.md:35`) are **not** in any committed file; their text cannot be quoted.

**Proposed for the main rental (the researcher's signature decides the exact words):** `MR_OPERATOR` = "Claude Code, operator session pre-authorized by Nguyen Quang Tuan (quangtuanitmo18) in docs/decisions/2026-12-15-paper1-main-rental-pre-authorization.md". The same string goes into `authorized_by`, `approved_by` and `resolve-unconfirmed-stop --operator`. `human-approvals.json` needs two non-empty statements (`researcher_approval`, `supervisor_approval`). Proposed researcher statement: "Pre-authorized by Nguyen Quang Tuan (quangtuanitmo18) in P1 (2026-12-15); signed by Claude Code within the P1 cap table". **No supervisor statement is proposed here**: no source in this record gives the supervisor's approval of the main rental or a delegation of that field. **Open (§9 item 3):** the supervisor statement's wording, and whether a delegated statement may stand in that field at all.

**Round 22 (B (5)).** The signer string above is **accepted** (the reviewer's note: date and path of the signed P1). `supervisor_approval`: the researcher writes this sentence himself, truthfully; Claude Code drafts no wording. The operator copies the line below verbatim into every `human-approvals.json`.

`supervisor_approval` (written by the researcher):

>


**What the code binds to the string (read from code at `d49d74a`, not run):**

| File (signer field) | Written by | What the code checks | Where the string ends up |
|---|---|---|---|
| stage authorization, closing authorization, main authorization (`authorized_by`) | `p1_sign_auth`, `docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh:19-37` (asserts the string is non-empty, `:27`; writes `authorized_by`, `:32`; refuses to overwrite, `:28`) | `validate_authorization` (`src/paper1/nvidia_evidence.py:109-196`) reads `manifest_sha256`, `run_scope`, `stage_scope`, `max_seconds`, `max_usd`, expiry, `execution_id`; it **does not read `authorized_by`**. The closing check uses the same path (`src/paper1/nvidia_commands.py:5306-5311`, refuses `AUTH_IS_NONE`) | in the payload's canonical SHA-256, which is the replay identity (`nvidia_evidence.py:178`, `:185-186`); for the main authorization, in the ledger's `authorized_ceiling` (`src/paper1/nvidia_campaign.py:640`, `:992`) |
| prepare-assets authorization (`authorized_by`) | — (not used in the main sheet) | non-empty `authorized_by` or `researcher_signature`, else `MISSING_AUTHORIZED_BY` (`src/paper1/nvidia_release.py:3896-3902`) | — |
| `operator-cost-approval.json` (`approved_by`) | operator session (pilot guide `:355-357`) | non-empty string, else refused (`environment/nvidia/prepare-operator-inputs.py:612-614`) | copied as `cost_approved_by` into `approvals.request.json` (`:675`) |
| `human-approvals.json` (`researcher_approval`, `supervisor_approval`) | `p1_sign_approvals` (sign helpers `:38-57`; both non-empty, `:46`) | both non-empty, else refused (`src/paper1/nvidia_evidence.py:439-444`) | returned and hashed (`approvals_sha256`, `:451-454`) |
| unconfirmed-stop resolution record (`operator`) | `paper1ctl resolve-unconfirmed-stop --operator` (required, `src/paper1/nvidia_commands.py:268`; `mr-error.sh:50` takes `MR_OPERATOR`) | none beyond being given | stored stripped in the record (`src/paper1/nvidia_campaign.py:2711`), never overwritten |

So the code binds the string by **content digest and storage only**: no check compares it with a name, and any non-empty string passes. Who signed is shown by the string and the chat report of each SHA-256 (item 16), not by the code.

## 7. Deviations (each one line; the researcher's signature of P1 confirms them)

1. **The record 1 §6.1 (a) replacement rule cannot trigger with this harness**: its only replaceable reason, `CLIENT_TIMEOUT_CONFIRMED_STOP`, is not reachable because the 300 s request watchdog fires before the 300 s client read timeout; the replacement code stays, unused. Source: plan item 50 (c)(2) `:371`.
2. **First deviation from the signed G2 addendum §5** (`:37-45`): "through FROZEN_WP5" is shown by the world ELIGIBLE run (`run_world(wp5="gates")`), not by R2 on T3 data. Source: plan Q47 (3) `:338`; R2 run 4 README `:119`.
3. **Second deviation from the signed G2 addendum §5**: the replacement path is shown only by two installed-layout probes (`name-replacement` NAMED RHO040 seed 47 → 127; `replacement_plan` with `PAPER1_RELEASE_ROOT`) and unit tests. Source: plan item 50 (c)(3) `:371`; plan `:364` (R2 run 2 probes); R2 run 4 README `:120`.
4. **Replacement price**: record 1 §6.1 (a)'s "≤ about 1 h" (`:115`) and R1 §8's "≤ about 1 h each, at most three" (`:146`) are replaced by the cost-model figures of §3.2 (3.46 h qualify; 0.47–1.06 h per run; worst case 6.63 h). Source: plan Q38 `:299`.
5. **FINAL qualification time**: R1 §8's 1.20 h (`:137`, `:161`) becomes 3.92 h (A/B/C once + repeats). Source: clarification note line 6 `:42`.
6. **Gap 1/6B §1.5 cap-invariance check is NOT_APPLICABLE in v4**: no prompt runs under two caps at concurrency 1 (the only concurrency-1 NATURAL_EOS TRAIN cell is CL-MIX1 K01 at cap 1024), so the report prints `NOT_APPLICABLE`, `n_pairs` 0, never PASS; the signed check (Gap 1/6B §1.5 `:125-131`, threshold 0.95 `:278`) is not evaluated. Source: plan round 13 `:384`, progress `:388`; sheet E.2 `:261`.
7. **6B-2 NOT_COMPUTABLE (conditional)**: if the v4 raw evidence lacks `mean_itl_ms`, 6B-2 prints NOT_COMPUTABLE and this line applies. Expected computable (pilot 2: 19 030 / 19 030 observations carry it; R2 run 4: COMPUTED, 0 anomalies / 550 observations). Sources: plan round 13 `:384`, `:388`; R2 run 4 README `:33`.
8. **§6C top-up table** (round 20): written for about 120 h (`:530`); from about hour 84 each top-up follows the formula of §5.2 (C.1 item 2) instead of a fixed 53 USD; levels unchanged. Source: plan `:141`, `:693`.
9. **Stage caps** (round 20, C.1 item 8): the §6A.6 caps for DEV collect (56.7 h, `:322`), FINAL collect (89.6 h, `:325`), the top-ups (6.0 h, `:324`) and the whole rental (174.6 h, `:327`) are replaced by the §3.3 cap table under line 5 of the clarification note (`:35-37`): DEV 56.0 h, DEV-3B 19.3 h, FINAL qualify 5.9 h, FINAL collect 101.6 h, closing 1.8 h, top-up up to 11.9 h, replacement 10.0 h, whole rental 197.0 h (or 205.8 h under §3.3 note A); round 22: whole rental **208.2 h** (1.5 × 138.8). The qualify (5.2 h) and estimate (5.3 h) caps are replaced per campaign by **3.9 h and 4.9 h** (round 22, interim until the per-campaign table, §3.3 note A). Source: plan `:693`; plan Q11 `:161`.
10. **Mac stand-in for the GPU-process probe**: R2's `resolve-unconfirmed-stop` ran with a faked "no GPU compute process" answer on the Mac (process scan and port checks real). Source: plan item 58 `:419`; R2 run 4 README `:48-57`.
11. **Rehearsal set** (round 20, C.0 point 6; plan `:690`): the rehearsal note 2026-11-20 §9.4 names the four pilot cells; the main rental instead uses the round-20 rule — the first run in plan order of each stage family plus the L7 runs (the run with the longest expected warm-up of each family, and every model change), **DEV (7B) only**; the pilot set is unchanged. Source: plan `:684-690`.

## 8. Residual risks

1. **The ELIGIBLE branch on pod data first runs on the real DEV.** No rehearsal reached FROZEN_WP5 → freeze → evaluate on pod-format data (the world tree did, §7 item 2). A defect in `wp5-contract` or `freeze` surfaces after the pod is returned but before FINAL is opened, and is fixable as Category A. Source: plan Q47 (4) `:338`.
2. **GPU-process probe** (rewritten, round 20, C.1 item 13; plan `:693`): the GPU probe runs for real at **every preflight** of the rental (preflight, `resolve-unconfirmed-stop` and collect's probe set call the same function, round 20 B.1 / A, plan `:680`); only the resolve logic that uses its answer runs for real only on an unconfirmed stop (a stub at T9, which runs on a CPU pod; plan item 58 `:419`). Rental 1 ran the earlier one-record version on an A100 (`docs/evidence/stage-c-collect-2026-11-24/README.md:21`, `no_gpu_compute_process: true`). No extra step (§9 item 13).
3. **A request reaching 300 s halts the campaign.** Pilot 2's largest T was 42.7 s in 19 030 rows (plan `:369`); the rule-of-three bound allows P(≥ 1 timeout) ≤ 22 % per 2 200-attempt run and ≤ 73 % per 11 366-attempt run at the upper bound (R1 `:104`). One self-resolve per campaign is pre-authorized (§6 item 3); a second stop waits for the researcher with the pod billing at 2.19 USD/h.
4. **Balance reads depend on the Mac and the session.** Nothing on the pod reads the balance (6D.9 `:776`); a missed floor can terminate the pod and lose every run not yet pulled or exported (§6C `:547`); the spool bounds the loss to about 5 h of data (6D.12 `:830`).
5. **The TRAIN-only report may outlast FINAL** (projection 8–11 h, not measured, §3.4 item 2). It delays `evaluate`, not the pod.
6. **L6 is a weak check** (ETA understates about 7.8 ×, `:897`): a campaign can pass `freeze` and still run past its approval; L8's in-stage checks and the caps are the binding guard (run-limits `:137-138`).
7. **Cost figures are cost-model, not measured**; server start and preflight are not priced (plan `:290`); R2 run 2 showed 88 % of DEV collect time in the 200-completion warm-up on the fake engine (R2 run 4 README `:14`), which says nothing about the A100 but shows the warm-up is a large unpriced-risk term.
8. **G6 INCONCLUSIVE** exists in code (`wp5_attest.g6_from_sims`, `84899b0`) but not in the signed gate-readings note §3. Reviewer round-19 item 70: keep the code, no addendum; it is never the deciding gate (case (i) out of support: G3 has already failed, decision UNSUPPORTED; case (ii) fewer than 200 attempts in the second half: impossible for a COMPLETE SELECTION run, floor 2 000). Tests `1bfca70`; listed in §8a.
9. **A host change** costs about 5 h and 11 USD and marks the 0.85/0.92 verdicts; a 1 % capacity error moves those errors by 5–12 percentage points (6D.9 `:757-760`).
10. **Storage type is a measurement condition** (ruling 2026-11-28, N7): the campaign root must be on the storage type the pilot-2 run table names; otherwise stop before qualify. Source: pilot guide C4b `:275-279`.
11. **`MU_HAT_USED_HAS_NULL` appeared at every c for both models at tiny size** (R2 run 4 README `:85`); at main size it is unknown. If it appears, FINAL waits for the researcher with the pod idle (§4.18).
12. **§1.5 timing** (round 20, C.1 item 10): the 7B freeze waits for the §1.5 line of the TRAIN-only report; the freeze runs after the pod is returned, so the wait costs no pod time. The earlier conflict paragraph is dropped.
13. **Dependence on the operator session for about 131 h** (round 20, C.2 (1); plan `:695`). Every `mr-mac.sh` command is called by the session; there is no hourly loop for balance reads, progress lines, stop decisions or signing. If the session stops (context limit, app crash, Mac sleep, network), nothing reads the balance and nothing decides; the pod keeps billing and keeps collecting. Mitigations: (i) the spool pull runs in a timed loop on the Mac without the session (§10a), so a loss stays bounded by the spool; (ii) a hand-over note `$MR_DIR/HANDOVER.md`, updated by the session after each step, lets a new session continue (§10b); (iii) the researcher's steps when the session stops (§10c). The balance read itself still needs a session or the researcher; the Runpod low-balance e-mail at 53 USD (§5.1) is the second channel.
14. **G3 is stricter than WP5 §3** (round 20, C.2 (3); WP5 gate-readings note G3-1, `docs/decisions/2026-12-11-paper1-wp5-gate-readings-note.md:17`): one SELECTION replication that visits a state outside the support fails G3 for the whole model; single cells cannot be excluded. Consequence: the UNSUPPORTED branch — M3 is **not frozen** (7B: no eligible kernel, `freeze-3b --external3b-not-frozen`, §10 R28; 3B: the 3B M3 UNSUPPORTED, gate-readings note `:11`), and no WP5 re-sign record is written (§10 R25).
15. **Second copy** (round 20, C.2 (5)): until the researcher copies every campaign copy to a second physical disk (within 24 h of pod deletion, §10 R22a), the Mac disk holds the only full copy of every campaign (the C12 `cp -R` backup is on the same Mac, `mr-mac.sh:25` comment). Not a pod gate.

16. **The replacement campaign has never run end to end** (round 26, D): not in R2 run 4, not at T9 attempt 2 (both: the forced stall ends as `PARTIAL BUDGET_CEILING_EXCEEDED`, an unconfirmed stop, because of the 300 s watchdog; §7 item 1). On the v4 image (`8cfe7a89…`) it ran only as the installed-layout probe `tests/test_q44_replacement_installed_layout.py` (T9 attempt 2, S4, passed). Its first real run would be on the A100, and only if a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss occurs, which §7 item 1 says cannot happen with this harness. Source: batch plan round-26 status D; T9 attempt 2 README correction (`2bc2a52`). **Reachability (round 30 A):** as coded the path is very likely unreachable in production: the 300 s watchdog always fires before the 300 s client timeout, so a stall ends as an unconfirmed stop, never `CLIENT_TIMEOUT_CONFIRMED_STOP` (inferred from code and both rehearsals).
17. **The qualify B/A overhead gate is a production gate and can refuse on the A100** (round 27, D.3). `run_qualification` (`src/paper1/nvidia_qualification.py`, reason `BA_FIDELITY_OUT_OF_BOUNDS_<model>_<regime>` at `:3088`) requires the paired log-ratio interval of B/A latency and makespan inside [0.95, 1.05] and C/B upper < 1.05 (signed thresholds). Recomputed with the release function `overhead_bounds_diagnostics` from the qualification reports on real A100 pods: pilot 2, external3b/burst4 B/A latency [0.9747, **1.0497**], makespan [0.9738, **1.0498**] (0.0002 below the upper bound); the other three cells of pilot 2 and all four of rental 1 lie within [0.9878, 1.0141]. A refusal stops the campaign at qualify; the thresholds are signed and are not changed on the pod. S9 attempt 3 in the emulated container refused on makespan lower 0.9414 (environment failure, round 27 D). Source: batch plan round-27 status D.
18. **Three S9 tests ran only under emulation** (round 30 A): `test_full_rental_day_chain_on_linux` and the two estimate scenarios (G1 skips 2, 3, 10) passed only in the image container on the Mac under linux/amd64 emulation (S9 attempts 1, 2, 4), never on real Linux hardware for image `8cfe7a89…`. T9 was accepted as PASSED with this gap (round 30 A).
19. **Top-up with the timing prior needs a cost approval ≥ 4.6 h** (finding F1, round 30 C / round 31 B.4): freeze sums warm-up + drain over the whole config table (`nvidia_commands.py:8573`), not the selected runs, so a smaller approval is refused `FEASIBILITY_TOTAL_SECONDS` however few runs are named. **Read from code, not run.** Today the sheet's top-up has no prior; §3.3a item 2 sets top-up = max(1.5 × named runs, 4.6 h if the prior is used) ≤ 6.0 h.
20. **Reproducibility note — greps** (round 32 C): every grep over the repo or an export excludes `release-assets-*`, the export workload folders and `*.jsonl` (model line in the project CLAUDE.md). On 2026-12-17 an unguarded grep printed a partition unit-id prefix and tokenizer lines; recorded, not a FINAL-isolation breach (used in nothing).

21. **12-block qualify times on real hardware are inferred, not measured, except DEV on the CPU pod** (round 35 B.4): the
   qualify times of DEV-3B, top-up, FINAL and replacement in §3.3b are derived from the DEV measurement of the reduced T9
   (CPU pod, fake engine) and from pilot 2 (6 blocks, A100) scaled by the block ratio (fake-engine container ratio 1.96);
   none was measured with 12 blocks on an A100. The qualify caps (1.5 × expected) and the re-qualify rows absorb an error
   up to that margin; beyond it, `BudgetExceededError` refuses and the operator stops and asks.

## 8a. Tool behaviour (what the code does in edge cases; pinned by tests, code branch `feature/paper1-main-campaign-code`)

1. **A reading of DR-1 H1b with a missing input** (reviewer round-19 ruling item 66, commit `4c3b357`). When a K01 run of H1b (main7b, CL-MIX1, TRAIN, seed 11 or 29) is lost (ledger PARTIAL or FAILED, and no L5 rerun is still due), `h1b_scv1` writes a `NOT_EVALUATED` report with reason `H1B_K01_RUN_LOST` naming the run, its ledger status and reason; SCV1 is not computed on other data (no top-up or other-seed rows). The 7B `freeze` accepts that report as `--pre-final-gate`, and `evaluate` reports H1b `NOT_EVALUATED` with the reason. A K01 run with no rows that is not lost (an L5 rerun still due, or not started) is refused: DEV is not complete. Tests: `tests/analysis/test_h1b_scv1.py`, `tests/analysis/test_h1b_lost_k01_end_to_end.py` (through fit-dev, freeze and evaluate).
2. **G3 FAIL with G6 INCONCLUSIVE gives `UNSUPPORTED_SUPPORT_OR_TELEMETRY`** (item 70, commit `1bfca70`): the G1–G3 failure branch comes before the INCONCLUSIVE branch, for an eligible kernel and without one. Test: `tests/analysis/test_wp5_attest.py::test_g3_fail_with_g6_inconclusive_is_unsupported`; also a row of the wp5-attest criteria table (`docs/plans/2026-12-11-paper1-wp5-attest-gate-table-plan.md`).
3. **G6 case (ii), fewer than two drift blocks, cannot occur at the SELECTION attempt floor** (item 70, commit `1bfca70`): at 2 000 attempts (the floor of the DEV and replacement configs) the second half gives 10 blocks of 100; the case needs 398 attempts or fewer. Test: `tests/analysis/test_wp5_attest.py::test_case_ii_fewer_than_two_drift_blocks_cannot_occur_at_the_selection_floor`; same table row.
4. **`REHEARSAL_L7_NOT_APPLIED` names "4 base runs" also for DEV** (reviewer round-24 ruling C; container dry-run 2026-12-16, code branch `4b80715`). A rehearsal of a campaign frozen without a timing prior prints `REHEARSAL_L7_NOT_APPLIED: no frozen warm-up timeouts; rehearsal uses the 4 base runs` on stderr (`src/paper1/nvidia_commands.py:9246-9250`); for DEV (FAMILY_FIRST rule) the set has **3** base runs, so the count in the text is wrong for DEV. Stderr only; the selection and the ledger's `rehearsal_selection` are correct. Kept until the next release-file change (fixing it needs re-sync, G1 and a rebuild). With the timing prior (R6) the freeze binds warm-up timeouts and the line is **not** printed; if it appears at R7, the DEV freeze had no prior: stop (R6).

## 9. Decisions for the researcher (round 20: the reviewer's C.1 rulings, written in as proposals; the researcher's signature decides)

Each item gives the round-20 proposal (plan `:693`, C.1) and, where something stays open, the question.

1. **FINAL unconfirmed stop** (round 20, item 1): drop "wait when the cut run is FINAL"; one self-resolve per campaign including FINAL (§6 items 3, 6). The cut FINAL run stays PARTIAL and is never replaced (R1 §6.1 (c)).
2. **Balance** (round 20, item 2): keep the signed levels 26 / 33 / 53 / 60 / 79 USD (15.8 USD is needed to finish safely, §6C point 4 `:549`); the researcher's request of 2026-12-15 to lower the stop to 10 USD is **not adopted** (from 10 USD the margin would be about −5.8 USD, derived). Top-ups 53 USD about every 24 h; from about hour 84 the formula of §5.2, printed with each balance read; M1/M2 dropped. Round 22 (B (3)): the rounding order is accepted as drafted (round up to 5 USD, then cap at 53; §5.2).
3. **Who signs** (round 20, item 3): the operator session signs stage authorizations, cost approvals, `human-approvals.json` and closing authorizations within §3.3's table, each reported in chat with its SHA-256 (§6 item 16). Signer string, pilot 2's string and the code bindings: §6.1. Not delegated: P1, the WP5 re-sign record, the "go" that creates a pod, every top-up, any cap above §3.3. Round 22 (B (5)): the signer string is accepted (§6.1); the `supervisor_approval` sentence is written by the researcher himself into the blank line of §6.1 (no wording drafted by Claude Code).
4. **Pod creation and deletion** (round 20, item 4): creation always needs the researcher's "go" with the price. Deletion: the reviewer advises pre-authorization when R21 passes in full and the pod log bundle is copied to the Mac with matching SHA-256 (§6 item 17, §10 R22). Round 22 (B (6)): the researcher decides when signing P1 (accept §6 item 17, or keep deletion as his own step).
5. **Caps** (round 20, items 5–8): §3.3's cap table; each campaign has its own cost approval; L8.1's "worst-case expected" read as the cost-model expected. **Open for the reviewer:** §3.3 note A — the code runs both models' qualify in every campaign (production path `src/paper1/nvidia_qualification.py:3501-3511`, round 22), so DEV-3B probably repeats DEV's 2.6 h qualify and 3.25 h estimate; then no split of the signed 5.2 h / 5.3 h meets 1.5 × expected, the per-campaign caps become 3.9 h / 4.9 h, the expected rental about 137.2 h and the whole-rental cap 205.8 h. Recommendation: the code reading. Also §3.3 note B (USD rounded up so hours bind). Round 22 (B (1), (4)): qualify confirmed (production path `nvidia_qualification.py:3501-3511`); estimate only for the models with runs (`nvidia_commands.py:4748-4749`); interim caps 3.9 h / 4.9 h per campaign until the per-campaign cost-model table (to do); expected about 132.9–138.8 h; whole-rental cap 208.2 h; USD rounded up accepted.
6. **"Worst-case expected"** (round 20, item 5 (1)): closed — read as the cost-model expected (§3.3).
7. **Top-up cap** (round 20, item 6 (4)): 1.5 × (qualify of the named models + cost-model time of the named runs), computed at R14; pre-authorized up to 11.9 h; above that, ask (§3.3 rows 12–13).
8. **FINAL qualify, closing and replacement lines** (round 20, items 5 (3), 6 (5)): FINAL qualify 5.9 h, closing 1.8 h, replacement cost approval 10.0 h (§3.3 rows 11, 14, 16). The replacement qualify line (`MR_REPL_QUALIFY_*`, 5.2 h, row 10) is not in the ruling; it is derived by item 5 (2) — round 22 (B (2)): **5.2 h confirmed**.
9. **Main-rental code rehearsal** (round 20, item 9 → C.0): rehearse DEV (7B) only, with the round-20 set (§7 item 11; §6 item 18; §10 R7). The rehearsal fix changes a release file: re-sync, new descriptor, new pins, full G1 again, before the image build (plan `:691`). Round 22: the cap is 18 600 s / 11.5 USD by the signed rehearsal-cap record (expected 1.98 h; §3.3 row 4); constants `033d780`, re-sync `aee0083` (descriptor `b248208d…`); full G1 pending.
10. **§1.5 timing** (round 20, item 10): wait for the §1.5 line of the TRAIN-only report before the 7B freeze (after the pod is returned, so free) (§6 item 14, §8 item 12, §10 R26).
11. **Host change** (round 20, item 11): a host change after losing a pod always needs a new "go" (§4.15).
12. **Reviewer items 66–70** (round 20, item 12): closed. The schedule-hashes digest is confirmed (round 20 B.1, plan `:680`): `--expected-asset-manifest-sha256` = the SHA-256 that the FINAL copy's `manifest/export-inventory.json` records for `workload/manifest.json` (checked by `verify-copy`), not the release descriptor's digest and never re-hashed at that step (§10 R26).
13. **Deliberate GPU-probe check on the A100** (round 20, item 13): no extra step; §8 item 2 rewritten.

## 10. Rental-day sheet (appendix; order from pod creation to pod deletion, then the Mac)

Command groups: pilot guide steps (`C0`–`C13`), operator sections (`A`–`F`), the pinned R2 step names (`tests/test_rehearsal_contingent_stages.py:90-104`), and `mr-mac.sh` subcommands. "Rented" = the pod exists and bills. "Decides" = who decides at that step's stop point (op = the operator session under §6; R = the researcher). Throughout every collect: `mr-mac.sh spool-pull` about every 2 h, made by the timed loop of §10a (round 20), and `mr-mac.sh balance` + `progress` every 3 h by the session, each balance read printed with the §5.2 formula (§4.16–4.17, §5.1–5.2); the session updates `$MR_DIR/HANDOVER.md` after each step (§10b).

| # | Step | Command group | Rented | Decides at a stop | Cap / time source |
|---|---|---|---|---|---|
| R0 | Before the rental: image built and T9 passed; Task 16 (hash freeze, S11 timed); balance read and top-up to ≥ 79 USD; stock and price read; Mac free space ≥ 5 × export; low-balance e-mail set | C0; `mr-mac.sh creation`, `free-space` | no | R (top-up, e-mail are console actions) | §6C `:526`; plan `:374`; §3.4 items 1, 6, 8 |
| R1 | Create the pod (MCP, `minVcpuCountPerGpu` 20, no network volume), after the researcher's "go" with the hourly price | C1 | **yes (billing starts)** | R | pilot guide `:230-237`; setup cap 2.5 h `:318` |
| R2 | Machine checks (GPU name, `probe_vcpu` ≥ 16, RAM ≥ 64 GB, disk, `nofile` hard ≥ 2304); fail → terminate | C2, C3 | yes | op (terminate a failing pod), R informed | guide `:241-257` |
| R3 | Assets, weights, `REVISION`, signing helpers; storage-type condition N7 | C4, C4b | yes | R if the storage type differs | guide `:259-279`; setup cap |
| R4 | DEV: init, preflight, stage/install/sign qualify, `qualify`; **first server stop: unsealed receipt → stop before DEV** | C5, C6; `DEV.init … DEV.qualify` | yes | R | §3.3 row 2 (round 20); 6D.12 item 3 `:841` |
| R5 | DEV `estimate` (two replicates, seeds 1101/1102; d rules) | C7; `DEV.stage-estimate … DEV.estimate` | yes | R on `CAPACITY_REPLICATES_DISAGREE` | §3.3 row 3 (round 20); R1 §2 `:16-18` |
| R6 | DEV cost approval, `candidate-main`, approvals, main authorization, `freeze` (L6 feasibility report). **Timing prior (round 24, B.1):** first `mr-mac.sh push-prior` (copies the pilot-2 prior `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/timing-prior-001.json` to `/workspace/timing-prior/pilot2-timing-prior.json`, read-only; SHA-256 `e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7` checked on the Mac and on the pod; prints `TIMING PRIOR ON POD: SHA MATCH`); DEV preflight `gpu_name` = the prior's `NVIDIA A100-SXM4-80GB`; then `candidate-main` and `freeze` both with `--timing-prior "${MR_TIMING_PRIOR}"` (same file). A freeze without the prior (`NO_TIMING_PRIOR` on stderr) or a `feasibility-report.json` whose `timing` is not `TIMING_PRIOR` is a stop | C8; operator sheet G.1–G.2 (code branch `d62ca42`); `DEV.candidate-main … DEV.freeze` | yes | R on an L6 refusal or a prior mismatch; op signs under §6 item 16 (round 20) | run-limits L6 `:123`; run-limits operator addendum 2026-11-25 §3 and checklist; §3.3 row 5 |
| R7 | DEV code rehearsal (round 20, C.0): the round-20 set (§7 item 11); code cap 18 600 s / 11.5 USD (signed rehearsal-cap record, round 22); before signing the stage the operator prints the day's rate with the record's line (USD cap is 1.5 × worst up to 2.23 USD/h; the worst case fits in 11.5 USD up to 3.36 USD/h) | C8R pattern; the rehearsal step of the operator sheet and the R2 driver (C.0 point 4, to be written on the code branch) | yes | op on pass; **R on fail** (§6 item 18) | §3.3 row 4 (`nvidia_rehearsal.py:47-48` at `033d780`) |
| R8 | DEV collect (7B), spool on; unconfirmed stop → sheet F | `DEV.collect`, `stop-owned`, `verify`; `mr-mac.sh collect-start` | yes | op under §6 items 3–6, else R | §3.3 row 5: 56.0 h (round 20); expected 37.33 h (derived) |
| R9 | DEV-3B: init, preflight, qualify, estimate, `copy-calibration-from-dev`, `source-preflights`, candidate-main, approvals, freeze, collect, stop-owned, verify. **`candidate-main` and `freeze` with `--timing-prior "${MR_TIMING_PRIOR}"`** (the file R6 copied; SHA-256 checked again before `candidate-main`; same stop rules as R6; round 24, B.1) | `DEV_3B.*` (pinned order); operator sheet G.2 | yes | as R4–R8 (no rehearsal) | §3.3 rows 6–8: 19.3 h collect (round 20); expected 12.82 h (derived) |
| R10 | DEV and DEV-3B export; **admission-defect check per campaign**; Mac copy and `verify-copy` | `DEV.export`, `DEV_3B.export`; E.1 items 1, 6 | yes | op (one re-export), then R | DEV export cap 2.0 h `:323`; sheet E.1 `:211`, `:229-244` |
| R11 | Replacement campaign, only on a `CLIENT_TIMEOUT_CONFIRMED_STOP` loss (expected not to occur, §7 item 1) | sheet A | yes | rule | §3.3 rows 10–11 (round 20) |
| R12 | Mac: pre-FINAL gate — `coverage_gates_v4`, `h1b_scv1` (writes `MR_PRE_FINAL_GATE`) | E.1 item 3 | yes (pod idle) | rule (top-up if a cell fails) | 0.5 h expected `:309`; coverage 0.5 s world tree (E.3 `:271`) |
| R13 | Mac: 7B `fit-dev`; **`MU_HAT_USED_HAS_NULL` → stop before FINAL init** | C.1 (A.6 command) | yes (pod idle) | **R** | 230 s world tree (E.3 `:272`) |
| R14 | Top-up campaign if R12 names a failed cell: selection file, init, preflight, plain qualify, copies, candidate-main, freeze, per model `qualify --model` + `collect --model`, stop-owned, verify, export, defect check, copy, `verify-copy`; Mac: coverage again with `--topup-campaign-dir`, `fit-dev` again with the top-up flags | sheet B; E.1 item 3 | yes | rule; R4.4 / B.4 stops by rule | §3.3 rows 12–13: computed here; pre-authorized up to 11.9 h, above → R (round 20) |
| R15 | Mac: start the Gap 1/6B TRAIN-only report in the background (B = 2 000, `--workers 8`) | E.1 item 5 | yes (runs during FINAL) | none (not a gate); §1.5 stop at R26 | TO BE MEASURED (§3.4 item 2) |
| R15a | **Cost checkpoint after DEV** (round 20, C.2 (2)): report DEV and DEV-3B actual vs expected, re-project FINAL; ratio > 1.3 → stop and ask before FINAL init | §5.4 | yes (pod idle) | **R** if > 1.3 | §5.4 |
| R16 | FINAL: server restart at the DEV/FINAL boundary; init, preflight, stage/install/sign qualify, **plain `qualify` (A/B/C, both models)**, `copy-calibration` from DEV-3B, `source-preflights`, `name-dev-scenario-freezes`, `copy-e3-sizes-record`, candidate-main, approvals, main authorization, `freeze` | sheet C item 1; `FINAL.init … FINAL.freeze` | yes | R on any refusal | §3.3 row 14: 5.9 h (round 20); sample-size `:409` (restart) |
| R17 | **7B block:** `qualify --model main7b` → at once `collect --model main7b` (E3, E6); ratio or d stop → skip block, go on | sheet C item 2 | yes | rule (§6 item 10) | §3.3 row 15: 101.6 h (round 20); E3 58.4 + E6 3.4 h `:311` |
| R18 | **3B block:** `qualify --model external3b` → at once `collect --model external3b` (E5) | sheet C item 3 | yes | rule | E5 5.9 h `:311` |
| R19 | S6: `stage --scope closing` → install → sign → `closing-check` | sheet C item 4 | yes | R on refusal | §3.3 row 16: 1.8 h (round 20); S6 1.2 h `:311` |
| R20 | FINAL `stop-owned`, export, **admission-defect check**, Mac copy, `verify-copy`; FINAL inventory never printed | `FINAL.stop-owned`, `FINAL.export`; E.1 item 6 | yes | op (one re-export), then R | export reserve 3.0 h `:326`; 6D.12 item 1 d `:828` |
| R21 | **Last check before the pod is returned:** every campaign exported, defect check rc 0, every copy `verify-copy` PASS, spool verified (`mr-mac.sh verify-spool`); round 20: the pod log bundle copied to the Mac with matching SHA-256; round 28 C.1: `mr-mac.sh delete-check` exits 0 (expected campaigns from the ledgers: dev, dev-3b, final required, plus replacement and top-up when they have a ledger; each exactly one `verify-copy` rc 0; log lines written by `mr-mac.sh verify-copy-log`), and R22 only if it exits 0 | E.1 items 1, 6 | yes | R if any fails | sheet E `:207` |
| R22 | **Delete (terminate) the pod**; read billing later (the first read lags) | C13 | **yes → no** | op if R21 passes in full and the log-bundle SHA-256 match **and** the researcher accepted §6 item 17 at signing (round 22); else **R** | guide `:702`; rental-1 billing lag (stage-c README `:58`) |
| R22a | **Second copy** (round 20, C.2 (5)): the researcher copies every campaign copy to a second physical disk within 24 h of R22; not a pod gate | — | no | R | plan `:695` |
| R23 | Mac: **wp5-attest group 1 (7B): G1, G3-dry-run, G6, G4, G7** (after the pod is returned, before `freeze`) | E.2 | no | R on any refusal | E.3 `:273-277` (world tree) |
| R24 | Mac: WP5 decision (`wp5_gates`) | E.2 | no | rule | E.3 `:279` |
| R25 | Mac: `wp5-contract`: ELIGIBLE → dry run → **WP5 re-sign record (`docs/decisions/<date>-paper1-wp5-resign-values.md`, signed by the researcher only)** → write; else the UNSUPPORTED branch (no re-sign) | C.2 | no | **R signs the re-sign record** | C.2 `:176-195`; plan Q45 (a) `:327`, ruling `:337` |
| R26 | Mac: **wait for the TRAIN-only report's §1.5 line** (round 20, C.1 item 10); if it says `STOP_AND_ASK_BEFORE_FREEZE` → ask; `--expected-asset-manifest-sha256` = the FINAL copy's `export-inventory.json` digest of `workload/manifest.json` (round 20 B.1); `analysis.adapter schedule-hashes` and the sealed-FINAL inventory digest (`MR_FINAL_SCHEDULE_HASHES`, `MR_SEALED_FINAL_INVENTORY_SHA256`): sheet C.3 lines `sealed_final digest` and `analysis.adapter schedule-hashes` (item 68) | C.3; E.2 `:261`; §9 item 10 | no | R | — |
| R27 | Mac: 7B `freeze` (`--pre-final-gate` = the H1b report); μ̂ check must agree with R13 | C.3 | no | R on refusal or disagreement | C.3 `:197-203` |
| R28 | Mac: 3B `fit-dev` → **wp5-attest group 2: G1-3B** → `freeze-3b` (sheet C.4 lines, item 68); no eligible 7B kernel → `--external3b-not-frozen` | C.4; E.2 | no | rule; R on refusal | — |
| R29 | Mac: wait until the TRAIN-only report exists and is not empty | E.4 `:283` | no | none | §3.4 item 2 |
| R30 | Mac: `evaluate` (the single FINAL opening, logged once) → display | E.4 | no | R on refusal | E.4 `:281-287` |

Position of the WP5 re-sign record: **after the WP5 decision (R24) and before the 7B freeze (R27)**, after the pod is returned (sheet C.2 `:178`; plan round 11 point 4 `:373`). The two wp5-attest groups (R23, R28) both run after the pod is returned; the checks that can still change a pod action (pre-FINAL gate, μ̂, admission defects) run while it is rented (R10–R14, R20–R21) (sheet E `:207`).

**Inputs no command writes** (reviewer round-19 ruling item 68.3; the writer test `tests/test_operator_sheet_file_writers.py` `KNOWN_UNWRITTEN` holds only these):

| Input | Made by | Step |
|---|---|---|
| `qualify-authorization.json`, `human-approvals.json`, `main-authorization.json` of the replacement, top-up and FINAL campaigns | operator session: `stage` → `install_active_stage_manifest` → `p1_sign_auth` / `p1_sign_approvals`, as in DEV; signer per §6 item 16 and §6.1 (round 20) | R11 (replacement), R14 (top-up), R16 (FINAL) |
| `operator-cost-approval.json` of the replacement and top-up campaigns | operator session under §3.3 rows 11 and 13 (round 20) | R11, R14 (before `candidate-main`) |
| `prepared-assets-receipt.json` | operator session: `prepare-assets`, once per pod, before any `init-campaign` | R3 |
| `$MR_WP5_RESIGN_RECORD` | the researcher only (signed re-sign values record) | R25 |
| `$MR_FINAL_ARCHIVE`, `$MR_FINAL_COPY_RECEIPT` | copy step: FINAL export, Mac copy, `verify-copy` | R20 |

**Re-qualify (12-block addendum §1 item 2; round 33 C.4).** When a qualify of R4 (DEV), R9 (DEV-3B), R14 (top-up), R16
(FINAL) or a replacement campaign is refused with `BA_FIDELITY_OUT_OF_BOUNDS_*`, the operator runs
`mr-mac.sh requalify <reason>` once for that campaign: it records the attempt, stages `--scope qualify` with that campaign's
qualify cap from `mr-caps.env` (re-qualify rows of §3.3b), then the full 12-block qualify runs again and `host-screen` is
recorded (description only). The decision rests on the re-run alone; both reports are kept. A second refusal in the same
campaign: `mr-mac.sh requalify` exits 3 and the operator stops and asks the researcher (code branch `10aa46f`, sheet section H).

## 10a. Timed spool-pull loop on the Mac (round 20, C.2 (1)(i); proposed script, not yet on the code branch)

Purpose: the 2-hourly spool pull (§4.17) keeps running when the operator session stops. The loop is **outside the release** and belongs next to `mr-mac.sh` on the code branch (`docs/plans/2026-12-05-paper1-main-rental-scripts/mr-spool-pull-loop.sh`), with a dry-run test (`MR_DRYRUN=1`) like the other `mr-*` scripts (dry-run-before-pod rule). **Flagged for the code branch**; this record only proposes its text. It never writes on the pod, never runs the floor action, never reads or acts on the balance and never signs; it only calls `mr-mac.sh spool-pull` for the campaign named in `$MR_DIR/current-campaign` (written by the session at each campaign change) and logs the result. `mr-mac.sh spool-pull` already logs each pull, checks unit SHA-256, and prints the floor-action text when no unit was pulled for 12 h (`mr-mac.sh:52-73`); the loop leaves an `ATTENTION-*` file for the session or the researcher, who act on it.

```bash
#!/bin/bash
# mr-spool-pull-loop.sh - PROPOSED (P1 round 20, C.2 (1)(i)). Not in the release.
# Start:  caffeinate -ims nohup ./mr-spool-pull-loop.sh >/dev/null 2>&1 &   (on mains power)
# Stop:   touch "$MR_DIR/spool-pull-loop.stop"   (or kill the PID in $MR_DIR/spool-pull-loop.lock/pid; never pkill -f)
set -u
: "${MR_DIR:?}" "${MR_HOST:?}" "${MR_PORT:?}"
export MR_DIR MR_HOST MR_PORT
HERE=$(cd "$(dirname "$0")" && pwd)
EVERY=${MR_PULL_EVERY_S:-7200}
LOG="$MR_DIR/spool-pull-loop.log"
LOCK="$MR_DIR/spool-pull-loop.lock"
mkdir "$LOCK" 2>/dev/null || { echo "STOP: a loop already holds $LOCK"; exit 3; }
echo $$ > "$LOCK/pid"
trap 'rm -f "$LOCK/pid"; rmdir "$LOCK"' EXIT
while [ ! -e "$MR_DIR/spool-pull-loop.stop" ]; do
  cid=$(cat "$MR_DIR/current-campaign" 2>/dev/null || true)
  if [ -n "$cid" ]; then
    out=$(MR_CAMPAIGN_ID="$cid" "$HERE/mr-mac.sh" spool-pull 2>&1); rc=$?
    printf '%s campaign=%s rc=%s\n%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$cid" "$rc" "$out" >> "$LOG"
    [ "$rc" = 0 ] || date -u +%Y-%m-%dT%H:%M:%SZ >> "$MR_DIR/ATTENTION-spool-pull-failed"
    case "$out" in *"FLOOR ACTION"*) date -u +%Y-%m-%dT%H:%M:%SZ >> "$MR_DIR/ATTENTION-floor-action" ;; esac
  fi
  sleep "$EVERY"
done
```

Rules: while the loop runs, the session does not call `spool-pull` itself (one writer of `spool-pulls.jsonl`); for a FINAL campaign the log holds only what `mr-mac.sh spool-pull` prints (counts, rc, times; no member names, `mr-mac.sh:13-14`). The session checks the loop at each 3-hourly read (`ps -p "$(cat "$MR_DIR/spool-pull-loop.lock/pid")"`, last log line, `ATTENTION-*` files).

## 10b. Hand-over note `$MR_DIR/HANDOVER.md` (round 20, C.2 (1)(ii))

The session rewrites it after every step (atomic: write a temp file, then `mv`), so a new session can continue from it alone together with this record. Fields:

| Field | Example |
|---|---|
| updated (UTC) | 2026-…T…Z |
| pod: id, host, port, price of the day, created (UTC) | — |
| current step (§10 R-number) and campaign; `current-campaign` file content | R8, `nvidia-campaign-v4-dev` |
| last command run, its rc and log path | `paper1ctl collect …`, rc —, `logs/…` |
| **next command** (verbatim) | — |
| last balance read (USD, UTC) and the §5.2 formula line | — |
| top-ups done (UTC, USD; researcher's console action) | — |
| last spool pull (UTC, new units) and the loop's PID | — |
| self-resolves used per campaign (§6 items 3–4) | DEV 0, DEV-3B 0, FINAL 0 |
| files signed under §6 item 16 (path, SHA-256, reported in chat at UTC) | — |
| open stops / questions waiting for the researcher | — |
| cost checkpoint (§5.4) result, when done | — |

## 10c. When the operator session stops (round 20, C.2 (1)(iii))

What the researcher does:
1. Read the balance in the Runpod console. If it is at or below 33 USD, or the missed-read formula (26 + 2.19 × hours since the last read, §5.1) is reached: run the floor action from a terminal on the Mac — `mr-mac.sh stop-after-run "<reason>"` with `MR_DIR`, `MR_CAMPAIGN_ID`, `MR_HOST`, `MR_PORT` as in `HANDOVER.md` — and top up enough to cover the export (15.8 USD above the floor, §5.2).
2. Check the spool loop: `cat "$MR_DIR/spool-pull-loop.log" | tail`, `ATTENTION-*` files. If the loop is not running, start it (§10a); do not run a second one.
3. Start a new Claude Code session in the records or code worktree and tell it: read this record, then `$MR_DIR/HANDOVER.md`; continue from "next command". The new session re-reads the balance before any command and reports in chat what it found.
4. Do **not** delete the pod and do not start or stop campaign commands by hand beyond step 1; if no session can be started, keep topping up per §5.2 until one can, or ask the reviewer.

## 11. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
