# Workload pool: balanced partition assignment, 2026-11-10

**Status: SIGNED by the researcher in chat on 2026-11-11 ("Ký B2"): option B2 adopted. Category B: it changes how partitions and splits are realized.**

Required by `docs/decisions/2026-11-10-paper1-partition-acceptance-rule.md` §2: "If A2 or A3 still fails after the A1 remedy: stop, report the realized shares, and write a new decision record."

Evidence: `docs/evidence/workload-pool-precheck-2026-11-10/`. Nothing has been sealed, and no partition manifest exists.

## 1. What happened

R-a was applied as signed:

- 5 partition units above the 1 % cap (3,916 prompts) were excluded, a total of 121,734 prompts (31.1 %);
- 269,948 prompts remain.

A2 then failed on the remaining pool:

| Partition | Realized | Target ± 2 points |
|---|---|---|
| P1A | 0.4357 | 0.38–0.42 (fail) |
| VAULT-B | 0.1384 | pass |
| VAULT-P2 | 0.1554 | pass |
| VAULT-P3 | 0.1438 | pass |
| OPEN | 0.1267 | 0.13–0.17 (fail) |

The seed was not changed and the tolerance was not touched.

## 2. Diagnosis: the signed rule was mis-calibrated

The record proposed a 1 % cap and a ±2-point tolerance without checking that the two are compatible. Under whole-unit hash assignment, the spread of each share depends on the sum of squared unit sizes:

```
sd = sqrt(p(1−p) · Σ s_i²) / Σ s_i
```

With the kept units this gives about 1.79 points for P1A and 1.30 points for each 15 % partition. Under independence, all five partitions pass with a probability of about 0.43. The rule was likely to fail on any seed. This was an error in the proposal, not bad luck.

A3 has the same problem one level down. P1A will hold about 108 k prompts, so its 1 % cap is about 1,080 prompts. Nineteen kept units are larger than that, holding 34,515 prompts in total. Any of them that lands in P1A fails A3's cap.

## 3. Options

All options keep the following unchanged:

- no unit is ever split, so the leakage guarantee holds;
- no content or model output is used;
- the seed and shares are fixed.

**B1. Hybrid balanced assignment, A1 cap unchanged.**

How assignment works:

- Units of 100 prompts or fewer are assigned by `sha256(seed\x00id)`, exactly as now. This covers 68.4 % of kept prompts; the residual share spread is about 0.32 points for P1A.
- The 227 units larger than 100 prompts are placed largest first. Ties are broken by the hash. Each unit goes to the partition with the largest relative deficit, `(target·S − current) / target`.
- The same procedure is applied again inside P1A for TRAIN / SELECTION / FINAL / WARMUP.

For A3, a unit larger than 1 % of the P1A target is not eligible for P1A; it goes to a vault or OPEN.

- Cost: no further exclusion.
- Weakness: heavy-user units, up to 34.5 k prompts, go systematically to the vaults and OPEN. P1A and the vaults are then no longer exchangeable, because the vaults hold more heavy users.

**B2. B1 assignment, plus a cap that makes A3 hold automatically.** *(Recommended.)*

The A1 cap is replaced by c\*:

- c\* is the largest c with `c ≤ floor(0.004 · kept(c))`, where kept(c) is the number of prompts in units of size at most c, and 0.004 is 1 % of the P1A target of 40 %;
- the code computes c\* mechanically;
- for this pool c\* = 921.

Units above c\* are excluded and reported, as under R-a. On this pool:

- 29 units are excluded, a total of 161,375 prompts (41.2 %);
- 230,307 prompts remain.

All partitions stay exchangeable. Every unit is at most 1 % of P1A, so A3's cap holds by construction. B1's balancing then brings A2 and A3 to within about one unit size of target.

- Cost: 10 % more of the pool is excluded than under B1.
- Why it is still affordable: the pool stays far larger than any slice in the dataset plan needs.

**B3. Widen the tolerance (for example ±4 points). Rejected.**

It is chosen after seeing the realized shares, so it is post hoc. It also leaves A3 broken.

**B4. Re-draw the seed. Prohibited** by the signed rule.

## 4. Proposed acceptance after the amendment

A2 and A3 stay at ±2 points and are checked by the same code path. The code path is extended as follows:

- `check_acceptance` gains the c\* rule (B2) and balanced assignment, with tests on synthetic heavy-tailed fixtures;
- `seal_partitions` writes the assignment method and c\* into `pool-manifest.json`.

If A2 or A3 still fails after this amendment, the work stops again and is reported.

## 5. Also recorded (no decision needed)

- **C-2 recall.** The headline interval of [0.99999, 1] comes from 340,567 pairs inside one template cluster. The informative figures are the 155 pairs outside it: 0 missed, Clopper–Pearson lower bound 0.976, optimistic because the pairs are not independent. Report it this way in any write-up.
- **Character of the excluded units.** The 100 k unit is the Midjourney template chain. The other excluded units are heavy users (2–303 IPs). The pool therefore under-represents both templated generation requests and heavy API-style users. This is a property of the workload and must be stated in Paper 1's threats to validity.

