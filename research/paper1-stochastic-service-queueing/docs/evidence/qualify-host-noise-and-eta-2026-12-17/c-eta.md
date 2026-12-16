# Round 30, C.1–C.5: L6 ETA caps (2026-12-17)

Worktree `.worktrees/paper1-main-campaign-code`, branch `feature/paper1-main-campaign-code`. Paths relative to
`research/paper1-stochastic-service-queueing/` unless absolute. Release untouched: `environment/nvidia/release.json`
SHA-256 `b248208d…`; `git diff HEAD~1 --name-only` has no path under `src/paper1`, `environment/nvidia`, `outputs/releases`;
`mr_checks.py` is not in release.json. P1 not edited.

Commit **`cf87ac0`** — `docs/plans/2026-12-05-paper1-main-rental-scripts/mr_checks.py` (+`l6_collect_cap_hours`, CLI
`l6-cap`) and `tests/test_main_rental_checks.py` (+16 tests).

Tests (verified by running): `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:.:tests <venv>/pytest -q --tb=short -p no:cacheprovider
--basetemp=/private/tmp/p1-pytest-eta-<ts> tests/test_main_rental_checks.py tests/test_main_rental_spool_loop.py`
- red (new tests, before the code): 16 failed, 30 passed (test_main_rental_checks.py only)
- green: **58 passed** (both files); also `test_main_rental_delete_check_wiring.py` + `test_main_rental_caps.py`: 7 passed
- ruff check (both files) clean after one import-sort autofix; `git diff --check` clean.
- `graphify update .` did not run (rc 127); graph not refreshed.

Scripts used for the numbers (scratchpad, read only, release functions): `r30/eta_iii.py`, `r30/wd_sums.py`,
`r30/wd_runs.py`, `r30/table.py`. Pilot-2 inputs read: `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/estimate.json`
(capacities, eta_estimate), `qualification/skeletons.json` (offset counts only), `qualification/capacity-main7b.json`,
`qualification/preflight-report.json` (gpu_name). No prompt, text, or FINAL file opened.

---

## C.1 / C.5 code: `l6_collect_cap_hours`

```
cap_h = max(table_cap_h, ceil_0.1h( 1.02 × (eta_upper_s + Σwarmup_s + Σdrain_s) / 0.70 / 3600 ))
verdict = OK if cap_h ≤ ceiling_h else ABOVE_CEILING_ASK
```
- Rounds to 6 decimals before the ceiling, so an exact 61.2 h (float 61.2000000001) is not bumped to 61.3.
- At cap = formula value, L6 share = 0.70/1.02 = 0.686 (2 % margin; the ETA is fixed in estimate.json and W+D is
  deterministic for the same inputs, so freeze recomputes the same total; the margin covers rounding and the USD side).
- Tests: table wins; ETA wins (61.2 exact); round-up (61.2146 → 61.3); factors (70 h → 102.0, constants L6_MARGIN 1.02,
  L6_MAX_SHARE 0.70); exactly at ceiling (table = 87.5 and formula = 87.5) → OK; above (87.51 → 87.6, and table 88.0)
  → ABOVE_CEILING_ASK; reading (i) DEV 74.5 / DEV-3B 27.3 h; bad input (negative, NaN, inf, bool, str) → L6_CAP_INPUT_INVALID;
  CLI with arguments, with a feasibility report, missing inputs (exit 2), computed W+D (DEV 10.515 h with the pilot-2
  prior and λ̂; GPU mismatch → L6_CAP_GPU_MISMATCH, exit 2).

