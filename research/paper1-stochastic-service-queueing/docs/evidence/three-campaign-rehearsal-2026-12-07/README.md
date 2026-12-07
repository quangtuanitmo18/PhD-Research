# Three-campaign rehearsal (config-digest note A′, condition 7), local T3 run, 2026-12-07

**Verdict: STOPPED at FINAL.**
- DEV-7B and DEV-3B ran end to end in three separate campaign directories on one host. That covers init → preflight → qualify → estimate → freeze → tiny collect → stop-owned → verify → export → verify-copy (`COPY_VERIFIED`).
- The DEV-3B freeze passed the A′ check: per-model config digests, verified preflight copy, 7B calibration copied verbatim.
- The pre-FINAL gate tools ran on the Mac on the DEV copies.
- **FINAL cannot get a qualification report, so its scenario freeze cannot be built.** Two real defects, both reached before any FINAL run:
  - D1: `qualify` refuses inside the FINAL directory;
  - D2: `candidate-main` refuses a qualification report from another campaign.
- Not reached: FINAL freeze, sealed FINAL collect, S6 and FINAL export.
- One gap in operator tooling: D3, no tool writes the `closing` stage authorization.

This is engineering evidence only (guardrail 8): fake engine, amd64 image under emulation on an arm64 Mac, faked hardware probes. It is not NVIDIA evidence and not a pilot.

Sheet: `docs/plans/2026-12-07-paper1-three-campaign-rehearsal-sheet-plan.md`. Driver: `tests/t3_fake_vllm/rehearsal_three_campaigns.py`.

## Setup

- **Code.**
  - Branch `feature/paper1-main-campaign-code`.
  - Code commits: `6b80692` (source-preflights step) and `591bee8` (interim release re-sync). The driver and this folder are in the evidence commit.
  - Release `environment/nvidia/release.json` sha256 `ddb085dbdae12ff41e0dc0ca17e1a28708c27040fc9210398e4aa0a29c13153c`, build_code `b8c01681…`; release-check gave 99 files `release_ready` in the container before the run.
- **Prepared assets.**
  - `~/paper1-builds/assets-ddb085db`, made by `paper1ctl prepare-assets --require-full-weights` with `HF_HUB_OFFLINE=1` from `~/paper1-builds/hf-weights`. Result: `FULL_WEIGHTS_READY`.
  - Mounted read-only in the container at the same absolute path.
- **Container.**
  - Name `p1-3camp-rehearsal-2026-12-07`, id `3e343f897587e1027b9e5c4c3293cc4a9532763e2fdbcf1694e19e928ea972fe`.
  - Image `sha256:303d9905ce9f8344ff6df516577ff563f86af104629417ef97c34bac2257ee96` (local image 2k, used as is: no build, login, push or pull).
  - Created 10:49Z; removed 13:32Z with `docker rm -f` of this container only.
  - An earlier container with the same name ran only `release-check` for setup and was replaced, because of a wrong assets mount.
  - No other container was touched; `p1-p2-dryrun` is still up.
- **Mounts.** `/workspace` = `~/paper1-builds/three-camp-rehearsal-2026-12-07/ws`; `/p1code` = the Paper 1 dir (read-only); `/paper1-local-runner` marker (read-only); the assets dir (read-only).
- **Code under test in the container.**
  - `/workspace/rh-venv`: a venv whose `.pth` puts `/p1code/src` before `/opt/paper1-harness-venv/lib/python3.12/site-packages`; `paper1` resolved to `/p1code/src/paper1/__init__.py`.
  - A `paper1ctl` script in that venv.
