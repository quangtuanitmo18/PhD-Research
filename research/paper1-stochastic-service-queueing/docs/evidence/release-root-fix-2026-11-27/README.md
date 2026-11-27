# Release-root fix after T9 on image 2i (2026-11-27): X1–X6 of the reviewer ruling

**Cause.** T9 on 2i (`docs/evidence/t9-2i-2026-11-27/`) stopped every v4 qualification replicate with `CAPACITY_QUALIFICATION_NO_RELEASE: … do not verify`.

**Permission.** The researcher gave it in chat ("Cho phép sửa src"), within the scope X1–X6. Category A: no estimator, split or threshold changed.

**Commits:**
- `2a44f3d`: the fix and release re-cut `83dd821e` → `044b1fd7`;
- `d1ecde2`: the chain harness fix found by the gate;
- `cec17b0`: the local fake-hardware switch.

## X1: one release resolver for estimate and collect

`resolve_stage_release` in `nvidia_commands.py` is used by both stages:
- The descriptor is the `release_manifest` hook, else `--release`.
- A v4 campaign without it is refused `RELEASE_ARGUMENT_REQUIRED`.
- **`estimate` now takes `--release`**, exactly as `collect`. For a v4 campaign it is resolved after the campaign's own refusals (scenario freeze, FINAL runs, qualification config) and before any server work.
- The closed-loop qualification runtime receives the resolved release; `_qualification_release_arg` is removed.
- Older campaigns behave as before:
  - estimate reads no release;
  - collect checks the campaign copy, as before.
- The chain harness (`chain.py`, `test_t3_rental_day_chain.py`) and guide C7 pass `--release "${PAPER1_RELEASE_MANIFEST}"`. The guide lists the three refusal codes under C7.

No reason was found why the explicit argument is worse. `session.env` already exports `PAPER1_RELEASE_MANIFEST`, and collect and preflight already take it.

## X2: reason codes

| Code | When |
|---|---|
| `RELEASE_ROOT_NOT_FOUND` | No release tree is found. The detail names every path tried: the descriptor's directory, then the installed module's `parents[2]` |
| `RELEASE_DIGESTS_DO_NOT_VERIFY` | A tree is found, but the digests do not match it |
| `RELEASE_NOT_FOUND` | The file is missing or unreadable |
| `RELEASE_NOT_AN_OBJECT` | The file is not a JSON object |
| `RELEASE_ARGUMENT_REQUIRED` | A v4 stage has no explicit release |

`nvidia_release.release_root()` raises `ReleaseRootNotFoundError` (RELEASE_ROOT_NOT_FOUND) instead of returning a wrong path.

## X3: class sweep

Every place in `src/paper1` that derives a path from `__file__`, the working directory or an environment variable.

**How each was resolved.** By running `x3/probe.py` in the **2i image**, in three modes:
- `docker run` (Docker ENV);
- a non-interactive SSH command through the image's own `sshd`;
- an SSH login shell.

Outputs: `x3/*.json`. **The image's `PAPER1_*` variables exist only as Docker `ENV` and in `/etc/profile.d` (login shells). A non-interactive SSH command has none of them.** This was confirmed by running.

| Site | Production path? | In the 2i image | Change |
|---|---|---|---|
| `nvidia_commands.py:413` repo fallback of `_verify_release_digests` (campaign copy) | yes: v4 qualification, collect without `--release` | **wrong** in all modes: `…/lib/python3.12`, no `pyproject.toml`; copy never verifies | X1/X2: explicit release; fallback failure is RELEASE_ROOT_NOT_FOUND |
| `nvidia_release.release_root()` `:262`, used by `pinned_installed_vllm_files` `:274` and `nvidia_qualification:993` (qualify D5) | yes, qualify | right with the variable (Docker, login shell); **wrong path over non-interactive SSH** | refuses with the paths tried; the manifest error names it |
| `nvidia_commands.py:494` default release for the assets receipt | estimate, freeze, collect when no release is known | `…/lib/python3.12/environment/nvidia/release.json`, missing | uses `release_root()`, else fails closed. Estimate and collect now pass the release |
| `nvidia_commands.py:3949` open-loop workload fallback (`release-assets-v1`) | collect fallback after the campaign's own workload | missing path | `release_root()` or skipped |
| `nvidia_commands.py:6224-6231` config directory discovery (cwd, then `parents[2]/configs`) | init / resolve campaign TOML | cwd `configs` absent; `parents[2]/configs` missing | `release_root()/configs` or skipped |
| `nvidia_contract.py:2068` base v1 study config (`build_amended_*_toml`) | no: Mac tooling (`cli.py`, `pilot_report.py`) | missing; `FileNotFoundError` | none (not on a pod path) |
| `nvidia_release.py:4114`, `nvidia_commands.py:7864` (`build-assets-v3`), `:9112/9125` (`release-bundle`) | no: Mac release and asset build commands | — | none |
| `engine_event_commands`, `engine_overhead_*`, `readiness` `_PROJECT_ROOT` | no: MLX / Mac engine-overhead tools | `…/lib/python3.12` | none |
| `vllm_admission.py:399` cwd for a relative admission log path | server process; the harness passes absolute paths | — | none |
| `nvidia_commands.py:800/812` `PAPER1_NVIDIA_RUNTIME_CONFIG`, `PAPER1_NVIDIA_BASE_URL` | after the campaign's own `runtime-config.json` | unset over SSH; the campaign file is first | none |
| `nvidia_qualification.py:851` upstream Python | yes | `/usr/bin/python3` in every mode (falls back to the same file) | none |
| `nvidia_runtime.py:3922-3995` server Python, asset root, receipt | yes | The campaign's runtime config has no `upstream_python` (read in the local chain's `runtime-config.json`). So the server Python is `PAPER1_UPSTREAM_PYTHON` when set (Docker, login shell: `/usr/bin/python3`), else `python3` on PATH, which over non-interactive SSH is `/usr/bin/python3` (`x3/ssh-noninteractive.json`). Right in all three modes, but by PATH order, not by contract | none in this cut. For the DEV image: name the upstream Python in the runtime config |
| `nvidia_qualification.py:1125`, `:2457-2460` `PAPER1_MODEL_ASSET_ROOT`, `PAPER1_ALLOW_*` | yes | optional overrides; unset is the signed default | none |

## X4: tests

**(a)** `tests/test_release_root_installed_layout.py` fakes the installed layout by pointing the module's `__file__` into a fake `site-packages`:
- Before the fix: 7 failed, 1 passed (`x4a-red-before-fix.txt`).
- After the fix: all pass.

**(b)** The in-image checks on image 2j are in `docs/evidence/pass2j-build-2026-11/`.

## X5: UNRESOLVED scenario

`test_estimate_unresolved_on_a_forced_error_rate` asserts, per replicate, `(status, reason) == ("UNRESOLVED", "COMPLETION_RATIO_BELOW_099")`. It also asserts:
- a completion ratio in (0.94, 0.96);
- `d16` ≥ 1600;
- injected HTTP 500 count = failed requests.

On the pod (2i) it failed on exactly that assertion, with reason `QUALIFICATION_RUN_FAILED … NO_RELEASE` (`t9-2i-2026-11-27/pytest.log.gz`). It cannot pass for another reason, so it was not tightened.

## X6: pod bundle

`git archive` now carries `tests analysis configs docs/plans/…sign-helpers.sh`:
- `t3-tests.tgz` `c909324c…0c9c` from `cec17b0`;
- CPU-pod sheet section 14.

`test_forced_error_rate_is_unresolved_through_the_real_runtime`, which failed on the pod without `configs/`, passes from that bundle inside image 2j.
