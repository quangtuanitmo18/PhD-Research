# Three-campaign rehearsal, batch plan (iii) R2 run 2, local T3 fake engine, 2026-12-10/11

**Verdict: STOPPED. The pass rule of the R2 run 2 brief is not met.**

What passed:
- **D5 is fixed.** FINAL plain `qualify` now passes (`QUALIFIED`, 1 031 s).
- DEV and DEV-3B ran end to end on the new interim release: 44 + 20 planned runs COMPLETE, export and `verify-copy` PASS.
- The whole pod side ran in the installed (non-editable) layout, the way the image runs it.

Two new findings stop the rest:
- **D7 (production code, real defect, not fixed): blocks FINAL collect and the top-up collect.**
  - `qualify --model` refuses `RUNTIME_CONFIG_KEY_NOT_ALLOWED: ['dev3b_scenario_freeze_path', 'dev_scenario_freeze_path']`. This happens in FINAL (both models) and in the top-up.
  - Cause: `prepare-operator-inputs.py name-dev-scenario-freezes` writes these two keys into `manifest/runtime-config.json` (`environment/nvidia/prepare-operator-inputs.py:1973-1976`).
  - The allow-list at the end of `nvidia_commands.validate_v4_runtime_config` does not contain them (`src/paper1/nvidia_commands.py:832-838`).
  - The same validator is also called (inferred from reading) by:
    - `_run_collect_cmd` (`nvidia_commands.py:8882`), so even a qualified block would be refused there;
    - `_run_closing_check_cmd` (`:5376`), so S6 would refuse too.

    The replacement campaign seats the DEV freezes the same way (`prepare-operator-inputs.py:1968`), so its `qualify --model` would refuse too (inferred; not reached).
  - Not reached:
    - FINAL sealed collect (E3/E6/E5), the FINAL-start ratio and stop-owned after a collect;
    - a real S6 `closing-check` (it refused `AUTH_IS_NONE` because there is no collect);
    - the FINAL export and `verify-copy`;
    - the top-up collect and its export.
- **D6 (production path, for a ruling; not fixed): a stalled request does not give the replaceable loss.** The forced loss of a DEV OPEN-DEV SELECTION run (stall past the client timeout) did not end as PARTIAL `CLIENT_TIMEOUT_CONFIRMED_STOP`. Instead:
  - the run ended as an **unconfirmed stop**: PARTIAL `BUDGET_CEILING_EXCEEDED`, `unconfirmed_stop_reason` `CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST`, `cancelled_count` 1, `timed_out_count` 0;
  - the resume was refused with `UnconfirmedStopError`;
  - DEV was left with 15 runs not run.

  So the replacement campaign (record 1 §6.1 a) was never triggered. Inferred from reading `nvidia_runtime.py`:
  - the request watchdog (`run_with_timeout("request", nominal 300 s)`) starts before the client sends;
  - the client's urllib read timeout (also 300 s) restarts after the first chunk;
  - so for a mid-stream stall the watchdog fires first. Its cooperative cancel cannot interrupt the blocked read within the cancel grace (0.05–0.35 s), so cleanup times out;
  - the O4 path (`resp["timed_out"]` → confirmed stop) needs the client timeout to fire first, and is then not reached.

  If this holds on the pod, a stalled stream halts DEV with an unconfirmed stop instead of producing a replaceable loss. The reviewer should rule whether that is intended.

Not reached on the Mac side, because no FINAL copy exists:
- `freeze` (UNSUPPORTED contract, no M3);
- 3B `fit-dev`, `freeze-3b`, the real `evaluate` and the display;
- the evaluate pass criteria (model states, OPENED line count, run completeness).

What ran on the Mac side:
- coverage gates;
- 7B `fit-dev` (`MU_HAT_USED_HAS_NULL` printed);
- `wp5_gates`: decision `UNSUPPORTED_SUPPORT_OR_TELEMETRY`; G2 PASS with no lost run; G3 FAIL;
- `wp5-contract --unsupported`: the tool wrote the contract (dry run, then the write).

This is engineering evidence only (guardrail 8): fake engine, faked hardware probes, Mac host. It is not NVIDIA evidence and not a pilot. FINAL content was never read; no prompt text is in this folder.