- **Environment.** `T3_HARNESS_VENV=/workspace/rh-venv`, `T3_PROJECT_ROOT=/p1code`, `T3_ASSET_ROOT=<assets>`, `T3_LOCAL_FAKE_HARDWARE=1`, `HF_HUB_OFFLINE=1`, `PYTHONDONTWRITEBYTECODE=1`.
- **Seams.** Listed in the sheet. Preflight additionally answers the container image identity as the Mac T3 does (`mac_probes.IMAGE_IDENTITY`), because image 2k bakes release `ea14a2cf`, not this code.
- **Tiny runs.**
  - Collect uses the `reduced_collect` target-override test hook in-process: budget 22, target 20.
  - DEV: `main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11` and `main7b-CL-MIX1-K04-NATURAL_EOS-seed11`.
  - DEV-3B: one OPEN-DEV-3B and one CL-MIX1-3B K04 run, seed 11.
  - qualify and estimate run at their signed sizes.
- **Signatures.** Test signatures only (`T3 chain test (not a researcher signature)`).

## Commands

- **Mac part:**
  ```
  T3_HARNESS_VENV=~/paper1-builds/t3-harness-venv-code HF_HUB_OFFLINE=1 PYTHONPATH=src:. <main>/.venv/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run <mac>/scratch <mac>/out --only front:nvidia-campaign-v4-dev
  ```
- **Container, pass 1:** `… rehearsal_three_campaigns run /workspace/r /workspace/out`.
- **Container, pass 2:** `… run /workspace/r /workspace/out --resume-after-dev3b-qualify`. It reruns DEV-3B `qualify` once with the same stage authorization, then continues the order.
- **Container, probe:** `… run /workspace/r /workspace/out --probe-final-reuse`. This is exploratory, not the signed order (see D2).
- **Mac gate,** on the DEV and DEV-3B copies (Mac `verify-copy` then `tar -x`): `python -m analysis.preregistered.{coverage_gates_v4,h1b_scv1,wp5_gates} --campaign-dir <copy> --asset-root <copy>/workload --out …` (and `coverage_gates_v4 --model-id external3b` on DEV-3B).

## Stage outcomes (wall time is the step's own; full rows in `container/outcomes.jsonl`)

| Stage | Outcome | Wall |
|---|---|---|
| Mac: DEV init, preflight, qualify | PASS (`QUALIFIED`, `main_allowed` true) | 5 s, 10 s, 823 s |
| DEV init, preflight | PASS | 8 s, 55 s |
| DEV qualify | PASS | 960 s |
| DEV estimate (7B) | PASS | 2 088 s |
| DEV candidate-main, sign, freeze | PASS (`NO_TIMING_PRIOR`, expected) | 79 s, 120 s |
| DEV tiny collect | PASS (2 runs COMPLETE) | 547 s |
| DEV stop-owned, verify | PASS | 2 s, 1 s |
| DEV-3B init, preflight | PASS | 7 s, 54 s |
| DEV-3B qualify, attempt 1 | **REFUSED** `BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst4` (B/A makespan interval [0.9412, 1.0256], gate [0.95, 1.05]; C/B passed) | 892 s |
| DEV-3B qualify, retry 1 (same authorization) | PASS | 889 s |
| DEV-3B estimate (3B) | PASS | 2 089 s |
| DEV-3B cp of the three 7B calibration files from DEV | PASS (byte-equal) | 0 s |
| DEV-3B `source-preflights --source DEV` | PASS | 1 s |
| DEV-3B candidate-main, freeze (A′: per-model digests `main7b` `84e06445…` from DEV, `external3b` `dd179dad…` from DEV-3B) | PASS | 69 s, 113 s |
| DEV-3B tiny collect, stop-owned, verify | PASS | 456 s, 1 s, 1 s |
| DEV export | PASS (archive `65c4fa88…`, 105 MB) | 2 s |
| DEV verify-copy, pass 1 | REFUSED: receipt inside the archive's directory (driver defect, fixed) | 1 s |
| DEV verify-copy, pass 2 | PASS `COPY_VERIFIED` | 2 s |
| DEV-3B export, verify-copy | PASS (archive `846a1404…`, 65 MB) | 2 s, 1 s |
| Mac verify-copy, DEV and DEV-3B | PASS `COPY_VERIFIED` (2 completed runs each) | — |
| Pre-FINAL gate (Mac) | RAN. `coverage_gates_v4` rc 1 for 7B and 3B (44 rows; DISTINCT_PROMPTS_PER_MARK, C_ADM_LEVELS, HAZARD_SUPPORT fail, as expected for 2 tiny runs). `h1b_scv1` rc 2: "needs the TRAIN CL-MIX1 K01 runs of seeds 11 and 29", which were not collected. `wp5_gates` rc 1 `INCOMPLETE` (G3 FAIL, others NOT_EVALUATED). No gate tool asked for a model-freeze receipt. | — |
| FINAL init, preflight | PASS | 12 s, 51 s |
| FINAL qualify | **REFUSED** `QUALIFY_EXCEPTION_ValueError`: "prepared workload_bundles only contain FINAL split prompts; refusing FINAL prompt selection" (D1) | 47 s |
| FINAL cp calibration, source-preflights, DEV freezes named, E3 sizes record, candidate-main, freeze | NOT RUN (the driver stops FINAL at a refused qualify) | — |
| FINAL sealed collect (E3, E6, E5) | NOT RUN | — |
| S6: `stage --scope closing` | **REFUSED** `argument --scope: invalid choice: 'closing' (choose from qualify, estimate)` (D3) | 1 s |
| S6: `closing-check` | REFUSED `AUTH_IS_NONE` (follows from D3; it would also refuse `CLOSING_BEFORE_LAST_FINAL_RUN`) | 1 s |
| FINAL export | REFUSED: missing campaign ledger (no freeze) | 1 s |
| Probe 1: FINAL via `init-campaign --reuse-calibration-from <DEV-3B>`, no FINAL preflight | candidate-main REFUSED: "no release descriptor to read phase_campaigns_v4 from (…/manifest/release.json)" (preflight writes it) | 1 s |
| Probe 2: as probe 1, plus a cp of DEV-3B `manifest/release.json` | candidate-main REFUSED: "qualification provenance mismatches stored campaign release.json" (D2) | 2 s |

