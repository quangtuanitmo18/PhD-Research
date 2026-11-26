# Pass 2e: runtime-config completeness and an end-to-end CLI chain test. Plan

Branch `feature/paper1-pilot-rental1` (draft PR #17). The plan was triggered by stage C attempt 3
(`docs/evidence/stage-c-attempt3-2026-11/`).

Measurement-relevant changes wait for the signed note
`docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md`.

No GPU, rental, image build or push happens before the researcher approves each one.

## 1. Root cause (why three rentals failed one gap at a time)

Each rental found the next gap because the checks before it were piecewise:

- unit tests on hand-built runtime-configs;
- in-image probes;
- single commands.

The production chain `init-campaign → preflight → stage → qualify → estimate → freeze → collect`
was never run through the real CLI, with each command reading only what the previous one wrote.

## 2. Inventory (2026-11-20, code reading; spot-checked)

The harness reads 85 distinct runtime-config keys, at 123 read sites in `src/paper1/nvidia_*.py`.
`init-campaign` writes 13–17 of them. On the production path, with no test hooks, the rest fall into
the classes below:

| Class | Keys | Action |
|---|---|---|
| **Crash** | source manifests, `clock_domain_id` (qualify, collect) | note D5, D1 |
| **Silent default ≠ signed TOML** | `request_timeout_s` (qualify 15, collect 30 vs 300), drain timeouts (30 / 10 vs 300), `AdmissionConfig.max_num_seqs` (256 vs 16) | note D2 |
| **Silent check skipped** | `client_clock_domain_id`, `expected_serving_config_sha256` / `preflight_report` | note D1, D3 |
| **Cost** | `hourly_rate_usd` (1.99, not in the authorization) | note D4 |
| **Intended default, equal to the TOML or harmless** | `generation_contract`, `gpu_memory_utilization`, `host`, `port`, `base_url`, `condition_urls`, `parity_tolerance_ms`, `e0_requests`, `state_probe_requests`, `overhead_*`, `r0_*` window and concurrency, `poisson_*` window and seed, `deadline_cal_time_scale`, `seed`/`server_seed` (none), `default_model`, `upstream_python`/`python_bin` (env set in the image) | document in code; covered by the guard test (§3 T2) |
| **Read from other files** | `skeletons`, `workload_bundles`, `config_sha256`, `raw_file_inventory`, `shared_calibration_config_sha256`, `attempt_budgets`, `limits`/`outstanding_cap` | none; T3 asserts the files exist (an empty `skeletons.json` fails) |
| **Not reached in PILOT** | `model_freeze_receipt_sha256`, `source_calibration_fingerprint`, `hardware_*`, `require_observed_serving_config` | none |
| **Test or code hooks** | `lifecycle_manager`, `server_switcher`, `condition_switch_hook`, `server_spawn_hook`, `server_starter`, `run_ids`, `*_override`, `proc_root`, `verify_proc_cmdline`, `require_spawn`, `rehearsal` | none |

## 3. Tasks

| # | Task | Waits for |
|---|---|---|
| T1 | `init-campaign` writes every production key per the note: clock ids, the A/B/C source manifests derived in the image, and timeouts and `max_num_seqs` from the TOML. The harness refuses a runtime-config value that differs from the TOML | note D1, D2, D5 |
| T2 | **Two-way guard test.** (a) A static list maps each runtime-config key read in `src/paper1/nvidia_*.py` to one class in §2; any key with no class fails the test. (b) Every key of the signed v4 TOMLs (`configs/nvidia-campaign-v4-*.toml`) is either read by the harness (the contract loader or the runtime) or listed as documentation-only with a reason; anything else fails. Part (b) would have caught R3 and R4 (`drain_timeout_s` is in the TOML but the drain waits do not read it) | none |
| T3 | **End-to-end CLI chain test of the whole rental day.** Run, through `main()` / `paper1ctl`, each step on the files the previous step wrote, with no hand-built runtime-config: init-campaign → preflight → stage → qualify → estimate → freeze → `init-campaign --rehearsal --from-frozen` → rehearsal collect → export → verify-copy → report and diagnostics on the Mac (`--rehearsal`), plus a reduced pilot collect. Replace only the GPU, `nvidia-smi` and vLLM with a fake OpenAI server that writes admission events stamped with the exported `PAPER1_CLOCK_DOMAIN_ID`. In the test, runtime-config is wrapped in a **recording reader** that logs every lookup that falls back to a code default; the test fails if any default is used outside the "intended default" class of T2. Run on the Mac, then again **in the built image before any rental** | T1 |
| T4 | qualify, estimate and collect stop every server they started on **any** exit (`finally`). Attempt 3 left vLLM running twice (`nvidia_commands.py:3266` runs only on success). Includes a test | none (Category A) |
| T5 | Serving-config hash check from the preflight report | note D3 |
| T6 | `stage --hourly-rate-usd`, carried into the signed authorization; refuse without it | note D4 |
| T7 | Operator guide: C5 (init after T1; no hand step), B6 (`ssh 'cat > f' < f`, no SFTP), pre-C9 check at the real rate; mark the attempt-3 hand step superseded | T1, T6 |
| T8 | Full suite (sequential, main `.venv`, `PYTHONPATH=src:tests:.`); result compared with `tests/baseline-failures.txt` | T1–T7 |
| T9 | Build pass-2e image; in-image chain (T3); push; template update | approvals in chat, one each |
| T10 | **Release hash sync only through the tool** (Category A). Finding of 2026-11-20: `scripts/sync_release_hashes.py` already exists and keeps the pinned weight digests (it starts from the current `release.json` and rewrites only the file digests, `build_code_sha256` and the derived blocks; it also updates the acceptance table and the test pins). Only the bare `build_release_descriptor_payload` drops them. The hand edit of the T2+T4 sync was undone and redone with the tool: same file, `de921a99…`, and a second run changes nothing. Task: a test that the tool is idempotent on a synced tree and keeps every `weight_file_digests` / `weight_digest_source` entry; the guide and the pass checklist name the tool as the only way to sync. No hand edits from T1 on | none |

T2 and T4 do not wait for the note and started on 2026-11-20. T1, T3, T5 and T6 start after the note is signed.

Review additions of 2026-11-20 (relayed by the researcher): T2 runs both ways; T3 covers the whole rental-day chain with a recording reader and passes in the image before rental 4; `rent_ready` / `image_pull_verified_by_provider` gates nothing (information only, see the note); the attempt-3 hand-made source manifest and qualification outputs are not evidence, and rental 4 starts a fresh campaign.

## 4. Not covered by T3 (stays a pod risk)

Real CUDA and vLLM behaviour: start-up time, real admission timing, KV metrics, throughput, and the
cgroup quota. These are what the A100 rehearsal (C8R) is for. A fake server cannot show them.

Conditions added on 2026-11-20 (second review): T3 also covers T4 behaviourally (an exception injected mid-estimate and mid-collect; no fake-server process may survive); T1 settles the class of `workload.assets` and `workload.prompt_bank` (marked "to confirm in T1" in the T2 table); each re-pin of a hash records its reason, date and parent commit next to the pin.

Signed note pinned 2026-11-20: `docs/decisions/2026-11-20-paper1-v4-runtime-config-sources-note.md` SHA-256 `24dd5610bd73ebfde03e74ead42535dd11f2509bcf2ec6a64230906f8128aa08` (signed by Nguyen Quang Tuan (quangtuanitmo18); D1, D2, D3, D4, D4b, D5). T3 also checks that the D3 serving-config hash is identical between preflight and the started server with `PAPER1_CLOCK_DOMAIN_ID` exported (D1).