## Deviation from the signed G2 addendum §5 (reviewer ruling 2026-12-10 Q47 (3))

The ruling replaces "to FROZEN_WP5" in §5 with the world ELIGIBLE run (`1257722`, `run_world(wp5="gates")`). R2 run 2 was to show "lost run → replacement → WP5 decision with G2 evaluated". **It does not show this.** The lost run could not be produced as a replaceable loss (D6). G2 was evaluated on a DEV with every run COMPLETE (no stand-in, no lost-run trace).

A top-up cannot flip C_ADM_LEVELS or G3 at the tiny size: there are 20 rows per run, and the gates need at least 100 rows at every c level. Here C_ADM counts at c = 1..16 are 57, 62, 28, 66, 25, 14, 13, 47, 12, 21, 10, 34, 20, 3, 5, 23. The flip is shown only by the Q41 unit reproducer (`tests/analysis/test_v4_topup_pooling.py`). Here the top-up was not even collected (D7).

## Setup

- **Code.** Branch `feature/paper1-main-campaign-code`, base `1257722`. Commits of this run:
  - `a9efde7`: the driver names `PAPER1_RELEASE_ROOT` for a non-editable harness venv (Q44).
  - `4de2c99`: INTERIM (Q9) re-sync, not for any image.
  - `ebd826b`: `--loss-request-infix`.
  - `6face8e`: `--resume-after-dev`.

  All driver changes are test harness only, Category A, with TDD.
- **Release.** `environment/nvidia/release.json` SHA-256 `1ada8dfed6ec973d24d0c463b13af8e8bdba8d50bce9a6ce9e8a2670637edd2c`; build_code `bbc7f6ba…`; 104 tracked files; verified.
- **Assets.** `~/paper1-builds/assets-1ada8dfe`: `prepare-assets --require-full-weights`, offline, FULL_WEIGHTS_READY, 20 GB.
- **Installed layout (Q44).** Harness venv copy `scratchpad/t3-harness-venv-r2run2`:
  - the editable `.pth` is removed;
  - `src/paper1` is copied into `site-packages/paper1`, byte-identical (`diff -rq`);
  - the shebangs are re-pointed.

  `paper1ctl` therefore imports `paper1` from `site-packages`, and the release root comes from `PAPER1_RELEASE_ROOT`, as `session.env` sets it in the image. The driver adds that variable for a non-editable venv (`a9efde7`). The environment row records `paper1_file` = `…/t3-harness-venv-r2run2/lib/python3.12/site-packages/paper1/__init__.py`.

  The dist-info `direct_url.json` still says editable. No code reads it (grep).
