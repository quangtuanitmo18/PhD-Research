# T6 Round 3 — bounded fixes and offline verification

Handoff date: 2026-10-25 (Europe/Moscow).

Scope: the three findings from Round 2 only. Round 3 is the final review round.
T5 was not reopened. No Docker build/push, model download, GPU execution, provider
operation, Git staging, commit or push occurred.

## Fixes

1. Dockerfile now copies exactly the two pinned tokenizer directories and the
   pinned vLLM source directory into `/opt/paper1/inputs/upstream`. The new test
   materializes the project COPY destinations from a staged context and verifies
   that installed layout. This is an offline layout test, not a Docker build.
2. New asset materialization and transfer packaging require absent destinations,
   including refusal of existing empty directories. Content and receipt are staged
   together and published with one no-replace directory rename. Failure injection
   at receipt writing and final publication verifies no output is published and
   retry works. Materialization requires the default in-root receipt, implicit or
   explicit; custom receipt locations remain supported for in-place verification.
3. Prepared-assets receipt status is checked for string type before set membership.
   Lists/dicts now produce failed reports instead of TypeError.

Changed implementation files: `src/paper1/nvidia_release.py`,
`environment/nvidia/Dockerfile`, regenerated `environment/nvidia/release.json`.
Regression tests: `tests/test_nvidia_release.py`,
`tests/test_nvidia_release_integration.py`. No dependency changes.

## Verified results

- RED before source fixes: **6 failed, 4 passed, 29 deselected** for `-k r3`.
  The failures reproduced all three findings; the four passing cases checked
  already-safe fresh-destination failure paths.
- GREEN: **10 passed, 29 deselected**, repeated after EOF whitespace cleanup.
- Broad scoped regression: **270 passed, 2 skipped in 105.90 seconds**.
  Both skips were loopback TCP acceptance tests blocked by sandbox permissions
  (`127.0.0.1`, `Operation not permitted`). They were not counted as passes.
- The exact two skipped tests were rerun outside sandbox with approval:
  **2 passed in 113.55 seconds**. This was CPU/local HTTP only, no external service.
- Separate vLLM admission regression: **52 passed**.
- Targeted Ruff, shell syntax and `git diff --check`: passed.
- Strict fix-only patch replay (`git apply --whitespace=error`): passed;
  all five reconstructed files match final workspace bytes.
- **8/8** historical checkpoints match section 3 of the remediation baseline.
- **5/5** T5 accepted source/test files match `t5-final-acceptance-2026-10-23.md`.
- `build-release.sh --verify-context-only`: passed; all **73** descriptor source
  files verified. This does not establish image readiness.
- `graphify update .`: completed AST-only, no LLM calls. Generated graph artifacts
  updated; community labels changed and semantic relabeling was not run.

Commands (from the project directory):

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py -k r3
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_campaign.py tests/test_nvidia_evidence.py tests/test_nvidia_qualification.py tests/test_nvidia_runtime.py tests/test_nvidia_contract.py tests/test_nvidia_calibration.py tests/test_vllm_admission.py tests/test_nvidia_workload.py tests/test_warmup_clock_contract.py tests/backends/test_openai_stream.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_warmup_clock_contract.py::test_local_http_sse_warmup_end_to_end tests/test_warmup_clock_contract.py::test_cli_freeze_and_collect_open_loop_warmup_schedule_end_to_end
.venv/bin/ruff check --no-cache src/paper1/nvidia_release.py tests/test_nvidia_release.py tests/test_nvidia_release_integration.py
bash -n environment/nvidia/build-release.sh environment/nvidia/entrypoint.sh
PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only
git diff --check
graphify update .
```

## Independent final review and provenance

Reviewer: `/root/t6_r3_final_review`, read-only, Round 3, fix-only scope.
Verdict: **Approved offline Round 3 changes; no remaining blockers in the
specified delta.** Reviewer independently ran the ten targeted tests and explicitly
excluded actual container build/runtime validation from approval.

Artifacts under worktree `.superpowers/sdd/2026-10-23-t6-release-asset-remediation/`:

- `reviewed-r2-files/` and `reviewed-r2-sha256.json`: preserved pre-fix baseline.
- `task-t6-r2-to-r3.diff`: final five-file patch, SHA-256
  `27354d1d765741496a26207acd10fe61fec0c9044e99232bf5b279cbbfa718d6`.
- `round3-final-sha256.json`: final per-file hashes.

Reviewer examined functional diff SHA-256
`97886b899724ac8972a4f2040ee7236682834c4c18fa4c922f1044a8198be85b`.
The final patch differs only by removal of trailing blank lines from the two test
files for strict whitespace validation; source behavior is unchanged.
Earlier R1/R2 patches are retained unchanged as historical evidence.

Final release descriptor SHA-256:
`8dd8fb73d296e2ec444d15292a2fede7f187d8db4eb8dc1f7701b68c21842106`.

## Status and operator constraints

**Three Round-2 findings: fixed and independently approved offline.**
**G0: SAFE_BLOCKED. G2: pending.** Trusted production weight digests/full weights,
real Linux/amd64 Docker build/smoke, and GPU qualification remain unverified.
No claim of rental or main-capture readiness; no automatic start of T7.

Do not pre-create materialization/transfer destination directories: use a fresh
path. New model materialization uses `<asset_root>/prepared-assets-receipt.json`.
Copy/export evidence separately after verification instead of publishing assets
and their receipt to two independent destinations.