Wall time: pass 1 4 829 s; pass 2 3 744 s; Mac qualify 823 s. In the probe rows of `outcomes.jsonl`, the steps `name-dev-scenario-freezes`, `copy-e3-sizes-record` and `candidate-main` belong to the probe root (`campaigns-probe/`). `container/logs/nvidia-campaign-v4-final.candidate-main.log` is from probe 2.

## Refusals: real defects and expected ones

**Real defects (block condition 7 and the rental)**

- **D1: FINAL cannot qualify.**
  - Where: `src/paper1/nvidia_commands.py:2318-2324` (`_non_final_seq` → "only contain FINAL split prompts").
  - The FINAL campaign's workload holds FINAL-split prompts only, so `qualify` (A/B/C overhead blocks) has no prompt it may use.
  - The A′ code still requires FINAL's own qualification report: `nvidia_commands.py:6990` (`q_rep.runtime_sha256` must equal this campaign's preflight).
  - So does candidate-main: `environment/nvidia/prepare-operator-inputs.py:581-603`, which checks `runtime_sha256` against FINAL's preflight and `config_sha256` against FINAL's own contract.
- **D2: no other path gives FINAL a valid qualification report.**
  - A copied DEV or DEV-3B report carries the DEV contract digest. candidate-main accepts only the campaign's own digest, or `phase_campaigns[DEVELOPMENT]` (the v2-era map; `prepare-operator-inputs.py:592-603`). There is no v4 entry.
  - The legacy `--reuse-calibration-from` also overwrites FINAL's `preflight-report.json` with the source's. If FINAL then runs its own preflight, `runtime_sha256` no longer matches.
  - A decision is needed on how FINAL is qualified under (e). Options:
    - (a) FINAL qualify draws its A/B/C prompts from a non-FINAL pool;
    - (b) FINAL accepts the DEV-3B qualification under A′ (v4 entry for the qualification digest, plus the FINAL preflight compared by the stable fields and not by `runtime_sha256`);
    - (c) something else.
  - This touches signed records (A′ §6.1(2), the pod order). It is Category B.
