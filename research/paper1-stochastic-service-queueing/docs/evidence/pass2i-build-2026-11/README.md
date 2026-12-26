# Image 2i build (2026-11-27): evidence

**How it was built:**
- On the researcher's Mac: Docker Desktop 29.4.0, linux/amd64 under emulation.
- Command: `scripts/build_with_prepull.sh --out-dir ~/paper1-builds/pass2i-2026-11-27/out-build`. That wrapper runs the timed by-digest pre-pull, then `environment/nvidia/build-release.sh` unchanged.

**Source and approval:**
- Source: commit `63f08c8`.
  - Its release descriptor is the one cut at `9643df1` (`83dd821e…`).
  - The two commits after `9643df1` add only `docs/` and `tests/known-flaky.txt`. None of these are release-tracked.
  - The working tree differed only in `graphify-out/` and `.DS_Store`, outside the build context (`working-tree-at-build.txt`).
- Approved in chat on 2026-11-27 ("Duyệt build 2i"), after:
  - B3 was accepted under the known-flaky rule;
  - the F4 item-7 reproduction came out as case A.

**Constraints:**
- No GPU, no rental, no weight download.
- Registry calls: only the two by-digest base pulls that `build-release.sh` makes. Both images were already present locally; the pull reported "Image is up to date".
- **Not pushed.** A push needs its own approval.

## Build

| Item | Value |
|---|---|
| Built image, manifest digest (linux/amd64; receipt `built_image_digest`) | `sha256:2aa33e4ddce48d0eb79dd33295d888685d37aefec8bb99b04d1cbd4feffabe7d` |
| Image config digest (`image.iid`, receipt `built_image_id`) | `sha256:daead109b150f311254d10b2011f99b8062c4dd16aec9b258b3b3eb6ac2c94bf` |
| Loaded image in the local store (`image-loaded.iid`; manifest list with the attestation) | `sha256:cdf4cea5948df31b33cec77dc0b569ceeb47e7f0ad2bc02f42a02a0504cbe52b`, tag `paper1-nvidia-harness:0.1.0` |
| `image-loaded.inspect-id` (the R24 check of `build-release.sh`) | `sha256:2aa33e4d…be7d`, equal to the manifest digest. The check passed; the feared exit 5 did not occur |
| OCI archive `.tar.zst`, SHA-256 | `721599754c0ae0df2414aa342bd0ade5b79129cf581f597e31320ad4955d6d0f` (8.32 GiB) |
| Base images, by digest (`digest-pulls.json`) | vLLM `e1c1ff1a…3f97`, uv `031ddbc7…8e2d` |
| Release descriptor SHA-256 (receipt, and in the image) | `83dd821e1040196ebbdb163e2061bae696baa83c6a5125921b268f6a72415ff3` (98 tracked files) |
| Build code SHA-256 (receipt) | `110375d8e80eaa9ccfae14dc8b79f8a7f7eb43aac5d41380bc22d19d3f0ac1ac` |
| Tokenizer gate R0–R4 | `PASS`: exact-match rate 1.0, no dropped or pending prompt; recount manifest SHA-256 `7f97a25f…117e` |
| Wall time | 09:28:10–09:42:22 UTC (about 14 min), first attempt |

**Image 2h is still in the local store:**
- Index `sha256:6d379de8…e151`, with the linux/amd64 manifest `66d430de…9c67` Available.
- Its tag is now only `tuanquang1811/paper1-nvidia-harness:0.1.0`. The local tag `paper1-nvidia-harness:0.1.0` moved to 2i.
- Checked through the Docker API (`images/json?manifests=true`).

## Inside the image

Proof file: `in-image/in-image-release-proof.txt`. The container ran with `--network none --read-only`, script `in-image/check.py`.

- `release.json` SHA-256 is `83dd821e…`.
- `paper1ctl release-check --descriptor-only`: rc 0, `release_ready` true, 98 files verified, none missing or mismatched.
- `uv 0.6.6`. `paper1` is the harness venv's copy.
- **All 65 installed `paper1` modules are byte-identical to `src/paper1` of the build commit**, which was mounted read-only. The list of differing modules is empty.
- The amendment values are present:

