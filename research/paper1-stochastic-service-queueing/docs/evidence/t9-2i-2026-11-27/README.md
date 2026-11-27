# T9 on image 2i (2026-11-27): RED, a source defect in the v4 capacity qualification

Run on a Runpod CPU pod after the researcher's "Duyệt T9". The run followed the CPU-pod sheet `docs/plans/2026-11-21-paper1-pass2e-t3-cpu-pod-sheet-plan.md` section 13, with the caps the researcher loosened: checkpoint at 6.6 h, hard cap 10 h.

**Verdict: RED.**
- The full chain and all three v4 estimate scenarios failed.
- They failed on one defect in `src/paper1/nvidia_commands.py`. It shows only when `paper1` runs as an installed package, as it does in the image. It cannot show on the Mac.
- Following the sheet, the failure was not retried on the pod. The evidence was packed, the pod and the volume were deleted, and the defect is reported here.
- **T1–T3 of the review (2i) are not met.** The new estimate path never got past qualification.

| Item | Value |
|---|---|
| Pod | `jt7r7py91k2hkj`, `cpu3g` 32 vCPU / 128 GB, Secure, EU-RO-1, 1.28 USD/h (`get-cpu-type` read: availability HIGH, 0.04 USD per vCPU-hour); template `ek99e8rcua` (`paper1-harness-2i`), image `…@sha256:2aa33e4d…be7d` (the pod's pull log printed this digest) |
| Volume | network volume `5yincsvkda`, 200 GB STANDARD at `/workspace` (fuse, `mfs#euro-3`) |
| Code under test | The image's `/opt/paper1`, release `83dd821e…`. `/workspace/t3` held `tests/`, `analysis/` and the sign helper from commit `a7c8977` (`t3-tests.tgz` `2f5056ea…2199`). No `src` file was copied |
| Timeline (UTC) | Pod created 10:04:58; image pulled and container started 10:10:50; P2b–P5 10:13–10:16; T3 10:16:50–11:15:39 (58 min 46 s); unit tests, packing 11:16–11:17; pod and volume deleted 11:17 |
| Cost | Balance 58.58 → 57.04 USD (`get-balance` before and after): **about 1.54 USD** |
| Deletion | Evidence archive `t9-2i-evidence.tgz`, SHA-256 `77f0647a…2ab3`, matched on the pod and the Mac (`pod/remote-tar.txt`, `pod/t9-2i-evidence.tgz.sha256`). Kept off-repo at `~/paper1-results/t9-2i-2026-11-27/`. Then the pod and the volume were deleted; `list-pods` and `list-network-volumes` both read back empty |

## Pre-run steps (all passed)

| Step | Result | Evidence |
|---|---|---|
| P2b / C3 | 32 vCPU, `cpu.max` max, `memory.max` 128 GB, `/workspace` its own mount, release `83dd821e`; `nofile` soft 1024, hard 524288 (hard ≥ 2304); no `ulimit` in the run script | `pod/p2b-c3-hardware.txt`, `shell-ulimit.txt` |
| P3 | SHA-256 of the tests tarball, lag probe, build receipt and run script matched. `t3-venv` has pytest 9.1.1. `paper1` is the harness venv's copy; the harness venv has no pytest | `pod/p3-copy-venv.txt` |
| P4 | Weights 20 GB in 13 s. `REVISION` digests `0ea063dd…` (7B) and `702c40b8…` (3B). `prepare-assets` rc 0 in 45 s, with `verified`, `full_weights_ready` and `execution_ready` true | `pod/p4-*.txt` |
| P5 | Dispatch lag p99 0.348 ms at 6 rps (limit 8.33 ms) and 0.238 ms at 12 rps (limit 5.00 ms); sleep overshoot p99 0.071 / 0.083 ms | `pod/p5-lag-before.txt` |

## T3 result (`--gate`): 5 failed, 8 passed (`pytest.log.gz`, `junit.xml.gz`, `rc` = 1)

| Test | Result | Time |
|---|---|---|
| `test_production_qualify_on_the_fake_engine` | passed | 918 s |
| `test_full_rental_day_chain_on_linux` | **failed** at the real estimate (`assert 2 == 0`) | 1 608 s |
| `test_estimate_unresolved_on_a_forced_error_rate` | **failed**: reason `QUALIFICATION_RUN_FAILED … NO_RELEASE` where `COMPLETION_RATIO_BELOW_099` is expected | 948 s, including the shared qualify fixture |
| `test_estimate_replicates_disagree_when_replicate_2_is_slower` | **failed**: `UNRESOLVED` where `CAPACITY_REPLICATES_DISAGREE` is expected | 21 s |
| `test_estimate_stops_on_a_check_probe_timeout` | **failed**: capacity `UNRESOLVED` where `RESOLVED` is expected before the probe | 20 s |
| `test_forced_error_rate_is_unresolved_through_the_real_runtime` | **failed**: `FileNotFoundError: /workspace/t3/configs/nvidia-campaign-v1.toml` (finding F-T5-1 below) | 0.3 s |
| The seven other scenario-file unit tests (knobs, wire-check reader, signed values) | passed | — |

The three scenarios no longer skip on Linux (T1 asked for "passed, not skipped"). They ran and failed.

**Chain stages reached** (`chain-logs/`):
- preflight, qualify, install and sign for estimate: rc 0;
- the mid-estimate `/metrics` fault: its own assertions passed (a reason printed, no `server-*.pid`, port free);
- then the real estimate: rc 2.

Freeze, rehearsal and the reduced pilot never ran.

## The defect

Both closed-loop qualification replicates of `main7b` stopped before any request was sent (`chain-logs/estimate.log`):

```
replicate 1 (seed 1101): UNRESOLVED QUALIFICATION_RUN_FAILED: ValueError: CAPACITY_QUALIFICATION_NO_RELEASE: digests of …/campaigns/nvidia-campaign-v4-pilot/manifest/release.json do not verify
replicate 2 (seed 1102): (same)
estimate refused: CAP_REP_STATUS_RESOLVED_OR_CAP_REP_LAMBDA_CAP_HAT_IS_NONE
```

**Cause** (read in the code; reproduced on the local 2i image, `local-2i-release-copy-repro.txt`):
- `_qualification_release_arg` (`nvidia_commands.py:4143-4163`, added by `6fc7cf0`, amendment B2) verifies the campaign's copy `manifest/release.json` with `_verify_release_digests(…, allow_repo_fallback=True)`.
- For a copy outside `environment/nvidia/`, the repository root falls back to `Path(__file__).resolve().parents[2]` (`nvidia_commands.py:413`).
  - On the Mac, `__file__` is under `src/paper1/`, so that root is the project, which has `pyproject.toml`.
  - In the image, `paper1` is installed under `/opt/paper1-harness-venv/lib/python3.12/site-packages/paper1/`, so the root becomes `…/lib/python3.12`, which has no `pyproject.toml`.
  - The copy therefore never verifies there.
- In the image: copy `False`, original `/opt/paper1/environment/nvidia/release.json` `True`.
- `collect` does not hit this, because the chain and the guide pass `--release /opt/paper1/environment/nvidia/release.json`. That file verifies by its `environment/nvidia` location. `estimate` has no such argument for the qualification runtime.

**Why the gates missed it:**
- B3 and G1 run on the Mac, where the fallback works.
- The Mac-runnable UNRESOLVED scenario passed there.
- The in-image local checks (2i) ran release-check and the Linux probe tests, not an estimate.

## Findings

- **F-T9-1 (src, blocks).** The defect above. It needs a source fix, a release re-cut, a new image and a new T9. A fix proposal is in the report to the researcher; nothing was changed.
- **F-T5-1 (test staging).** `test_forced_error_rate_is_unresolved_through_the_real_runtime` opens `configs/nvidia-campaign-v1.toml` relative to the working directory. The pod tarball carries `tests/` and `analysis/` but not `configs/`. Next time, add `configs/` to the archive. It passed on the Mac.
- **F-T5-2 (post-check script).** `t9_post_checks.py` stopped with `expected one chain campaign under /workspace/t3-tmp, found []` (`post-checks.log`). The chain failed before it made the campaign the script looks for, so no post-check was assessed. This is not a separate defect, but the script gives no partial report.
- **Not reached, so not verified:**
  - the cap on the wire (T2);
  - the estimate duration and replicate differences (T3);
  - the rehearsal, the SIGTERM / SIGKILL / `/metrics` stages;
  - the Mac C8R6–C8R7 steps (T4, Mac side).

## Linux unit tests (passed, no skip)

`test_signal_controlled_stop.py` (signal mid-command 15 and 1; SIGKILL then `stop-owned`, with the `PORT_IN_USE` branch; handler raises once) and `test_lifecycle_server_stop.py::test_the_vllm_holding_the_port_is_found_without_a_registry`: **5 passed, 0 skipped** (`unit-pytest.log`, `unit-junit.xml`).

**No A100 rental: T9 is not green.**
