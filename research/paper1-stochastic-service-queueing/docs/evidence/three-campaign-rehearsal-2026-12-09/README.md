# Three-campaign rehearsal, batch plan (iii) R2 run 1, local T3 fake engine, 2026-12-09/10

**Verdict: STOPPED at FINAL `qualify`.** One new real defect, D5: FINAL qualify refuses its own workload manifest.

DEV and DEV-3B ran end to end with every planned run collected at the tiny size:
- 44 + 20 runs, all COMPLETE;
- export and `verify-copy` PASS for both;
- the Mac side ran on the DEV copies: coverage gates, 7B `fit-dev`, WP5 decision.

Not reached:
- FINAL freeze, sealed collect (E3, E6, E5), the FINAL-start ratio, S6 `closing-check`, FINAL export;
- the Mac `freeze`, `freeze-3b`, `evaluate` and display.

The pass rule of the brief is **not met**.

**The contingent path is deferred.** The lost run, the replacement and the top-up (R2 run 2, G2 addendum §5, Q41) were **not run**. The researcher deferred them to a later R2 run, together with the Q44 fix: the replacement rule cannot find its DEV config and `release.json` in the image's installed layout.

This is engineering evidence only (guardrail 8): fake engine, faked hardware probes, Mac host. It is not NVIDIA evidence and not a pilot. FINAL content was never read; no prompt text is in this folder.

## Setup

- **Code.** Branch `feature/paper1-main-campaign-code`. The run started at `5a62753`, the INTERIM (Q9) release re-sync, not for any image. Driver change: `a4c7caa`.
- **Release.** `environment/nvidia/release.json` SHA-256 `d8f4e7e448dedaf41f80cd9ed3672f1df15a9a3628ff710a8f6d21e8297efe14` (104 tracked files); `build_code` `3e2a4e1b…`. The DEV and DEV-3B campaign copies `manifest/release.json` are byte-equal to it.
- **Assets.** `~/paper1-builds/assets-d8f4e7e4`: `paper1ctl prepare-assets --require-full-weights`, offline, from `~/paper1-builds/hf-weights`, status FULL_WEIGHTS_READY.
- **Host.** Native on the Mac; no container, no docker.
- **Harness venv.** A copy at `scratchpad/t3-harness-venv-iii`; its editable `.pth` points at this worktree's `src`. The run used `T3_HARNESS_VENV=<copy>`, `HF_HUB_OFFLINE=1`, `PYTHONPATH=src:.`.
- **Sizes.** `--all-planned-runs` (new in `a4c7caa`): every planned run at the tiny size, budget 22 and target 20 per run, through the `reduced_collect` target-override test hook.
  - DEV: 44 runs. DEV-3B: 20 runs. FINAL would have been 58.
  - With the 2026-12-07 picks (two runs per campaign), the Mac side cannot reach `fit-dev`: `dev_row_sets` needs the 9 OPEN-DEV SELECTION runs. G2 needs every RHO040/075/092 seed, and S6 needs every planned FINAL run.
- **Signatures.** Test signatures only (`T3 chain test (not a researcher signature)`).

## Commands

```bash
# pod side (from P)
T3_HARNESS_VENV=<scratchpad>/t3-harness-venv-iii HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONPATH=src:. \
  .venv/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <scratchpad>/r2run1/scratch <scratchpad>/r2run1/out --all-planned-runs
# Mac side (from P), outputs under a scratch HOME so the real ~/paper1-results is never touched
HOME=<scratchpad>/r2mac/home PYTHONPATH=src:. .venv/bin/python scripts/mac_side.py <scratchpad>/r2run1/scratch r2run1
```

`scripts/mac_side.py` (copied here) runs each production CLI in its own process:
- `coverage_gates_v4` (7B, 3B);
- the driver's `fit_dev_argv` (7B `fit-dev`);
- `wp5_gates`;
- `pipeline_v4 wp5-contract` (dry run, re-sign, write);
- `sealed_final digest`, the FINAL schedule hashes, `freeze`, `fit-dev` external3b, `freeze-3b`, `evaluate`, display.