| Item | Value |
|---|---|
| Capacity method (B2) | `CLOSED_LOOP_MU16` |
| k | 16 |
| Completions skipped | 100 |
| Qualification directory | `capacity-cl` |
| Completions | (1 600, 3 200) |
| Replicates | (1, 2) |
| Budget factor | 2.0 |
| `mu16_from_trace` | present |
| Check probe (X1) | rate fraction 0.8, window 480 s, sub-window 120 s |
| Warm-up watchdog margin (B3) | 60 s |
| Quiescence probe wait | 60 s |
| Consecutive-failure limit | 3 |
| `resolve_unconfirmed_stop` | present |
| Local-failure reasons | the six L4 reasons |

- `output_max_tokens = 1024` is present in the v4 pilot, main and dev configs (`in-image/output-cap.txt`). The configs are release-tracked, so `release-check` verifies their bytes.
- `ulimit -n` in the Docker Desktop container is 1048576 soft and hard. This is not the Runpod value.

## Linux-only tests that run here (B4 "seven Linux skips")

The seven non-T3 tests that skip on the Mac (G3 list) were run inside image 2i:
- container flags: `--network none --read-only`;
- `T3_PROJECT_ROOT=/opt/paper1`, so the code under test is the image's own;
- `tests/` and `analysis/` from `git archive 63f08c8`, mounted read-only;
- pytest 9.1.1 from the Mac venv's pure-Python packages, mounted read-only. Nothing was downloaded and nothing was installed into the image.

`analysis/` is needed only because `test_nvidia_preflight_pass2d.py` imports `analysis.preregistered` at module level. The image does not carry it, by design.

| Test | Result |
|---|---|
| `test_lifecycle_server_stop::test_the_vllm_holding_the_port_is_found_without_a_registry` | passed |
| `test_nvidia_preflight_pass2d::test_real_linux_default_mounts_source_is_readable` | passed |
| `…::test_real_linux_workspace_disk_probe_returns_a_number` | passed, in a second run with `/workspace` mounted (it skips without its own mount) |
| `…::test_real_linux_listening_sockets_probe_parses_this_host` | passed |
| `…::test_real_linux_cgroup_cpu_accounting_reads_this_host` | passed |
| `…::test_in_image_vllm_source_exposes_the_pinned_kv_metric` | passed |
| `…::test_in_image_vllm_request_logging_is_off_by_default` | passed |

Logs and JUnit files are in `linux-tests/`.

## Not run here: the three Linux-only T3 tests

These are:
- `test_full_rental_day_chain_on_linux`;
- `test_estimate_replicates_disagree_when_replicate_2_is_slower`;
- `test_estimate_stops_on_a_check_probe_timeout`.

Four B4 items live inside them:
- the cap-on-the-wire assertion;
- the estimate time against its limit;
- whether the fake engine's replicates disagree by chance;
- the three tests themselves.

**Why they cannot run here:** each runs the real `paper1ctl qualify` preflight. That preflight requires at least 16 vCPU and 64 GB of RAM (`nvidia_qualification.py:97-98`, the release defaults). The Docker Desktop VM has 10 CPUs and 8 GB, and the Mac itself has 10 cores and 32 GB, so no Docker setting reaches the floor. Faking the preflight would change what the tests check, so it was not done.

**Where they run:** T9 on a CPU pod, as for 2g and 2h (32 vCPU, 128 GB). The pod is billable and needs its own approval.

**Which limit applies to the estimate time:**
- In the T3 chain, `tests/t3_fake_vllm/chain.py:158` gives the stage limits as `STAGE_LIMITS = {"qualify": ("7200", "5.0"), "estimate": ("14400", "10.0")}`, that is, the authorization seconds and USD per stage.
- `paper1ctl(...)` has a subprocess timeout of 7 200 s (`chain.py:306`).

**Not verified:** none of the four B4 items above.

## Kept off-repo

The build directory `~/paper1-builds/pass2i-2026-11-27/` holds:
- the OCI archive `.tar.zst`;
- the uncompressed `.tar` (8.57 GiB), which the 2h build directory does not have;
- the test staging folders.
