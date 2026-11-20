# Stage C, attempt 3 (2026-11-20): pass-2d image on the A100. Qualify blocked by runtime-config gaps. Evidence

Pod `91l5pyv8v1s53b`, Runpod US-WA-1, 1× A100-SXM4-80GB, 32 vCPU allocated, 2.19 USD/h.
The pod was created via MCP from template `iqohd78gsq` (`paper1-harness-2d`) with
`gpu.minVcpuCountPerGpu` 20. Image: `tuanquang1811/paper1-nvidia-harness@sha256:33814d2155de79635a9fee667e078bd3142a186423bd5ff7f545671bf222595b`.
The pod ran from 13:32:00Z. It was **terminated** on the researcher's word ("Terminate, làm pass 2e") at
about 14:05Z. `delete-pod` returned 204, and the read-back returned 404. Wall time was about 0.55 h, about 1.2 USD.
The provider bill is authoritative.

Everything under `raw/` was copied from the pod's `/workspace` before termination. The files are
`c-logs/`, the C4/C5/C6 scripts, and the campaign's `qualification/`, `logs/`, and selected `manifest/` files. No
prompt text is included: the admission traces carry request ids and timestamps only, and the vLLM logs
have request logging forbidden (0 lines matching `received request` or `prompt:`).

## Result per step

| Step | Result |
|---|---|
| C4 (B1, O03, B4 downloads, B5/O04, O05) | all rc 0; 7B 30 s, 3B 22 s download; REVISION written by prepare-assets; O05 release ready (`raw/c-logs/`) |
| C5 O06 init-campaign | rc 0. **Run without `--condition-{a,b,c}-source` / `--source-manifests`**, as written in the operator guide, so `manifest/source-manifests.json` was not written (by design: init never fabricates it) |
| C5 O06 preflight | rc 0, `preflight_ok` true, 0 errors, 0 warnings. `rent_ready` false because it also requires `release.image_pull_verified_by_provider` (`nvidia_qualification.py:2546`). This is not a probe failure |
| C6 stage + sign | qualify authorization 7200 s / 5 USD, stage manifest `5f402a65…8f2d`, signer "Nguyen Quang Tuan (quangtuanitmo18)" |
| C6 qualify, run 1 (13:44:51Z) | rc 2 at 13:46:31Z, `QUALIFY_EXCEPTION_ValueError`: `missing a_source_manifest, b_source_manifest, or c_source_manifest for qualification; refusing to fabricate default source manifests` (`raw/c-logs/attempt1-*`). vLLM main7b-C was healthy after 77.7 s and **left running** (pid 2583, 72.5 GB) after qualify exited |
| Fix approved in chat | orphan killed (GPU 0 MiB). `c6-source-manifests.py` (SHA-256 `9b88c008…4b32`) wrote `manifest/source-manifests.json` (`356284af…6cc9`). A = the 24 `vllm/` files of the image's pinned upstream subset (manifest `e3277fa3…` = `PINNED_VLLM_MANIFEST_SHA256`, every file checked against it); B = C = the same paths in the installed, patched vLLM. Exactly 2 paths differ: `vllm/v1/core/sched/scheduler.py`, `vllm/v1/request.py`. No change to `src`, runtime-config or the signed stage manifest (which binds the build code and preflight evidence, not this file) |
| C6 qualify, run 2 (13:51:38Z) | got further: main7b-C healthy in 35.9 s, E0 run (12 admission events), external3b-C in 57.4 s (12 events), main7b-C restarted in 37.0 s. Then rc 2 at 13:54:16Z, `QUALIFY_EXCEPTION_ValueError`: **`missing clock_domain_id for state_probe`** (`nvidia_commands.py:2212-2214`). vLLM was again left running (pid 5666) and was killed by hand |
| Budget | `budget-usage.json`: 1 billed second against 7200; **`hourly_rate_usd` 1.99** (the real pod rate was 2.19) |

## Diagnosis (from reading code; not exercised beyond the two runs above)

`paper1ctl qualify` through the CLI has never been run end to end on a runtime-config produced by
`init-campaign`. The tests build their own runtime-config. The qualify paths read keys that
`init-campaign` never writes and has no flag for:

- `clock_domain_id`: required, no default. The patched vLLM tags its events with `PAPER1_CLOCK_DOMAIN_ID`
  or the default `mono-node-01` (`vllm_admission.py:864`). This is measurement-origin identity (the Gap 8B
  area), so its value needs a signed note.
- `generation_contract` (default `{}`), `request_timeout_s` (default 15 s), `state_probe_requests`,
  `overhead_setup_attempts`, `overhead_measured_attempts` (defaults in code). These affect the
  measurement and must come from the signed campaign config, not from code defaults or a hand edit.
- the A/B/C source manifests (above). These now have an in-image definition that `init-campaign` can derive itself.

Two further defects:

1. **Orphaned server:** an exception inside qualify does not stop the vLLM it started. This happened
   in both runs.
2. **Cost model:** `hourly_rate_usd` 1.99 is below the actual rate of 2.19, so every budget estimate understates cost.

The operator guide also needs two fixes: C5 init-campaign (source manifests, and the keys above once
init writes them), and B6 (copy with `ssh 'cat > file' < file`, because the image has no SFTP).

## Decision

Stop hand-patching on the pod. Make the fix as pass 2e on the Mac, with no GPU:

- init-campaign writes every key that qualify, estimate and collect read;
- an end-to-end CLI qualify test runs on init output with a fake server;
- the server is stopped on exception;
- the rate is corrected;
- the guide is fixed.

Then rebuild and push the image, each step with approval, and rent again.
