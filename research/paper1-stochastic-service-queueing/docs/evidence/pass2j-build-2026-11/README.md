# Image 2j (2026-11-27): gate, build and local in-image checks, before any pod

**What 2j is.** Release `044b1fd7…2eeb` (98 files), built after the release-root fix (`docs/evidence/release-root-fix-2026-11-27/`).

**Approval and constraints:**
- The local build was approved in chat: "sửa hết xong rồi chạy lại 1 thể", taken as permission for the whole local, free sequence.
- No GPU, no rental, no weight download.
- **Not pushed.** A push and a T9 each need their own approval.

## 1. Gate (full suite, `--gate`, on `2a44f3d`)

- Result: 16 failed, 4312 passed, 10 skipped, in 1 h 40 min (`gate/`).
- **15 are exactly `tests/baseline-failures.txt`.**
- **The 16th was a defect I introduced in the test harness**, not in `src`:
  - In `2a44f3d`, an inline comment in `chain.run_estimate` swallowed the `env` argument.
  - So `test_estimate_unresolved_on_a_forced_error_rate` failed with `TypeError: _run() missing 'timeout'`.
  - Fixed in `d1ecde2`.
- After the fix, both T3 files were rerun under `--gate`: 10 passed, 3 skipped. The 3 skipped are the Linux-only tests (`gate/t3-files-rerun-after-fix.txt`).
- `tests/` is not release-tracked, so the release is unchanged.

## 2. Build (`scripts/build_with_prepull.sh`, source `cec17b0`)

**First two attempts failed at the by-digest pull of uv, before any build step:**
- Attempt 1: ghcr.io "failed to fetch anonymous token".
- Attempt 2: "not found".
- The digest still resolved on the registry (`imagetools inspect`, HTTP 200), and a direct by-digest pull succeeded.
- Attempt 3 then passed. Logs: `build-attempt{1,2}-failed.log.gz`.

| Item | Value |
|---|---|
| Manifest digest (receipt `built_image_digest`, = `image-loaded.inspect-id`; R24 passed) | `sha256:4def3ac2ca776d6678c7a24f4d39e9062c9ee27e23e7421faf1ea02d8c9a53ad` |
| Config digest (`image.iid`) | `sha256:60781f5648b050808559dfb38e6d2b3f9f265d2b9b0e79e4e21883c2c2c610a7` |
| Loaded index (`image-loaded.iid`) | `sha256:ac6dee7a79719c8df630c2a0e85c91b6e56da90c6fcef55e339e4af5c2ecb9cb` |
| OCI `.tar.zst` SHA-256 | `885bc2c2241fe5bed625c5b227e7db4c5c426acb0c4989540ce376daabda3c05` |
| Release / build code | `044b1fd7…` / `2258c84a…` |
| Tokenizer gate | PASS; recount manifest `0bc74465…` |
| Wall time (attempt 3) | 14:49:34–15:02:58 UTC |

## 3. In the image (`in-image/`, `--network none`)

The check was run twice:
- once under Docker's `ENV` (`check-docker-env.txt`);
- once as a **non-interactive SSH command through the image's own sshd** (`check-ssh-noninteractive.txt`). That is how T9 starts its run.

**Results:**
- **A. Release proof.** `release-check` rc 0, `release_ready` true, 98 files, none missing or mismatched. All 65 installed modules are byte-identical to `src/paper1` of the build commit.
- **B. Release resolution, both modes:**
  - `estimate --release /opt/paper1/environment/nvidia/release.json` and the same for `collect`: OK.
  - v4 estimate without `--release`: `RELEASE_ARGUMENT_REQUIRED`.
  - `--release <campaign copy>`: `RELEASE_ROOT_NOT_FOUND`, naming the two paths tried.
  - `paper1ctl estimate --help` lists `--release`.
- **Over SSH without `session.env`:** `release_root()` refuses with `RELEASE_ROOT_NOT_FOUND` (it no longer returns a wrong path), and the vLLM source check names it.

## 4. Pod test bundle inside the image (`bundle-check/`)

The bundle is `t3-tests.tgz` (`c909324c…0c9c`, from `cec17b0`; tests, analysis, **configs**, sign helper). It was unpacked as `/workspace/t3`, read-only, with `T3_PROJECT_ROOT=/opt/paper1`:
- `--collect-only` on the two T3 files and the two Linux unit-test files: 27 collected, rc 0.
- The tests that need no preflight passed: **22 passed**, 3 deselected (the three chain scenarios).
- These include `test_forced_error_rate_is_unresolved_through_the_real_runtime`, which failed on the 2i pod for the missing `configs/`, and the 5 Linux unit tests.

## 5. Local chain in the image, with faked hardware (`local-chain/`)

**Not a T9.** The Mac's Docker VM (10 vCPU, 8 GB) is below the release minimum (16 vCPU, 64 GB, 100 GB free on `/workspace`). `T3_LOCAL_FAKE_HARDWARE=1` answers only those three probes as on a pod (`tests/t3_fake_vllm/preflight_seam.py`); every other probe is real.

The image is amd64, run under emulation on an arm64 Mac. Both T3 files ran under `--gate` from 15:09Z. The run was stopped at the researcher's word at about 16:00Z (`stopped_by_operator_utc`).

| Step | Result |
|---|---|
| Preflight (faked vCPU, RAM, free disk) | passed, in both tests that reached it |
| Qualify, in `test_production_qualify_on_the_fake_engine` | **failed** the overhead-fidelity gate: `BA_FIDELITY_OUT_OF_BOUNDS_external3b_burst4`, B/A latency [0.972, 1.104] against [0.95, 1.05] (`qualify-test-*`) |
| Qualify, in the full chain | **passed** (rc 0, `chain-qualify.log`) |
| **Estimate with `--release` (the mid-estimate `/metrics` fault step)** | **ran in the image.** The release resolved, the qualification server started, and both replicates sent requests and failed on the injected HTTP 500 (`estimate-fault.log`). rc 2, as this fault step expects. **No `NO_RELEASE`** |
| Chain assertion after the fault step | **failed**: a `server-13180.pid` file was left (`stale-pid-files.txt`). It was written at 15:34Z **during qualify**, by a 3B qualify server that exited without its `finally` (the server process was gone) |
| Scenario file | stopped during its fixture's qualify |

**Reading (inferred, not shown):**
- The fidelity failure and the stale pid file are effects of emulation: slower, noisier timing and shutdown under amd64 emulation.
- On the 2i pod, both steps passed with the same qualify and stop code; 2j changes neither.
- That the post-qualify stages are timing-dependent is why they are Linux-only (decision 2026-11-21).
- **Not covered locally:**
  - the full chain past the fault step;
  - the DISAGREE and PROBE_TIMEOUT scenarios;
  - the cap on the wire;
  - estimate durations.
- These need T9 on a pod.

## Kept off-repo

`~/paper1-builds/pass2j-2026-11-27/` holds the OCI archive, the uncompressed `.tar` (8.57 GiB), the local chain workspace (assets 20 GB) and the bundle check.