- **D3: no tool writes the `closing` stage authorization.**
  - `prepare-operator-inputs.py stage --scope` accepts only `qualify` and `estimate`. `closing-check` requires `stage_scope 'closing'` (`nvidia_commands.py:5240-5244`).
  - This is Category A tooling (the scope exists in `nvidia_evidence.py:148`), but it is a release-tracked file, so it needs a re-sync.
- **D4 (rehearsal mechanism; follows from S6 step 4):** `closing-check` requires every planned FINAL run of each model to be terminal (`_closing_check_preconditions`). A tiny FINAL collect can never satisfy that, so S6 cannot be rehearsed with tiny run counts unless a test hook selects the planned runs. This is not a production defect.

**Expected or environmental**

- DEV-3B qualify attempt 1: `BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst4`. This is timing noise of the fake engine under amd64 emulation: the B/A makespan interval fell to 0.9412. The retry with the same authorization passed, and the earlier `qualification-failure.json` was kept as `qualification-failure.superseded-1.json`. On a pod, a refused qualify is a stop-and-report event; the retry here was made only to continue the rehearsal.
- DEV verify-copy pass 1: a driver defect (receipt path inside the copy directory), fixed in the driver.
- `NO_TIMING_PRIOR` at both freezes: expected (no `--timing-prior`).
- Pre-FINAL gate failures: expected with 2 tiny runs. The gate tools ran without a model-freeze receipt; the 7B/3B model freezes (plan D) belong after FINAL collect.

## What this run did not show

- **The A′ runtime path with different digests per campaign.** All three preflights were byte-identical (`aa663871…`). The per-capture fields are faked or constant locally: temperature from the fake `nvidia-smi`, free disk faked, an empty log tail. So the DEV-3B freeze compared equal `runtime_sha256` values (`ab8cd51b…`) for both models. The case A′ exists for (per-capture fields differing on one host) was not exercised. The T9 pod (real temperature, free disk) is the first place it can be.
- FINAL freeze (C8 equality with the DEV freezes), sealed FINAL collect (C3/C5: plan A1 Task 6 is still open, so FINAL collect is expected to refuse at the model-freeze re-check even after D1/D2), S6 and FINAL export: none reached.
- The `sealed-final/` paths: never created. No FINAL prompt was sent, because FINAL qualify refused at prompt selection.
- Host-identity records: not needed on one host, not written.

## SHA-256 of key outputs (paths under the container's `/workspace/r/`)