- **Meaning of "real workload".** Excluding 31 % (B1) to 41 % (B2) of the English first-turn pool changes what "real workload" means. Paper 1's real-prompt workload is the WildChat pool after excluding templated generation chains and heavy-user units. The exclusion is concentrated in the 1024 bin. This is added to the design's risks table (`docs/specs/2026-11-09-paper1-workload-dataset-design.md`, "Pool exclusion"), must appear in the paper's threats to validity, and **goes to the supervisor together with Track S**.

## 5a. Selection rule (pre-declared before the feasibility check)

Written 2026-11-11 00:10 MSK, before any per-L-bin count was computed. It was requested by the researcher in the parent session ("Yes, send the check").

The researcher had already written "Ký B2" in this session. That signature now stands **subject to this rule**: if the rule selects B1, the choice goes back to the researcher.

**Fixed inputs:**

- L-bins: `L_BINS` as frozen in the implementation plan (Task 6), inclusive edges on `l_tokens`: 32:[24,42], 64:[48,85], 128:[96,170], 256:[192,341], 1024:[768,1365], 2048:[1536,2730], 4096:[3072,5461].
- Split shares: TRAIN / SELECTION / FINAL / WARMUP = 30/30/30/10. Split seed: `paper1-p1a-v1`. Partition seed: `paper1-pool-v1`.
- MIN_PROMPTS = 64.

**Procedure.** For each option, dry-run the full assignment in memory: partitions first, then the four splits inside P1A.

- Write no manifests and touch no vault path.
- B1: drop the units above the 1 %-of-pool cap (as in R-a). Then assign partitions with hybrid balancing; units larger than 1 % of the P1A target (0.004 × kept prompts) are not eligible for P1A.
- B2: drop the units above c\*, then assign partitions with hybrid balancing.
- Both options: the splits inside P1A use hybrid balancing with the split shares.
- The assignment code is an independent scratch implementation of §3. It will be cross-checked against the production `balanced_assign` once that code lands.

**Measure.** For each L-bin, count the P1A prompts in TRAIN, SELECTION and FINAL. A bin is *feasible* under an option if all three counts are at least 64.

**Rule:**

- Choose B2, unless some L-bin is feasible under B1 but not under B2.
- In that case choose B1, and record the vault/P1A non-exchangeability as a limitation.
- Bins infeasible under both options do not affect the choice. They follow the existing EMPTY-cell rules.

**Scope.** The check is at L-bin level only, because family labels do not exist yet. (family × L-bin) cells may still be thinner than the L-bin totals.

**Data used.** The check uses only `l_tokens` and assignment counts: no prompt text, no model output, nothing from FINAL beyond counts.

## 5b. Feasibility check result (2026-11-11)

Evidence: `docs/evidence/workload-pool-feasibility-2026-11-11/` (counts JSON, the scratch script, SHA256SUMS).

- Inputs: pool sha `ff42b7913450…`, clusters sha `751af7d482f4…`.
- Environment: `.venv-workload`, with the pinned-pyarrow guard on.
- Data read: only `l_tokens` and assignment counts.
- Nothing was written outside the scratchpad and this evidence folder.

P1A prompts per L-bin and split, and excluded prompts per L-bin:

| L-bin | B1 TRAIN | B1 SELECTION | B1 FINAL | B1 excluded | B2 TRAIN | B2 SELECTION | B2 FINAL | B2 excluded |
|---|---|---|---|---|---|---|---|---|
| 32 | 6,550 | 6,755 | 6,808 | 7,003 | 6,128 | 6,255 | 6,454 | 9,374 |
| 64 | 8,136 | 7,809 | 8,542 | 12,270 | 7,309 | 6,901 | 6,915 | 18,799 |
| 128 | 4,194 | 3,856 | 4,172 | 11,762 | 3,196 | 3,135 | 3,456 | 20,544 |
| 256 | 2,718 | 3,357 | 2,703 | 4,034 | 2,158 | 2,256 | 2,233 | 9,685 |
| 1024 | 1,527 | 1,355 | 1,453 | 40,599 | 1,086 | 1,239 | 1,179 | 43,327 |
| 2048 | 818 | 942 | 847 | 1,697 | 683 | 776 | 836 | 3,717 |
| 4096 | 340 | 384 | 369 | 586 | 258 | 283 | 292 | 1,382 |
| outside all bins | | | | 43,783 | | | | 54,547 |

| | B1 | B2 |
|---|---|---|
| Unit cap | 3,916 (1 % of pool) | 921 (c\*) |
| Excluded prompts | 121,734 | 161,375 |
| Kept prompts | 269,948 | 230,307 |
| P1A prompts | 108,000 | 92,060 |
| Units not eligible for P1A | 19 units, 34,515 prompts | 0 |
| Partition shares (P1A / B / P2 / P3 / OPEN) | 0.4001 / 0.15 / 0.15 / 0.1499 / 0.1499 | 0.3997 / 0.1499 / 0.1499 / 0.1503 / 0.1503 |
| Split shares in P1A (TRAIN / SEL / FINAL / WARMUP) | 0.3003 / 0.3003 / 0.2994 / 0.0999 | 0.2994 / 0.2994 / 0.3005 / 0.1006 |
| Largest P1A unit; A3 unit cap held | 1069; True | 721; True |