The Mac side stopped at the WP5 contract: no FINAL copy exists.

## Stage outcomes

Every row, including expected refusals, is in `outcomes.jsonl`: field `side`, `pod-driver` or `mac`; the Mac rows carry `mac_pass`.

| Stage | Outcome | Wall |
|---|---|---|
| DEV init, preflight | PASS | 5 s, 14 s |
| DEV qualify (A/B/C) | PASS | 818 s |
| DEV estimate (7B) | PASS | 2 640 s |
| DEV candidate-main, sign, freeze | PASS | 47 s, 55 s |
| DEV collect, 44 planned runs | PASS, 44/44 COMPLETE | 14 797 s |
| DEV stop-owned, verify | PASS | 1 s, 1 s |
| DEV-3B init, preflight, qualify | PASS (no BA_FIDELITY retry this time) | 4 s, 11 s, 805 s |
| DEV-3B estimate (3B) | PASS | 2 635 s |
| DEV-3B copy-calibration-from-dev, source-preflights (I5 tools) | PASS | 1 s, 1 s |
| DEV-3B candidate-main, freeze | PASS | 47 s, 55 s |
| DEV-3B collect, 20 planned runs | PASS | 6 371 s |
| DEV-3B stop-owned, verify | PASS | — |
| DEV export, verify-copy | PASS. Archive `e6354654…`, 206 MB | 2 s, 1 s |
| DEV-3B export, verify-copy | PASS. Archive `c63350f5…`, 136 MB | 1 s, 1 s |
| pre-FINAL gate | NOT_RUN in the driver: it runs on the Mac (below) | — |
| FINAL init, preflight | PASS | 7 s, 11 s |
| FINAL qualify | **REFUSED** `QUALIFY_EXCEPTION_ValueError`: "workload asset manifest schema 2.2.0 must carry exactly the v4 field set" (**D5**) | 10 s |
| FINAL copy-calibration, source-preflights, name-dev-scenario-freezes, copy-e3-sizes-record, candidate-main, freeze, qualify --model, sealed collect E3/E6/E5, stop-owned | NOT RUN. The driver stops FINAL at a refused qualify | — |
| S6 `stage --scope closing` | REFUSED: missing `qualification-report.json` (follows from D5) | 1 s |
| S6 `closing-check` | REFUSED `AUTH_IS_NONE` (follows from D5) | 1 s |
| FINAL export | REFUSED: missing campaign ledger, no freeze (follows from D5) | 1 s |

Mac side, on the verified DEV and DEV-3B copies:

| Step | Outcome |
|---|---|
| pass 1: `coverage_gates_v4 --rehearsal`, 7B and 3B; `fit-dev --rehearsal` | REFUSED `REHEARSAL_FLAG_ON_REAL_DATA` (×3). Expected: the driver initialises campaigns in the production order, without the rehearsal marker. The Mac side was rerun without `--rehearsal`. See finding F2. |
| `coverage_gates_v4`, 7B | rc 1. DISTINCT_PROMPTS_PER_MARK, C_ADM_LEVELS and HAZARD_SUPPORT fail, as expected at 20 completions per run. C_ADM counts at c = 1..4: 58, 57, 28, 70 (threshold 100). |
| `coverage_gates_v4 --model-id external3b` | rc 1. Same three gates fail. |
| 7B `fit-dev` | PASS (101 s). Winning family `lognormal`; dev-fit SHA-256 `1c4fbfc3…`. Prints `WARNING: MU_HAT_USED_HAS_NULL`: null at c = 1..16, `mu_hat_status` NOT_QUALIFIED. This is the C.1 stop-and-ask point; it is expected at tiny sizes and was continued only because this is a rehearsal. |
| `wp5_gates`, with stand-in G1/G3-dry-run/G4/G6/G7 PASS files labelled `REHEARSAL_NOT_AN_ATTESTATION` | rc 1. Decision `UNSUPPORTED_SUPPORT_OR_TELEMETRY`. **G2 PASS on the fake engine's real admission traces** (K = 16, `k_origin` CONFIGURED, no missing cell or seed). G3 FAIL: support 0 on WINNING_KERNEL_FIT_ROWS, 58 rows at c = 1, less than N_MIN = 100. The eligible kernel exists. |
| `wp5-contract --dry-run` | REFUSED `WP5_DECISION_NOT_ELIGIBLE`. Expected for an UNSUPPORTED decision. |
| freeze contract | `wp5-contract-unsupported.json` = `{"status": "UNSUPPORTED", "reason": …}` (section C.2: a non-eligible decision gives the freeze an UNSUPPORTED contract). Not used: no FINAL copy, so no freeze. |
| sealed-final digest, schedule hashes, `freeze`, 3B `fit-dev`, `freeze-3b`, `evaluate`, display | NOT RUN: no FINAL export. |