CLI: `python3 mr_checks.py l6-cap <campaign>/estimate.json <table_cap_h> <ceiling_h> <source> [--rate R]`; prints JSON
(eta, warm-up, drain, source, cap_h, max_seconds, max_usd = cap × rate rounded up to 0.1 USD, verdict); exit 0 OK,
3 ABOVE_CEILING_ASK, 2 invalid. Sources of Σ warm-up / Σ drain:
- `--warmup-s S --drain-s S` (ARGUMENTS);
- `--feasibility-report F` (FEASIBILITY_REPORT; reads `sum_expected_warmup_s`, `sum_expected_drain_s`);
- `--timing-prior P --campaign-config T` (COMPUTED_TIMING_PRIOR): the release functions freeze uses
  (`compute_warmup_timeouts`, `build_feasibility_report`) on the config's runs, the prior, λ̂ of
  `<campaign>/qualification/capacity-<model>.json` (status RESOLVED), gpu_name of `qualification/preflight-report.json`
  (must equal the prior's; else freeze refuses FEASIBILITY_NO_TIMING_SOURCE). Needs `paper1` importable (pod /opt/paper1).

**Which source exists at that point (after estimate, before candidate-main): only arguments or the computed one.**
No feasibility report exists yet: candidate-main publishes `feasibility-report.json` only on success
(`environment/nvidia/prepare-operator-inputs.py:647-701`; on an L6 refusal `prepare_candidate_main_manifest` raises
before `_publish_output_directory`, `src/paper1/nvidia_commands.py:8610-8611`); freeze writes
`feasibility-report.refused.json` only on its own refusal (`nvidia_commands.py:8867-8875`), i.e. after the cost approval
is signed. So the operator line on the pod is the computed form, e.g. for DEV:
`python3 mr_checks.py l6-cap "$CAMP/estimate.json" 56.0 87.5 --timing-prior "$MR_TIMING_PRIOR" --campaign-config "$CAMP/manifest/nvidia-campaign-v4-dev.toml" --rate <day's rate>`
(suggestion for the P1 R6 text; the sheet and the driver were not changed). The feasibility-report source serves a
re-check after a refused freeze.

## C.2 Can the cost approval be signed after estimate.json and before candidate-main? **Yes; nothing blocks it.**

Read from code:
1. The cost-approval file is read **only** by `candidate-main`: flag `--cost-approval` required
   (`prepare-operator-inputs.py:2253`), loaded and checked at `:607-629` (campaign_id, `operator_cost_approved`,
   `approved_by`, `max_seconds`, `max_usd`, `hourly_rate_usd` required for v4 at `:628-629`). Its max_seconds/max_usd go
   into `prepare_candidate_main_manifest` (L6, `:647-660`) and into `approvals.request.json` and
   `main-authorization.request.json` (`:663-689`).
2. No other reader: `grep operator-cost-approval|cost_approval|cost-approval` over `src/`, `environment/nvidia/*.py|*.sh`
   and the main-rental scripts finds only `prepare-operator-inputs.py:597, 2253` (and the R2 driver). `init-campaign`
   (`:976`, `:1615`) does not read it. Stage authorizations are separate stage manifests with their own
   `--max-seconds/--max-usd` (`stage`, `:482-546`, parser `:2240-2248`).
3. The estimate stage does not bind it: `estimate` uses its **stage** authorization's max_seconds/max_usd only for
   `eta_estimate.within_budget` (`nvidia_commands.py:5136-5145`), which refuses only under the test hook
   `enforce_eta_budget`; pilot 2 wrote `within_budget: false` and went on.
4. `freeze` reads max_seconds/max_usd from the signed approvals (`human-approvals.json`, `nvidia_commands.py:8779-8790`;
   runtime hooks first, but the production runtime-config has no max_* keys — pilot-2 `manifest/runtime-config.json`
   keys checked) and recomputes L6 through the same `prepare_candidate_main_manifest`.
5. Order in the procedure: P1 §10 R5 (estimate) → R6 (cost approval, candidate-main, approvals, main authorization, freeze);
   sheet G.2 (`docs/plans/2026-12-09-paper1-main-rental-operator-sections-plan.md:397-404`); the R2 driver writes the
   cost approval inside `freeze()` after `estimate()` (`tests/t3_fake_vllm/rehearsal_three_campaigns.py:750-770`).

Caveats (inferred): (a) `candidate-main` refuses an existing `--output-dir` (`prepare-operator-inputs.py:601-602`); a
refusal publishes nothing, so a retry with a new cost approval can reuse the same dir; after a **successful** candidate-main,
a changed cap needs a new output dir and new signatures. (b) USD side: L6 also refuses on `expected_total_usd >
0.70 × max_usd` (`nvidia_feasibility.py:407-408`) with the cost approval's own rate; max_usd = cap_h × that rate rounded
up keeps the USD share ≤ the seconds share. If the day's rate differs from 2.19, pass `--rate`.

## C.3 / C.4 table

Definitions. Cost-model collect expected E (P1 §3.2/§3.3). W+D = Σ expected warm-up + Σ expected drain from the
release's `compute_warmup_timeouts` with the pilot-2 prior (`tests/data/pilot2-timing-prior.json`, SHA e5a7d6b6…) and
pilot-2 λ̂ (main7b 1.52541, external3b 2.42281 rps) over the **whole config table** (as freeze does, see finding F1).
DEV 10.515 h and DEV-3B 1.692 h reproduce round-24 B.3.
- ETA (i) = 1 200 s + 1.5 × (E − W+D)   [variable = collect − warm-up − drain]
- ETA (ii) = 1 200 s + 1.5 × 0.52079 × E   [pilot-2 probe variable 15 274.6 s / main collect 29 329.6 s]
- ETA (iii) = `estimate_campaign_eta_from_probes` called as the estimate command builds its inputs
  (`nvidia_commands.py:5093-5143`): closed-loop + sequential attempt budgets summed per model / λ̂_cap of that model;
  open-loop last offset = last cumulative unit increment (`nvidia_workload.unit_increments`, same stream as the skeleton,
  incl. `reuses_arrival_schedule`) / (ρ × λ̂), E4 via `map_e4_integrated_intensity`; + 60 s each; ETA = 1 200 + 1.5 × variable.
  **Check: on the pilot-2 config (`analysis-extract-001/manifest/nvidia-campaign-v4-pilot.toml`) it reproduces pilot 2's
  recorded variable 15 274.6 s and upper 24 111.9 s exactly.**
- Limit (current cap) = 0.70 × cap − W+D (largest ETA L6 accepts). Ratio = ETA / limit (> 1 = refused).
- Proposed ceiling (reviewer's way) = ceil_0.1h((1.25 × ETA(i) + W+D) / 0.70).
- C.1 cap = max(table, ceil_0.1h(1.02 × (ETA + W+D)/0.70)) for each reading.

| Campaign | L6 applies? ETA used by code | Cap now h | E h | W+D h | ETA (i) / (ii) / (iii) h | Limit now h | Ratio (i) / (ii) / (iii) | C.1 cap at (i) / (ii) / (iii) h | Ceiling (i) ×1.25 h |
|---|---|---|---|---|---|---|---|---|---|
| DEV | yes; estimate.json ETA | 56.0 | 37.33 | 10.515 | 40.56 / 29.50 / **31.43** | 28.68 | 1.41 / 1.03 / **1.10** | 74.5 / 58.4 / 61.2 | **87.5** (191.7 USD) |
| DEV-3B | yes; estimate.json ETA | 19.3 | 12.82 | 1.692 | 17.03 / 10.35 / **9.37** | 11.82 | 1.44 / 0.88 / **0.79** | 27.3 / 19.3 / 19.3 | **32.9** (72.1 USD) |
| FINAL | yes, but **ETA = 0** (NO_ESTIMATE): W+D only | 101.6 | 67.7 | 3.770 | 96.23 / 53.22 / 99.97* | 67.35 (code: share 0.037) | 1.43 / 0.79 / 1.48 (hypothetical) | with ETA 0: 101.6 | 177.3 (388.3 USD) — **not recommended** |
| top-up (pre-auth. max) | only with a prior; **ETA = 0** | ≤ 6.0 | ≤ 4.0 | 3.147 (all 20 table runs) | 1.61 / 3.46 / 13.91* | 1.05 (code: share 0.524 at 6.0) | n/a in code | with ETA 0: max(1.5 × named, **4.6**) | 7.4 — **not recommended** |
| replacement | yes with a prior; **ETA = 0** | 10.0 | 6.63 | 0.540 (all 9 table runs) | 9.47 / 5.51 / 9.91* | 6.46 (code: share 0.054) | n/a in code | with ETA 0: 10.0 | 17.7 — **not recommended** |

\* (iii) for FINAL, top-up and replacement is hypothetical: `estimate` is refused for them
(`nvidia_commands.py:v4_estimate_models` FINAL `:6152-6157`, top-up `:6134-6139`, replacement `:6140-6145`;
`v4_estimate_refusal` `:6110-6120`; sheet `:82`, `:115`, `:181`), and `copy-calibration` does not copy estimate.json
(`CALIBRATION_FILE_PATTERNS`, `prepare-operator-inputs.py:1978`). With no closed-loop run the code passes no budgets and
`estimate_campaign_eta_from_probes` falls back to 1 000 attempts per model (`nvidia_calibration.py:729-730`), +0.30 h in
FINAL's (iii); top-up/replacement (iii) count the whole table, not the selection.

L6 in FINAL / top-up / replacement (read from code): freeze and candidate-main run L6 for every campaign
(`prepare_candidate_main_manifest`, `nvidia_commands.py:8583-8611`). `load_estimate_eta_upper_seconds` returns None when
`<campaign>/estimate.json` is absent (`nvidia_feasibility.py:310-327`, ruling R3), freeze prints `NO_ESTIMATE`
(`nvidia_commands.py:8593-8595`) and the total is W+D only (`build_feasibility_report`, `:370-373`). Without
`--timing-prior` there are no rows and the total is 0 (timing NONE): L6 cannot refuse. Sheet lines today: top-up
candidate-main `:137` and replacement `:70` carry no `--timing-prior`; FINAL `:157`/`:164` defer to P1 (round-30 D(2)
says prior for FINAL and replacement, top-up only if its cost approval covers warm-up).

### Recommendation on the C.3 ceilings (pushback, criterion stated)
The C.1 formula with the ETA the code actually uses (0 for these three) can never exceed today's caps for FINAL (5.5 h
vs 101.6) or replacement (0.8 h vs 10.0). A reading-(i) ceiling of 177.3 h / 17.7 h would pre-authorize caps that no
L6 check needs; it raises the signed worst-case spend (+75.7 h, +165.7 USD for FINAL) for nothing L6 enforces.
Proposal: **FINAL ceiling = 101.6 h, replacement ceiling = 10.0 h (unchanged); C.1 is applied with ETA = 0 and
will return the table value.** If the researcher still wants an ETA-based guard for FINAL (the cost model's 67.7 h vs
101.6 h is the real exposure), that is L8.1/§5.4 (cost checkpoint, ratio > 1.3 → ask), not L6.

### Finding F1 (inferred from code, not run): L6 of top-up and replacement sums the whole config table
freeze builds the L6 rows from `expand_runs(phase_cfg)` (`nvidia_commands.py:8573`), the full config table (top-up 20
runs, replacement 9); the selection files restrict only collect (`:9204-9214`). With the prior:
- top-up total = 3.147 h whatever the selection → cost approval must be ≥ 1.02 × 3.147 / 0.70 = **4.6 h**
  (L6 itself: ≥ 4.50 h). P1 row 13 (1.5 × named runs, ≤ 6.0 h) can be lower for a small selection (e.g. one cell
  ≈ 1 h → 1.5 h) → `FEASIBILITY_TOTAL_SECONDS`. Per-run ratios over all 20 runs pass (min warm-up 2.31, drain 6.41).
  Proposed top-up rule: cap = max(1.5 × named runs, 4.6 h), pre-authorized up to 6.0 h (fits: 4.6 ≤ 6.0).
  Without the prior (sheet `:137` today) nothing changes.
- replacement total = 0.540 h → 0.8 h ≪ 10.0 h; no effect.

## C.5 Whole-rental cap and §5

Planned stage caps (P1 §3.3 rows 1–9, 14–17; sum now 214.9 h / 471.4 USD) with the new rows 5 and 8 at their ceilings
(the most the operator can sign without asking), other rows unchanged:

| Variant | Row 5 DEV | Row 8 DEV-3B | Row 15 FINAL | Planned sum h | USD (h × 2.19 rounded up) |
|---|---|---|---|---|---|
| now | 56.0 | 19.3 | 101.6 | 214.9 | 471.4 (row sum) |
| **proposed (FINAL unchanged)** | 87.5 | 32.9 | 101.6 | **260.0** (+45.1) | **569.4** (row sum 570.2) |
| reviewer-style FINAL ceiling | 87.5 | 32.9 | 177.3 | 335.7 | 735.2 |
| round-28 method (208.2 + deltas) | 87.5 | 32.9 | 101.6 | 253.3 | 554.8 |

Contingent rows 10–13 unchanged: 27.1 h / 59.5 USD (top-up floor 4.6 h fits inside 6.0 h). Expected stays 132.9–138.8 h
(≈ 291–304 USD); expected / whole-rental cap at the upper bound = 138.8 / 260.0 = 0.53 (was 0.67). Note: "whole-rental
cap = sum of stage caps" replaces P1 §3.3 item 7 (6) "1.5 × expected" — a rule change to write into P1, not a number
change only. `mr-caps.env` (`MR_DEV_COST_*`, `MR_DEV3B_COST_*`, `MR_RENTAL_CAP_*`) and `tests/test_main_rental_caps.py`
change with P1, not now.

§5 (read at `.worktrees/paper1-v4-run-limits/…/2026-12-15-paper1-main-rental-pre-authorization.md:189-239`):
**no number changes.** §5.1 levels (79 / 60 / 53 / 33 / 26 USD, missed-read floor 26 + 2.19 × h) are signed constants;
§5.2 top-up = min(53, ceil_5(R × rate × 1.1 + 33 − B)) uses R = **expected** remaining hours, and the worked example
uses expected bases 131.3 / 137.2 h; §5.4 uses expected collect 37.33 / 12.82 h and FINAL 73.8 h. None uses a cap.
Correction to round 25 C (a) ("balance and top-up figures rise"): under §5 as written they do not; only the cap rows
and the whole-rental cap (USD) rise. Worst-case exposure (spend up to the whole-rental cap) rises from 456.0 to 569.4 USD;
the balance rule caps the loss by reads, not by caps.

## Read vs inferred
- Verified by running: pilot-2 ETA reproduction (exact); (iii) for all five configs; W+D per campaign and per run; the
  C.1 arithmetic; tests.
- Read from code: C.2 items 1–5; NO_ESTIMATE path; estimate refusals; copy list; selection not applied at freeze (F1).
- Inferred, not run: that freeze of a top-up/replacement with a prior refuses at a small cap (F1); A100 main-rental λ̂
  and therefore the real ETA — (iii) uses pilot-2 λ̂; the real values come from the pod's estimate.json. The sample-size
  record says the estimator understates closed-loop/sequential runs (`:897`); (iii) is what L6 will see, not the true time.
- Per-cell probe rates: the v4 estimate path has none; it uses one λ̂_cap (= μ̂(16)) per model
  (`nvidia_commands.py:4955`, `:5090-5092`). Both models have a pilot-2 λ̂; **no cell lacks a rate**.
