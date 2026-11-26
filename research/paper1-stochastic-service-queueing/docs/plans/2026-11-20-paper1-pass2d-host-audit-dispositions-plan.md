# Paper 1 — pass 2d: dispositions of the host-code audit (2026-11-20)

- **Source:** a read-only audit (subagent, 2026-11-20) of every place in `nvidia_qualification.py`,
  `nvidia_runtime.py`, `nvidia_commands.py` and `vllm_admission.py` that touches the host OS and is
  reached by tests only through fakes, macOS, or never. Decisions: researcher in chat, 2026-11-20;
  records `docs/decisions/2026-11-20-paper1-v4-preflight-probes-note.md` and
  `docs/decisions/2026-11-20-paper1-v4-rehearsal-mode-note.md`.
- **Dispositions:** FIXED (code and test in pass 2d), REHEARSAL (left to the A100 rehearsal, which
  runs that branch for real), NOT APPLICABLE (with reason), DEFERRED (with reason).
- "Verified" below means read in the code or run; "inferred" is marked.

## Top 10 of the audit

| # | Finding | Disposition |
|---|---|---|
| 1 | Real preflight skipped the installed-vLLM hash and `serve --help=all` flag checks (runner was always injected) | **FIXED.** The system runner is marked (`paper1_system_probe_runner`); `capture_runtime` runs both checks for it. Tests: `test_system_probe_runner_is_marked…`, `test_capture_with_the_system_runner…`, `test_preflight_command_path_reaches_the_vllm_checks`. Existing tests with fake runners unchanged. |
| 2 | vLLM health timeout 30 s on the production path | **FIXED.** `prepare-operator-inputs.py` writes `startup_timeout_s` and `health_timeout_s` = 600 into `runtime-config.json`; each start writes `logs/vllm/startup-events.jsonl` (server, healthy, `startup_s`, timeout). Tests in `test_nvidia_preflight_pass2d.py`. |
| 3 | vLLM stdout/stderr to DEVNULL | **FIXED.** The direct-spawn path pipes vLLM output to `<campaign>/logs/vllm/<server>-<UTC>-<rand>.log`, capped at 20 MiB (then drained, with a truncation line). Request/output logging stays off: vLLM 0.25.0 defaults `enable_log_requests` and `enable_log_outputs` to False (read in the image source), and both flags are added to `FORBIDDEN_SERVING_FLAGS`. The preflight log excerpt reads `logs/*.log` only, so vLLM logs do not enter it. The usual prompt/secret scan runs before any evidence commit. The `spawn_owned_process` path (not used for vLLM in production) still discards output: NOT APPLICABLE. |
| 4 | `nvidia-smi` timeout crashed preflight | **FIXED.** `TimeoutExpired` → probe error `NVIDIA_SMI_TIMEOUT`; `_run_preflight_cmd` also catches `SubprocessError` and writes `preflight-failure.json`. |
| 5 | Version probes may mismatch silently (10 s import timeout, multi-line stdout) | **REHEARSAL.** Not reproduced; the A100 rehearsal's preflight reads `vllm_version` and `torch_version` per probe. If it mismatches there, fix with the log in hand. |
| 6 | KV sampler read a metric name vLLM 0.25.0 does not expose | **FIXED (confirmed).** The pinned source exposes `vllm:kv_cache_usage_perc` only (`v1/metrics/loggers.py`); `vllm:gpu_cache_usage_perc` does not exist. Sampler and in-run telemetry read only `VLLM_KV_CACHE_USAGE_METRIC`, record its name, and record `kv_missing_reason` when absent; M3 is `NOT_COMPUTED` with that reason (never a silent zero). In-image tests check the source. Two test fakes in `test_nvidia_kv_sampler.py` changed from the old name to the 0.25.0 name (inputs only; expected values unchanged). |
| 7 | Docker-DNS exemption drops silently if any `/proc/<pid>/fd` is unreadable | **REHEARSAL**, by design (fail-closed, signed). The preflight report now lists every socket with `owner_known`, so the reason is visible. |
| 8 | Disk/RAM/vCPU probes can fall back to host values (FUSE disk = cluster size; no quota) | **NOT APPLICABLE to the decision, documented.** On Runpod the vCPU quota is present (measured 13.6 and 27.2); RAM read 232.8 GB under a cgroup limit. Disk on the network volume reports cluster capacity, so the 100 GB floor does not bind; the pod's volume size is fixed at 200 GB by the template. No threshold changed. |
| 9 | Foreign-GPU detection cannot tell our vLLM from a foreign process (PID namespace) | **NOT APPLICABLE at preflight** (no server runs then; preflight requires none). The generated runtime-config sets no `base_url`, so preflight does not demand a live endpoint. Left as is. |
| 10 | Linux process-management branches never run in tests | **REHEARSAL.** Qualify, collect and the stops run these branches on the A100; failures are read from the vLLM log and `startup-events.jsonl`. |

## Lower-risk items

| Item | Disposition |
|---|---|
| `fcntl.flock` on the FUSE `/workspace` | REHEARSAL (qualify takes the ownership lock). |
| `renameat2(RENAME_NOREPLACE)` | NOT APPLICABLE: only reached by `prepare_vllm_abc_sources`, called from tests, not the CLI. |
| urllib honours `http_proxy` for 127.0.0.1 | REHEARSAL; the image sets no proxy (inferred). |
| GPU check requires memory ≥ 81920 MiB, MIG exactly `Disabled`/`N/A` | NOT APPLICABLE: the A100 read `81920 MiB`, MIG `Disabled` (attempt 2). |
| Interpreter resolution differs (preflight vs launcher) | NOT APPLICABLE in the image: `PAPER1_UPSTREAM_PYTHON=/usr/bin/python3` is set. |
| `ss` fallback parser untested | NOT APPLICABLE: `/proc/net/tcp*` is read first and is present (attempt 2). |
| `/proc/net` is a symlink to `self/net` | Verified harmless: only the last path component is checked (preflight parsed it on the A100). |
| GNU vs BSD `patch` wording | NOT APPLICABLE at run time: build-time only; the image build applies the patch with GNU patch and the digests match (pass 2c). |

## Expected preflight failures in the Docker-on-Mac exercise

No GPU there, so: `nvidia-smi` (GPU missing), and `vllm_cli_flags` (`serve --help=all` needs the GPU
driver). Every other probe must pass and is read individually. On the A100: none.