**Result.**

- All 7 L-bins are feasible under both options.
- No bin is feasible under B1 but not under B2, so the §5a rule selects **B2**.
- The thinnest bin is 4096: B2 TRAIN has 258 prompts and B1 TRAIN has 340. With five families, some (family × 4096) cells may still fall below 64. This is decided only after labelling, under the EMPTY-cell rules.
- The exclusion is concentrated in the 1024 bin (about 40–43 k prompts), which is consistent with the Midjourney template.

**Correction to §3.** §3 says A3's unit cap holds "by construction". That is only approximate. c\* is bounded by 1 % of the P1A *target*, while A3 is checked against the *realized* P1A count. If P1A lands slightly below target, the cap can drop to c\* − 1. The production code therefore checks A3 explicitly, and an A3 failure stops sealing. On this pool, the largest P1A unit is 721 prompts against a realized cap of 920, so A3 holds.

**Cross-check.** The production `check_acceptance` (Task 4d), run dry on the real pool on 2026-11-11, reproduced these numbers exactly:

- c\* = 921;
- 161,375 prompts excluded;
- P1A = 92,060 prompts;
- A2 and A3 pass;
- assignment digest `c7e43f5a…`.

These figures come from an independent scratch implementation. The production `balanced_assign` (Task 4d) must reproduce the B2 partition and split shares before sealing.

## 6. Sign-off

- Researcher: 2026-11-11, chat "Ký B2" (subject to the §5a pre-declared feasibility rule, which selected B2 on 2026-11-11; confirmed by sealing, chat "Niêm phong", 2026-11-11) — option **B2** (hybrid balanced assignment, small-unit threshold 100 prompts; fixed-point cap c\* from 1 % of the P1A target; tolerance ±2 points unchanged; seed unchanged).
- Signed after the R-a dry run was reported (shares known); B2 does not use the seed's realized shares to choose any parameter — the threshold 100 and the 0.004 factor were stated before any B2 run.

## Sealing record (2026-11-11 00:25 MSK)

Sealed with `seal_partitions` (option B2) into `data/processed/pool-v1/partitions/`, after the researcher wrote "Niêm phong" in chat. Files are write-once and set read-only.

**Inputs:**

- `pool.parquet`: `ff42b791345051b332b85697c10b840bc315430919d5be717d9cd32f18169f05`
- `clusters.parquet`: `751af7d482f4d5ec39e1ac00bfa625fa160a0fb084ef68b4b93144ff88666e18`
- WildChat revision: `7d6490e462285cf85d91eabea0f9a954fbddcd1f`
- Content digest (unit_id, text): `a7eef7098969fa7c65d94ea809b400e5be99b46046e3f2f0cc12d92fdaeb514a`
- pyarrow 26.0.1

**Outputs:**

| File | Prompt units | SHA-256 |
|---|---|---|
| `pool-manifest.json` | | `6734830e15ff671fdf00bcbe9e4b84a7df36d42f768acf415e323a6da477d804` |
| `P1A.json` | 92,060 | `a80926f74de3e0da6bb68489055362e8ee37f09af5e95cf725928eddf6302f1a` |
| `VAULT-B.json` | 34,522 | `feac5de2014b60655a7745d61f07db7c2c039a8c097252a3ee2539e3200e43f1` |
| `VAULT-P2.json` | 34,517 | `96b14e6f675eaa2b4b8cfd99d058713b40ec22c8692fb4651448d961cfc47eed` |
| `VAULT-P3.json` | 34,604 | `84200aa774e80c0634e55d096b17fe6f535e0dda58690633238e31a22edc8588` |
| `OPEN.json` | 34,604 | `680424613042141d6ba5f71e50beb7cd1fad06bd346b4183c8b6960e131c4411` |
| `excluded-units.json` | 161,375 | `b1467aa57d13920b842b9a428f139094198b622d7658b9127bcdef40f7a4d6e1` |
| `acceptance-report.json` | | `669b86874f150c71683f65af0cb28e5aebcf0569251dde97982610b585285a72` |

**Acceptance:**

- c\* = 921.
- Realized shares: P1A 0.3997, VAULT-B 0.1499, VAULT-P2 0.1499, VAULT-P3 0.1503, OPEN 0.1503.
- A2 and A3 pass.

**Post-seal checks (verified by running):**

- Every partition manifest's SHA-256 matches `pool-manifest.json` (`load_partition_ids`).
- The partitions are pairwise disjoint and disjoint from the excluded set.
- Together they cover the pool exactly.
- No `user_key` and no near-duplicate cluster spans two partitions.

**Code binding (2026-11-11).** The sealing code is committed as `5305131befc5bc7e978c7c70f5071142e6925065` on branch `feature/paper1-workload-pool`. A re-seal from that clean commit reproduces all partition manifests, `excluded-units.json` and `acceptance-report.json` byte-for-byte; `pool-manifest.json` differs only by the added `code_commit` key. Evidence: `docs/evidence/workload-pool-seal-binding-2026-11-11/`.