FINAL-start ratio and opening-log line count: none. FINAL never qualified, and `evaluate` never ran.

Wall time of the pod part: 28 354 s (7.9 h).

## Findings

**D5 (real defect; blocks FINAL; production code, not fixed).**
- Commit `2641385` (I1) adds the `capacity_measurement` block to a FINAL-only v4 workload manifest. `nvidia_workload` verifies it: `_verify_capacity_measurement_v4`, comment at `nvidia_workload.py:4177`.
- But the manifest check on the qualify path requires the exact field set `set(raw) == _MANIFEST_FIELDS_V4`, at `src/paper1/nvidia_commands.py:6033-6037`. `_MANIFEST_FIELDS_V4` (`nvidia_workload.py:3485`) has no `capacity_measurement`.
- Verified on this run's trees:
  - the FINAL manifest has exactly one extra key, `capacity_measurement`, and none missing;
  - the DEV manifest matches the set exactly.
- So `qualify` refuses inside FINAL. I1's own tests did not reach this check (inferred).
- Likely fix (Category A): accept `capacity_measurement` in a FINAL-only v4 manifest at that check. It needs a release re-sync, because `nvidia_commands.py` is release-tracked.

**F2 (rehearsal design; for the reviewer).**
- The T3 three-campaign campaigns are not rehearsal-marked, because the driver uses the production `init-campaign`. So every Mac CLI must run without `--rehearsal`.
- Consequence: `wp5-contract` cannot use the `REHEARSAL_NOT_A_SIGNATURE` stand-in. It is accepted only with `--rehearsal`. A FROZEN_WP5 contract on these data would need a real signature.
- Here this did not matter: the decision was UNSUPPORTED (G3).
- To exercise the re-sign path, either initialise the campaigns with the rehearsal marker (a driver change) or accept that it is not rehearsable on T3 data.

**F3 (sizes).**
- At the tiny size, every TSV gate the WP5 decision needs is above reach. G3 needs at least 100 NATURAL_EOS TRAIN rows at c = 1 on the winning kernel's stages; here there were 58.
- So FROZEN_WP5 cannot be reached by run 1 or by a run 2 at this size, even after one tiny top-up run (20 rows). The same holds for C_ADM_LEVELS: at least 100 rows at each of c = 1..16.
- The C_ADM before/after flip is covered only by the Q41 unit reproducer (`tests/analysis/test_v4_topup_pooling.py`).

**R1 check.** The three preflight reports differ byte-wise: DEV `2cb5ee3f…`, DEV-3B `c7b77470…`, FINAL `478fe03b…`. The DEV-3B freeze accepted them (A′ path, per-campaign capture).

## SHA-256 of key outputs

Paths are under the run's `scratch/` (campaigns) and the Mac results.

