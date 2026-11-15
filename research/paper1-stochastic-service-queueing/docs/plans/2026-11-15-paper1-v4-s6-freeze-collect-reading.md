# Paper 1 — spec v4 S6: reading of `freeze` and `collect` before the execution gates are wired

- **Date:** 2026-11-15
- **Status:** READING REPORT for review. No code is changed by this document. The two gates
  (`require_final_executable`, `require_3b_freeze_receipt`, `src/paper1/nvidia_contract.py`) are
  defined and unit-tested (commit `cf9da07`) and are **not called** by any command.
- **Method:** a delegated read-only pass over `src/paper1/nvidia_commands.py`,
  `nvidia_campaign.py`, `nvidia_calibration.py`, `nvidia_evidence.py`, `nvidia_workload.py` and
  the test fixtures, done on `cf9da07` (before step 3). The author re-read these points himself
  on `9c4a738`: the write-once block of freeze (`nvidia_commands.py:5189-5204`), the run
  selection and the MIX2 refusal in collect (`:5438-5463`), the model-set rule
  (`nvidia_calibration.py:387-389`), the 7B model-freeze lookup (`nvidia_evidence.py:961-980`).
  Line numbers below are those of `9c4a738` where re-read, otherwise of `cf9da07` (they differ
  by about ten lines). No test was run for this document.

## 1. `freeze`

1. **Keyed by directory.** Everything lives under `<root>/<campaign_id>`; two campaign ids never
   share a freeze file.
2. **Write-once.** Freeze writes `qualification/scenario-freeze.json`,
   `manifest/main-manifest.json`, `main.json`, `manifest/approvals.json`, and the directory
   `qualification/frozen-schedules/`. Before writing, every existing file must be byte-identical
   to what this freeze would produce, otherwise the command returns 2 and writes nothing
   (`:5191-5194`); a file is written only if absent (`:5203-5204`); the schedule directory
   refuses an existing destination (`nvidia_workload.py:2226-2227`). No per-model file is
   written by freeze: capacities, deadline grids and schedules of all models are inside the one
   `scenario-freeze.json`.
3. **Model sets.** `capacity-main7b.json` and `deadline-cal-main7b.json` are read
   unconditionally. `freeze_rates_and_deadlines` accepts `{main7b, external3b}` or `{main7b}`
   only (`nvidia_calibration.py:387-389`). PILOT_ONLY and DEVELOPMENT freeze 7B alone when the
   3B files are missing; FINAL and FULL_STUDY always need both models. There is no 3B-only
   freeze.
4. **No guard on FINAL data and none on `estimate`.** Freeze never looks at sealed FINAL data
   (its protection is the byte-equality rule). `estimate` rewrites `capacity-<model>.json` and
   `deadline-cal-<model>.json` in place, also after a freeze; the frozen files are not altered,
   but the directory then holds calibration that no longer matches its freeze. Existing
   behaviour, not introduced by v4.
5. **The 7B model-freeze bundle** is looked up under `manifest/frozen-models-main7b/`, with a
   hard-coded fallback to a sibling `nvidia-campaign-v2-dev` directory
   (`nvidia_evidence.py:974-979`); its receipt digest is sealed in the main manifest at freeze
   and re-checked at collect with `deadline_model_id="main7b"`. There is no slot for a 3B model
   freeze.

### Consequence for the order of work (decision needed)

`nvidia-campaign-v4-final` contains E3 and E6 (7B) **and** E5 (3B), with one scenario freeze,
which needs both models' capacity and deadline calibration before the first E3 run. So within
that campaign "3B is frozen after the 7B FINAL" cannot happen: there is exactly one freeze, and
it comes before any FINAL run.