```
aa6638712cf9e3263f3e89651fc706f3b0e35bdbf154670e8264db4dc35c6366  campaigns/{dev,dev-3b,final}/qualification/preflight-report.json (identical)
57903d468aa664e9c4aa462638c372be4304e5921411ebb2f1f8a855e065d7de  campaigns/nvidia-campaign-v4-dev/qualification/qualification-report.json
3ed927c6047a4856f067b1afe2bc96b9bbd52f23d90f4c97de16565160846f94  campaigns/nvidia-campaign-v4-dev/qualification/capacity-main7b.json (= DEV-3B copy)
ca206dfe01b54fc79b71069e4bbe9fb83316b2cc0b220c7662e85a8415d1daa8  campaigns/nvidia-campaign-v4-dev/qualification/deadline-cal-main7b.json (= DEV-3B copy)
0de086447e7e2fd9b1083c7d14ad596f6c9245d74484fde4948a6901c23c05fe  campaigns/nvidia-campaign-v4-dev/qualification/capacity-workload-main7b.json (= DEV-3B copy)
684d1c2e0c8fe8a509d2845200c8c436914bec5d26807fcb1ac279af4a20c9e1  campaigns/nvidia-campaign-v4-dev/qualification/scenario-freeze.json
801a442ced7749c5720568786e651aa268851996c173cad35323766124db6aae  campaigns/nvidia-campaign-v4-dev/manifest/main-manifest.json
e23f0080ef60d29afa6f5ef0ea8f5d2354f79a0635fb92e28e9567d5178e2ca1  campaigns/nvidia-campaign-v4-dev/manifest/campaign-ledger.json
bed4cbad127c27cace74aa1f3911bd6ef4cd6be0d16826cdefdabf4ad2cec076  campaigns/nvidia-campaign-v4-dev-3b/qualification/qualification-report.json
56069aca0b516e5fd95d102954dfa20ece265eb224b35cee20b578f94217e1ed  campaigns/nvidia-campaign-v4-dev-3b/qualification/capacity-external3b.json
08703eb32f9980a5b937ff4f7a274fef5fb374180182572811d92794529e1056  campaigns/nvidia-campaign-v4-dev-3b/qualification/deadline-cal-external3b.json
02b97663e96439a31fc71089902c9b0f476934835fb78cf208f44a24afb7c3df  campaigns/nvidia-campaign-v4-dev-3b/qualification/capacity-workload-external3b.json
aa6638712cf9e3263f3e89651fc706f3b0e35bdbf154670e8264db4dc35c6366  campaigns/nvidia-campaign-v4-dev-3b/qualification/source-preflight-report-nvidia-campaign-v4-dev.json
26f025d95207b1480c215a0266c225765d7654fd911a344084563054313997d3  campaigns/nvidia-campaign-v4-dev-3b/qualification/scenario-freeze.json
e8d6971e616a3aef06edfb7fa60b31b50d294b61be83e64710b845c45edd5784  campaigns/nvidia-campaign-v4-dev-3b/manifest/main-manifest.json
da0f522f98cbddafdb1d0b3fd9b042c76c206caecbd9c17f819f78616ce11e41  campaigns/nvidia-campaign-v4-dev-3b/manifest/campaign-ledger.json
ddb085dbdae12ff41e0dc0ca17e1a28708c27040fc9210398e4aa0a29c13153c  campaigns/*/manifest/release.json
65c4fa88e9fbcf6fbaec81aaf7218fe1caa13ebf5b66640f6112b3521d5312da  exports/nvidia-campaign-v4-dev/nvidia-campaign-v4-dev.tar
846a140438dc38af9fe074a44a0c1cd79baf65e9458b1c218abba2c867dc21a3  exports/nvidia-campaign-v4-dev-3b/nvidia-campaign-v4-dev-3b.tar
a661ecb1c35336734077de5f7d63a8d5f44d16915d4fec2c19389d78e3b90f4f  receipts/nvidia-campaign-v4-dev/copy-receipt.json
8fd0eef5ecaac277523c623b06667f3a9b9fd4c10e80350b318f8c6211d9b582  receipts/nvidia-campaign-v4-dev-3b/copy-receipt.json
```

Mac DEV front: preflight `f9167abe…`, qualification `962064c4…` (`mac-dev-front/`).

## Files

- `container/outcomes.jsonl`: one row per step of both passes and the probe (rc, wall time, refusal line, argv).
- `container/driver-*.log`: the driver consoles.
- `container/logs/`: the step logs. These are command stdout/stderr; the collect logs are empty. No FINAL collect ran.
- `container/*qualification-failure*.json`: the two qualify refusals (measurement summaries only).
- `mac-dev-front/`: the Mac part.
- `mac-gate/`: Mac verify-copy output and the gate tools' stdout/stderr. The gate JSON reports stay in `~/paper1-builds/three-camp-rehearsal-2026-12-07/mac/gate/out/`.
- No prompt or output text is in this folder (`grep -ri prompt_text` finds nothing). The scratch trees stay in `~/paper1-builds/three-camp-rehearsal-2026-12-07/` (about 2 GB).
- The driver console logs (`driver-*.log`, `mac-dev-front/driver.log`) had trailing spaces stripped for `git diff --check`; nothing else in them was changed.