```
2cb5ee3fc5538876f5a74e015b5866398bd59f82fca3a34724b60f520f620ad9  campaigns/nvidia-campaign-v4-dev/qualification/preflight-report.json
c7b774704176c446b074db7e52ac03000ab76b784d3c264d8b26298588683278  campaigns/nvidia-campaign-v4-dev-3b/qualification/preflight-report.json
478fe03b6bd3f76a864f406191d55ab5fb8c01e5e51e6e76877612b080b0f435  campaigns/nvidia-campaign-v4-final/qualification/preflight-report.json
ed388afc3e6bba1e639b3a65453b46bcfda17daa9292d40c7e6829f3f4fe8562  campaigns/nvidia-campaign-v4-dev/qualification/qualification-report.json
65cab108cbe561524160899fa6f7e537dae504865f12a1fd8366b1756bf02d0e  campaigns/nvidia-campaign-v4-dev/qualification/scenario-freeze.json
a90e1c01301bd380b896475c9501be48dabdfd8dc6c6a0ebf8a38c5d7719dd1b  campaigns/nvidia-campaign-v4-dev/qualification/capacity-workload-main7b.json
114191c2569940e909bc91767ff3172892aa993de25c48e2fcd26af3aaf9030c  campaigns/nvidia-campaign-v4-dev-3b/qualification/qualification-report.json
1f4ff902bafec848dfbf39296ce8cea1e6011f79039a9360ba149b9fd8592003  campaigns/nvidia-campaign-v4-dev-3b/qualification/scenario-freeze.json
19cd63f9d765d018515164aba76ddf8dcf83ec1895430fcbfd050fdd508fdcaa  campaigns/nvidia-campaign-v4-dev/manifest/main-manifest.json
5628103a5435f970214e8c47cb91c6c4fbbe107173bd18cba77fa24856de20b9  campaigns/nvidia-campaign-v4-dev/manifest/campaign-ledger.json
212df6dd6ec88dfe6d6bfcc31e4f96da8e4e875048d891bf58397f3aebd07038  campaigns/nvidia-campaign-v4-dev-3b/manifest/main-manifest.json
471fa126ce7f654746d59aca3f64307eb094e6c23d7d02076fc6c44ccfb73352  campaigns/nvidia-campaign-v4-dev-3b/manifest/campaign-ledger.json
d8f4e7e448dedaf41f80cd9ed3672f1df15a9a3628ff710a8f6d21e8297efe14  campaigns/*/manifest/release.json (DEV, DEV-3B)
e635465467f3aeb902af80b01315f1f3b50a6823dcab655ff0f9fa34123b587a  copies/nvidia-campaign-v4-dev/nvidia-campaign-v4-dev.tar
c63350f5c38d0aacaa1ac23b708ef1ec5e196550bd761772d2a0720e467eab9f  copies/nvidia-campaign-v4-dev-3b/nvidia-campaign-v4-dev-3b.tar
b65324213433d6796ce5032c12f88cc25861fc608e2d94c282d6b0fb9ec4bc81  campaigns/nvidia-campaign-v4-final/qualification/qualification-failure.json (= pod/final-qualification-failure.json)
1c4fbfc3eb8e14fbe2d588b0436cb0a182073af59bfe0aca043f0dc66cfca9de  mac: fit-dev-main7b/dev-fit.json
e95d9ba070c217a323f38a4c393a0bc706d823c46860ff3989603bc42ab656eb  mac: wp5-decision.json (original; the copy here has scratch paths replaced by <scratchpad>)
b45b0c75fb95b8cb6f89746ded8dbb89e88e513316800b823fa0edd2d4aa605c  mac: coverage-dev.json (= mac/coverage-dev.json)
b0c351fce583bfafc61a799016933b59ecb77a7df87044c9ed6bc09debe1e2cc  mac: coverage-dev-3b.json (= mac/coverage-dev-3b.json)
```

## Folder

- `outcomes.jsonl`: every pod-driver and Mac step, one row each.
- `mac/`: the coverage reports, the WP5 decision, the 7B fit-dev run record (paths rewritten to `<scratchpad>`), the UNSUPPORTED contract, one stand-in attestation as a sample.
- `pod/`: the FINAL qualification-failure record and its log.
- `scripts/mac_side.py`: the Mac-side runner.