- **Reuse decision (step 3).** Run 1's trees were **not reused**:
  - they bind release `d8f4e7e4` (each campaign's `manifest/release.json`) and assets `assets-d8f4e7e4`;
  - the contingent path needs the loss inside DEV collect, which run 1 lacks (44/44 COMPLETE).

  Within this run, attempt 1's DEV was reused by `--resume-after-dev`. Its `reuse-check` verifies that the DEV copy of `release.json` equals the code root's (`1ada8dfe`), that all 44 planned runs are COMPLETE, and that `v4_dev_complete_refusal` is None. No production check is skipped. DEV-3B, the top-up and FINAL ran their full order.
- **Sizes.** `--all-planned-runs`: budget 22 and target 20 per run.

## Commands (from P)

```bash
T3_HARNESS_VENV=<scratchpad>/t3-harness-venv-r2run2 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=src:. \
  <main .venv>/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <scratchpad>/r2run2/run/scratch <scratchpad>/r2run2/run/out \
  --all-planned-runs --lose-open-dev-selection-run --topup OPEN-DEV/RHO092                       # attempt 1
#   attempt 2: same plus --loss-request-infix measurement, in a fresh scratch (moved to run-attempt2 afterwards)
#   attempt 3: attempt 1's scratch, --resume-after-dev --all-planned-runs --topup OPEN-DEV/RHO092
HOME=<scratchpad>/r2run2/home PYTHONPATH=src:. <main .venv>/python scripts/mac_side.py <scratchpad>/r2run2/run/scratch r2run2
```

## Pod side (driver rows in `outcomes.jsonl`, field `attempt`)

| Attempt | Stage | Outcome | Wall |
|---|---|---|---|
| 1 | DEV init, preflight, qualify, estimate, freeze | PASS | 5 s, 11 s, 839 s, 2 643 s, 60 s |
| 1 | DEV collect, 44 runs, `--lose-open-dev-selection-run` | PASS, 44/44 COMPLETE | 14 801 s |
| 1 | DEV loss-check | REFUSED `LOSS_NOT_AS_FORCED`: the run to lose was COMPLETE. The stall matcher was given `<run_id>-req-`, but v4 measured ids are `<run_id>-measurement-<00000>` (driver defect, fixed by `ebd826b` as a new option; the pinned default is unchanged). No injection was recorded. | 0 s |
| 1 | everything after DEV | NOT_RUN (driver order) | — |
| 2 | DEV front, estimate, freeze | PASS | as above |
| 2 | DEV collect with `--loss-request-infix measurement` | REFUSED rc 2 `CAMPAIGN_NOT_COMPLETE: final campaign state PARTIAL`. The stall was injected (`pod/attempt2-fake-engine-injections.jsonl`). The run ended PARTIAL `BUDGET_CEILING_EXCEEDED`, unconfirmed stop (**D6**) | 11 279 s |
| 2 | DEV collect-resume | REFUSED `UnconfirmedStopError … CLEANUP_DEADLINE_EXCEEDED_AT_PHASE_REQUEST` | 13 s |
| 2 | DEV loss-check | REFUSED `LOSS_NOT_AS_FORCED` ('PARTIAL', 'BUDGET_CEILING_EXCEEDED') | 0 s |
| 3 | DEV reuse-check (attempt 1's DEV) | PASS, 44 COMPLETE, release 1ada8dfe | 0 s |
| 3 | DEV-3B init, preflight, qualify, estimate, copy-calibration, source-preflights, freeze | PASS | 4 s, 10 s, 803 s, 2 634 s, 1 s, 0 s, 54 s |
| 3 | DEV-3B collect, 20 runs; stop-owned; verify | PASS | 6 372 s |
| 3 | DEV and DEV-3B export, verify-copy | PASS | 1–2 s each |
| 3 | pre-FINAL gate | NOT_RUN in the driver (it is Mac-side) | — |
| 3 | top-up selection (OPEN-DEV/RHO092, gate C_ADM), init, preflight, qualify | PASS | 0 s, 4 s, 10 s, 814 s |
| 3 | top-up copy-calibration, source-preflights, name-dev-scenario-freezes, freeze | PASS | 1 s, 0 s, 0 s, 54 s |
| 3 | top-up `qualify --model main7b` | **REFUSED `RUNTIME_CONFIG_KEY_NOT_ALLOWED` (D7)** | 3 s |
| 3 | top-up collect | NOT_RUN | — |
| 3 | top-up verify | REFUSED (no ledger; follows from D7) | 0 s |
| 3 | top-up export | REFUSED (no ledger; follows from D7) | 0 s |
| 3 | FINAL init, preflight | PASS | 6 s, 9 s |
| 3 | **FINAL plain qualify** | **PASS, QUALIFIED (D5 fixed)** | 1 031 s |
| 3 | FINAL copy-calibration, source-preflights, name-dev-scenario-freezes, copy-e3-sizes-record, freeze | PASS | 1 s, 0 s, 1 s, 0 s, 62 s |
| 3 | FINAL `qualify --model main7b`, `--model external3b` | **REFUSED `RUNTIME_CONFIG_KEY_NOT_ALLOWED` (D7)** | 4 s, 3 s |
| 3 | FINAL sealed collect (both blocks) | NOT_RUN | — |
| 3 | stop-owned, stage-closing | PASS | 0 s, 1 s |
| 3 | closing-check | REFUSED `AUTH_IS_NONE` (follows from D7) | 0 s |
| 3 | FINAL export | REFUSED (no ledger; follows from D7) | 0 s |

Not run (no lost run in a complete DEV, D6): the replacement campaign, `replacement-report`, and the replacement export.

## Installed-layout replacement rule (Q44)

The rule could not run inside the driver (no replaceable loss, D6). It was exercised as follows (`q44/`):
- **`name-replacement`**, as the image runs it (`python <release root>/environment/nvidia/prepare-operator-inputs.py`).
  - Input: a scratch copy of the finished DEV `manifest/`, with one probe edit to the ledger copy: RHO040 seed 47 marked PARTIAL CLIENT_TIMEOUT_CONFIRMED_STOP. This is a labelled probe, never used for analysis.
  - Result: `NAMED` RHO040 seed 47 → seed 127, with and without `PAPER1_RELEASE_ROOT`.
  - Why the variable does not matter here: the script puts its own tree's `src` first on `sys.path`, so `paper1` comes from `<root>/src` (checkout layout). In the image that is `/opt/paper1/src`, with `pyproject.toml` beside it (Dockerfile lines 38-39).
- **The installed module itself** (`q44/plan.py`, run with `python -I` from the non-editable venv; this is what `paper1ctl` collect/qualify/replacement-report import).
  - `paper1.__file__` is in `site-packages`.
  - With `PAPER1_RELEASE_ROOT`: `_repo_root()` gives the code root, and `nvidia_commands.replacement_plan` and `nvidia_replacement.replacement_plan` both return `(['…RHO040…seed47'], [])`.
  - Without it: `ReleaseRootNotFoundError RELEASE_ROOT_NOT_FOUND`, naming the venv's `lib/python3.12`. That is the Q44 fix's designed refusal.

## Mac side (`scripts/mac_side.py`; rows with `side` = `mac`)

| Step | Outcome |
|---|---|
| extract DEV, DEV-3B | PASS |
| extract FINAL, replacement, top-up | NOT_RUN (no verified copy) |
| `coverage_gates_v4` 7B | rc 1. DISTINCT_PROMPTS_PER_MARK, C_ADM_LEVELS and HAZARD_SUPPORT fail at the tiny size. C_ADM counts are above. |
| `coverage_gates_v4` with the top-up | not run (no top-up copy) |
| `coverage_gates_v4` 3B | rc 1, same three gates |
| 7B `fit-dev` | PASS, 99 s. Winner lognormal; dev-fit `0deb4377…`. `WARNING: MU_HAT_USED_HAS_NULL` at c = 1..16 (NOT_QUALIFIED). This is the C.1 stop-and-ask point; continued because this is a rehearsal. |
| `wp5_gates` (stand-in G1/G3-dry-run/G4/G6/G7 labelled `REHEARSAL_NOT_AN_ATTESTATION`) | rc 1. Decision `UNSUPPORTED_SUPPORT_OR_TELEMETRY`. G2 PASS (no stand-in, no lost-run trace: no run was lost). G3 FAIL. Eligible kernel exists. |
| `wp5-contract --unsupported --dry-run`, then the write | PASS. Contract `{status: UNSUPPORTED, reason: "UNSUPPORTED_SUPPORT_OR_TELEMETRY: … [bound: …]"}`, SHA-256 `2e9f39ac…`. `release_json_check` MATCH. |
| `freeze`, 3B `fit-dev`, `freeze-3b`, `evaluate`, display | NOT RUN: no FINAL copy (D7) |

Contract bindings (from `mac/wp5-contract-run.json`):
- `wp5_decision_sha256` `1d29201c…`
- `dev_fit_sha256` `0deb4377…`
- `ledger_sha256` `253740ce…`
- `release_json_sha256` `1ada8dfe…`
- `capacity_workload_sha256` `69a09a4e…`

`--rehearsal` was not used. The driver's campaigns are production-initialised (run 1 finding F2), and `wp5-contract --unsupported` needs no signature.

OPENED line count: none. `evaluate` never ran, so FINAL was never opened.

## SHA-256 of key outputs

```
4711069c99dec27235a32620c51500f7ebdd618b53231f1bd8b1e5a1395a229f  campaigns/nvidia-campaign-v4-dev/qualification/preflight-report.json
8661c24dfda775784842c1fe2996e3fcc37f560d7595e16c0f72b7b536b96d51  campaigns/nvidia-campaign-v4-dev-3b/qualification/preflight-report.json
3151905a5fdeb96c4745791200f11bdbcba340d9e06f3001a9fc71116f332cf4  campaigns/nvidia-campaign-v4-dev-topup/qualification/preflight-report.json
37a5260a20287996511ece6200c5392a5e749b8ae1f4fabb95fea544bba213bf  campaigns/nvidia-campaign-v4-final/qualification/preflight-report.json
5bc15714c07df0740d935fbad48ec43fac1c0c3f398f647f6517e3eb126a1f68  campaigns/nvidia-campaign-v4-dev/qualification/qualification-report.json
fd1788b95f62dc74f20dd6ab9b02986f9d52bab158a5748819a44e5295cf0437  campaigns/nvidia-campaign-v4-dev-3b/qualification/qualification-report.json
9e880a295ed60da23dfe32337d18f64c3d79b3ba8d90820b87fb1e5c4038d21b  campaigns/nvidia-campaign-v4-dev-topup/qualification/qualification-report.json
5cf3e68c0297edae453a9f5f62b8fc5ade79ccd3bd72eebe03c76d95561aaf1a  campaigns/nvidia-campaign-v4-final/qualification/qualification-report.json (QUALIFIED)
253740ceefc82554a52316aef64e23e8a3d210ba4c9eb10e758769b8eecc6fd8  campaigns/nvidia-campaign-v4-dev/manifest/campaign-ledger.json
7cafecc12e7de07e9be32624471a8f8111ddc141d247ed34425c0daf63b0ea58  campaigns/nvidia-campaign-v4-dev-3b/manifest/campaign-ledger.json
44a493c791907a699ab967a754221d3ee02ab3972fa4a5add43b33b0d0a8d1dc  campaigns/nvidia-campaign-v4-final/manifest/runtime-config.json (holds the two D7 keys)
b650aec8b429453ae5f9738afabd29f3c1ef22fc1926d358633565c05b86ed18  campaigns/nvidia-campaign-v4-final/manifest/main-manifest.json
3e2223a279703d96d9efa0a7e8203f9c9fbe2ae83c6a9c365483f94908de8d06  copies/nvidia-campaign-v4-dev/nvidia-campaign-v4-dev.tar
6f8bacfa676dc5f97b6e0b6b5cc095c3d5fc2563c264d1c49473eca8717e92e1  copies/nvidia-campaign-v4-dev-3b/nvidia-campaign-v4-dev-3b.tar
0deb4377fb10e2df2bd1243881e5cc7c05d14b68a5cc78a5143e3e29133b924b  mac: fit-dev-main7b/dev-fit.json
1d29201cbccee48ba4d2dbdd24d3c3cf2c35bc027803777e5fa93ef4abf3c339  mac: wp5-decision.json (original; the copy here has paths replaced)
2e9f39aca963efcde49dd0cceee85b736b59a976a2b486546f234f55139b8af9  mac: wp5-contract/wp5-contract.json (= mac/wp5-contract.json)
7a19a5132e7d78a04adddb8a64a007e44cc8cfb7fc00a9a504264bd262069bb1  mac: coverage-dev.json
b51543308e9920c8bca83f9ff37dc8e8cef1a4ca7db69d3ac138baeeb6faedcb  mac: coverage-dev-3b.json
```

R1 check: the four preflight reports differ byte-wise, and the DEV-3B, top-up and FINAL freezes accepted them.

## Folder

- `outcomes.jsonl`: one row per pod-driver step and per Mac step, refusals included. Pod-driver rows carry `attempt`: 1, 2 or `3-resume-after-dev`. Paths are rewritten to `<scratchpad>`, `<P>` and `~`.
- `mac/`: coverage reports, the WP5 decision, the 7B fit-dev run record, the UNSUPPORTED contract and its run record (bindings), one stand-in attestation.
- `pod/`:
  - the three D7 `qualify --model` logs;
  - attempt 2's lost-run partial summary (top-level fields only, no observations), the fake-engine injection record and the collect-resume refusal.
- `q44/`: the installed-layout probe script and its outputs.
- `scripts/mac_side.py`: the Mac-side runner.