- **Order A (works with today's freeze command).** DEV 7B → DEV 3B → both model freezes →
  one FINAL scenario freeze → E3, E6, E5. All calibration and both model freezes precede every
  FINAL run. The invariant "freezing 3B must not rewrite 7B outputs" then holds by
  construction: the 3B calibration freeze is in its own directory (`nvidia-campaign-v4-dev-3b`),
  and the FINAL directory is frozen once.
- **Order B (3B calibrated after the 7B FINAL).** Needs FINAL split into two campaigns
  (7B: E3 + E6; 3B: E5) **and** a change of the freeze command, because FINAL mode always
  requires both models and no 3B-only model set is accepted.

The reviewer's note assumed the 3B freeze runs after the 7B FINAL. Under order A it does not.
Either order satisfies "freeze before FINAL" for each model; order A needs no change on the
measurement path.

## 2. `collect`

1. **Chain.** `campaign_main` → `_run_collect_cmd` → gates → `CampaignRunner(runs=...)` →
   `resume_collection()` → per run: ledger `STARTED`, `plan_cell_warmup`, warm-up and drain,
   `backend.execute_run` → `NvidiaRuntime.execute_run`.
2. **Config and runs.** The config is resolved from `campaign_config_path` (runtime config or
   hooks), else `<config dirs>/<campaign_id>.toml`, else
   `workload/workloads/campaign.json`. `expand_runs(cfg)` is called once (`:5438`); the only
   filters are the runtime-config keys `run_ids` and the two budget overrides (`:5439-5455`).
   There is no filter by model, stage or split. The test hook `runs` bypasses the config.
3. **Existing gates** (sixteen, in order): assets receipt, `--manifest` authorisation, manifest
   and approvals integrity, GPU and image identity, calibration-reuse and drift checks, the 7B
   model-freeze bundle with the O2 deadline binding (FINAL only), config and run list, the MIX2
   weights refusal, open-loop schedule verification, release digests, per-run
   `FROZEN_WARMUP_SCHEDULE`, health, then the runner's own ledger and authorisation checks.
4. **Refusal styles.** A `ValueError` raised inside collect is swallowed by
   `except Exception: return 2` with no message. Only the MIX2 gate prints a message
   (`collect refused: ...` to stderr, then `return 2`, `:5460-5463`).
5. **Operator parameters** reach collect through `manifest/runtime-config.json` (or the file
   named by `PAPER1_NVIDIA_RUNTIME_CONFIG`); collect has no semantic CLI flags. Operator paths
   are confined to the campaign directory.
6. **No `project_root` on the pod.** The transfer bundle has `configs/` but no `docs/`; a path
   such as `docs/decisions/<record>.json` does not exist there.

## 3. Proposal for wiring the two gates

1. **Sample-size record location.** `[final_sample_size] record` is resolved relative to the
   **campaign directory** (for example `manifest/e3-final-sizes.json`), copied there by the
   operator; the gate re-hashes it against `record_sha256` from the config, so the location does
   not weaken the binding. `require_final_executable(cfg, campaign_dir)`.
2. **Gate (i), whole collect.** Called right after the config is resolved and before
   `expand_runs` (`:5438`), in the MIX2 style: print `collect refused: <reason>` and return 2.
   It is a no-op for schemas below 1.3.0 and for campaigns without FINAL stages. With the test
   hook `runs` there is no config in scope; the gate is then skipped, as every config-derived
   gate is today.
3. **Gate (ii), E5 runs.** A pre-pass over the selected runs next to the MIX2 gate: if any run
   is E5, the runtime-config keys `model_freeze_receipt_path_external3b` (campaign-confined) and
   `model_freeze_receipt_sha256_external3b` must be present and match, otherwise the whole
   collect is refused with the list of E5 runs. A refusal per run inside the runner is not
   proposed: no existing gate skips a single run, and the runner has no parameter to carry the
   receipt.
4. **Weakness to decide on.** Unlike the 7B receipt, the 3B digest would come from the runtime
   config, which the operator can edit; it is not sealed in the main manifest. Under order A the
   3B model freeze exists before the FINAL scenario freeze, so the digest **can** be sealed in
   the main manifest at freeze time, exactly as for 7B. That is the stronger binding and costs
   one more key in `build_main_manifest`. Proposed: seal it (order A).
5. **Also on this path:** the 7B bundle fallback to `nvidia-campaign-v2-dev` should not apply to
   a v4 campaign (it would pick up a v2 bundle if one sat next to it). Proposed: for schema
   1.3.0 the bundle location must be given explicitly.

## 4. Tests asked for by the review, and how they can be done

| Change | Entry point | Needs the v4 asset builder (S7)? |
|---|---|---|
| Freeze passes the quantile-label switch for schema 1.3.0 | `prepare_candidate_main_manifest` on seeded qualification files for `nvidia-campaign-v4-dev`, recording the keyword | No |
| Q7 invariant: a later freeze does not touch an existing freeze | freeze `v4-dev` (7B), hash its tree, freeze `v4-dev-3b` in its own directory, re-hash; then re-run freeze in the first directory after adding 3B files and check it returns 2 with the tree unchanged | No |
| Refusal to guess stage and load from a v4 run id | `load_open_loop_skeletons_from_workload` on a temporary skeleton file | No |
| ETA budget filter with a GAMMA_RENEWAL run | `campaign_main(["estimate", ...])` with hook probes and the v4-final config | No |
| Collect-time open-loop filter with a GAMMA_RENEWAL run | `campaign_main(["collect", ...])` with hooks `runs` and a fake backend, on a directory seeded in memory | No, but the hook `runs` path bypasses the config, so it does not exercise the gates of §3 |
| Gates of §3 through collect with a real v4 config | `campaign_main(["collect", ...])` without the `runs` hook | Yes (collect resolves schedules from built assets) — after S7 |

New tests go into new files (the existing workflow tests are digest-pinned).

## 5. Not verified

- The delegated pass did not execute `freeze` or `collect`; the statements above are read from
  code. "Atomic publication" of the schedule directory is inferred from names, not read.
- The delegated pass predates step 3; its findings that a GAMMA_RENEWAL run could not be
  collected, was counted as closed loop in the ETA and was dropped from the open-loop list
  describe `cf9da07` and are what commit `1855fdc` changed. That those changes are sufficient
  end to end is not shown until the tests of §4 exist.
