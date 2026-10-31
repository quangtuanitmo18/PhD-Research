# Paper 1 — Stochastic Service-Time and Queueing Modeling for LLM Inference

This directory contains the research specification, experimental protocol, implementation, data-processing pipeline, results, and manuscript for the first paper of the PhD project.

## Current status

- Research design: recorded and corrected by documentation amendment P1-A01 (2026-09-20); main-experiment signature remains pending.
- Experimental protocol: recorded as WP0/WP1 software evidence; researcher/supervisor signature remains pending.
- WP0/WP1 software foundation: complete locally (schemas, load generation, E0, immutable bundles, and readiness validation).
- Live instrumentation check: first Mac/MLX E0 completed on 2026-09-17; 20/20 requests completed and readiness returned `PILOT_ONLY`.
- Tokenizer preflight: on 2026-09-18, all four Mac input budgets (64/256/1024/4096) matched actual Qwen/MLX server usage, including chat-template tokens.
- WP2-A engineering smoke: run `wp2a-fd36e5f31e2b400aa83dfd656088da8a` completed on 2026-09-21 and independently returned `SMOKE_VERIFIED` for all 12 planned cells (12 completed, 0 failed, 0 undispatched, no warm-up).
- WP2-A full seed11: run `wp2a-11e860f67b734afe878322061e60183e` completed on 2026-09-21; 200 warm-up plus 240 measurement completions, independently `PILOT_PIPELINE_VERIFIED`. [Run review](results/reports/2026-09-21-wp2a-full-seed11.md) documents an AC-to-battery change between pre/post captures; this is not a fixed-power performance benchmark.
- WP2-A full seed29: run `wp2a-00c9f7e068af47b19409cde63b1558f3` completed on 2026-09-21; 200 warm-up plus 240 measurement completions, independently accepted as `PILOT_PIPELINE_VERIFIED`. [Run report](results/reports/2026-09-21-wp2a-full-seed29.md) records AC in pre/post captures and 49 runtime observations; no continuous-power or thermal-stability guarantee.
- WP2-A full seed47: run `wp2a-9a5ecdbad00c43c39b3b07958d1fce81` completed on 2026-09-22; the predeclared stability gate continued through 240 warm-up completions, followed by 240/240 measurement completions. [Run report](results/reports/2026-09-22-wp2a-full-seed47.md) records `PILOT_PIPELINE_VERIFIED`, 57 sampled AC observations and the remaining thermal limitations.
- WP2-A three-seed engineering pilot: closed with 640 warm-up and 720 measurement observations, all completed. See the [completion summary](results/reports/2026-09-22-wp2a-pilot-summary.md). This is pipeline evidence, not a scientific service/queue model result.
- Mac/MLX engine-event software: Tasks 1–8 and the final correction wave passed independent software/source review on 2026-09-27; the [v1 protocol](docs/protocols/mac-engine-events-v1.md) and [software review](results/reports/2026-09-26-mac-engine-event-software-review.md) do not authorize additional live execution. A prerequisite separately authorized smoke (`mei-a45f89a41dc5495ab4654076fdc79474`) ran with 4 setup and 24 smoke attempts and returned `ENGINE_EVENT_SMOKE_VERIFIED`; it proves instrumentation feasibility only. The authorized v2 overhead attempt stopped before launch because the Codex sandbox denied loopback bind. The later unsandboxed v3 attempt started condition A's server and retained generic `lifecycle_error` before the client; a separate post-attempt reproduction strongly supports incompatibility between the strict listener-owner parser and additional valid macOS `lsof` queue-state records. Both canonical aggregates are `INVALID_EVIDENCE`; neither contains promotable timing.
- Mac/MLX recorder-overhead v4 is consumed immutable `INVALID_EVIDENCE`, bound to authorized manifest SHA-256 `e49684fa90fbeca78054a4cf7a0095f669f897a1c897a41b53fa7c26c7db86bf`, lifecycle SHA-256 `81f11770950fb5ed590ad85ef556b214c1ccb096d7e318c83348acb0201f380f`, aggregate SHA-256 `d0aef99ce0b20a8b24d13c9b89e798d3d2ba4621e59f3a65f41871fc1bc9f084`, and outer-exit SHA-256 `0db923ab54dcc3e144d14fb7299e85fa89e8f7e23597a3f76ab1c8da15175058`. The lifecycle is `FAILED`: 1 attempted, 0 completed, A `STARTED_NO_BUNDLE`, the other 17 not started, with stop reason `listener_leak`. A's client staging retains 16 successful requests (4 setup and 12 measured; 8 at Lin64 and 8 at Lin256; Lout32; `finish_reason=length`), but no condition bundle was published, so these rows are staging-only and non-promotable. Inner and outer JSON both record exit code 2; the actual OS exit was not independently captured because the controller did not serialize a final process-runner exit field before the session closed. Later external inspection found no listener or worker, but that is separate from immutable attempt evidence, and outer `no_owned_processes=false` is fail-closed due to the missing A bundle rather than evidence of a surviving process. The narrow root cause is reuse of bind-based `listener_available` after cleanup, conflating bind reusability with no `LISTEN` owner; `TIME_WAIT` is plausible but unproven. The approved correction keeps the pre-launch bind check and uses a deadline-bounded ownership probe after cleanup: an owner yields `listener_leak`, while malformed evidence, probe error, timeout, or deadline exhaustion yields `listener_probe_failed`. Independent review `/private/tmp/mei-v5-listener-release-review.md` returned `APPROVED` for source SHA-256 `232a980f5c841733e7bcd7787e03ccc659cd16b79d729fde47e62b769b016762` and tests SHA-256 `f1de3b3b2b7bcf541fa8b090ecc7b3946d1684de62daffe4062fc6ba8e36f202` (37 regression, 43 listener/lsof, 385 suite; lint and whitespace pass). V5 was prepared offline at `data/interim/mei-overhead-prepared-20261009-seed11-v5/manifest.json` (SHA-256 `0900a08fe8644b6b9748f4fa9db07619bc3565e1447e71685c1eafbe7982c3ee`), but its legacy v1 schema did not bind mutable controller code; it remains `PREPARED_NOT_AUTHORIZED`, must never run, and is not scientific evidence. V6 was prepared offline at `data/interim/mei-overhead-prepared-20261010-seed11-v6/manifest.json` (SHA-256 `82b95f09babc8054a1133848ce04d4d7b7c59a30477a6c0b14675ccb878b8ca3`) and remains `PREPARED_NOT_AUTHORIZED`, must never be authorized or run: site initialization could execute `_virtualenv.pth`/`_virtualenv.py` before attestation and transitive runtime dependencies were not closed; later controller drift also fails current attestation. The approved closed-runtime correction is schema v3 with exact v1/v2 compatibility: all private Python uses `-S`, enforces `no_site`, and hashes ordered no-follow closed roots for the base stdlib excluding site-packages, `.venv-mlx`, and the harness `.venv`, binding path, digest, file count, and bytes for `.py`/`.pyc` while rejecting or stripping loader-environment overrides. `/private/tmp/mei-closed-runtime-fix-review.md` approved this correction (SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`). The approved frozen-controller/actual-OS-exit correction binds the harness root and a v3 controller snapshot containing the package plus both runners, uses exact `env -i` bootstrap, preserves positive 130/143 signal exits across authorization, spawn, reap, cutoff, and bounded publication, and requires `reaped=true`; `/private/tmp/mei-actual-exit-runner-final-review.md` approved it (SHA-256 `1f9d6e1268e14bf61efd97e7bb2856c8d103d0e16bc156a1149e9371f55a1a61`; 661 project tests and 10 independent signal probes). V7 was independently offline-attested before its single authorized attempt at `data/interim/mei-overhead-prepared-20261011-seed11-v7/manifest.json` (authorized SHA-256 `5be74556bae06154eb9af884f20ce34b6a5c01d306005db125a30f7aadee73a0`). The historical `SOFTWARE_REVIEW_PASSED_PREPARED_NOT_AUTHORIZED` label describes the software/preparation gate, not V7's current execution status. V7 is now consumed immutable `INVALID_EVIDENCE`: lifecycle `FAILED`, 1 attempted and 0 completed, first A `STARTED_NO_BUNDLE`, and the remaining 17 `PLANNED_NOT_STARTED`. A recorded 16 successful requests but published no bundle, so its rows are non-promotable; the canonical aggregate is `INVALID_EVIDENCE` and timing is not promoted. The failure occurred during evidence construction because protected-file hashes were traversal ordered rather than globally lexical. The retained lifecycle and aggregate SHA-256 values are `61bdf5dec7f5d4a7d56219c802d2b675cac25c35e322c6e99cec803408d94c69` and `df561e5b5cf47866e2a56aa4c519f07a690484ad305bb03ee159f5f60dd51969`; outer and process-runner exit are both 2, the runner records `reaped=true`, and listener release is recorded. The approved shared-boundary ordering correction is reviewed in `/private/tmp/mei-v7-ordering-fix-review.md` at SHA-256 `96b0874d358a2cf727e3e05d85a360b0edd1118333deac697ef93d1f2972e463`; it does not repair, validate, or promote V7. V7 must never rerun. A future attempt requires a fresh V8 manifest and exact new authorization. At the V7 checkpoint, recorder overhead was `NOT_ASSESSED` and engine timing was `ENGINE_EVENT_DEBUG_ONLY_NOT_QUALIFIED_MAIN`.
- Historical V8 and V9 outcomes remain immutable and non-promotable: V8 stopped `power_unsafe` before launch (0/18 attempted/completed) and its aggregate is `INVALID_EVIDENCE`; V9 completed 3/18 conditions and then stopped `occupied_listener`, so its aggregate remains `INVALID_EVIDENCE`. V9's retained bind-only probe did not prove a `LISTEN` owner or capture errno. The reviewed V10-only correction sets `SO_REUSEADDR` before the exact AF_INET/TCP loopback bind, matching `ThreadingHTTPServer`; it still rejects a genuine/foreign `EADDRINUSE` listener before any child action and does not establish that `TIME_WAIT` caused V9.
- V10 is the current accepted result: preparation manifest `a03f2a38865756f53c3c38ea4571822bd4629791a2c1308b603d93872d7d6127`, lifecycle `bc886c05163fd6839655638f1f04b26e42359b8505966fb75c39300a19472319`, aggregate `d4d5dba803a0cc3cbcfde7bf12f3292982c3835f9d7312d52067a533b43d828b`, outer-exit `5d8a307936611d9bda753d79518f7d3b5cd5511c054c7e26fa5a02fd6b77369b`, and process-runner exit `17486a545bc01db9645fb748dcadbe2e2121da487b354227b0bd6662f6bcd522`. The lifecycle is `COMPLETE` with 18/18 attempted/completed launches, 12 `BUNDLE_PUBLISHED` and 6 `C_VALIDATED` states; the aggregate is `ACCEPTED`, with overlap 6/6 and queued-while-active 6/6. Logger C/B is `ACCEPTED` and patch B/A `EQUIVALENT` for mean client latency (C/B upper 95% bound 1.0079498896909722; B/A 90% interval [0.99377900684455056, 1.0049666865634954]) and measured makespan (1.0080140888396896; [0.9905439276278033, 1.0103502332590881]). This promotes engine timing only to qualified Mac-pilot evidence for the pinned MLX/Mac configuration, never to `QUALIFIED_MAIN` or NVIDIA/main evidence.
- The approved append-only timing export is [`results/derived/mei-v10-mlx-instrumented-v1/`](results/derived/mei-v10-mlx-instrumented-v1/): `timing-rows.jsonl` SHA-256 `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194`, manifest `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6`, and 96 complete capped-output rows (24 setup, 24 measured sequential, 48 measured burst). It is `mlx-instrumented-v1` auxiliary evidence, not an uncapped output-length law or stationary queue result. The exploratory diagnostic at [`results/reports/2026-10-12-v10-engine-residence-diagnostic/`](results/reports/2026-10-12-v10-engine-residence-diagnostic/) retains `DIAGNOSTIC_EXECUTED` and `MODEL_CALIBRATION_UNESTABLISHED`: it audits `S_res_ms/1000`, uses `x=(Lin-64)/192`, sequential `log(mu)=a+b*x`, burst `log(mu)=a+b*x+c*(C-1)`, and six grouped LOBO folds (20/4 sequential and 40/8 burst) for 456 predictions. Its primary lognormal LOBO scores are sequential RMSE/CRPS 0.024985973492148112/0.017028212110418845 s with 21/24 90% hits, and burst 0.13974973297976676/0.08422197030628038 s with 40/48 hits; the block-1 sequential failure and dependent/overlapping folds preclude an adequacy or winner claim.
- Scientific data collection (E1 onward): not yet started.
- The cited closed-runtime review path is a transient historical artifact and is not present in the current workspace, so its reported SHA-256 cannot be reverified here. The prior independent outcome was recorded as `APPROVED` with reported review SHA-256 `20798719fdaf17315d8dae365f893f07a04f7feed323fca9c3d887914d8e925e`; current support for the correction comes from the independently attested v7 closed-runtime checks and the present tests and review artifacts.
- Main backend: unqualified; no live vLLM E0 bundle or metrics-overhead result has been accepted.
- NVIDIA rental release & offline analysis package (`nvidia-campaign-v1`): Gate `G0 SAFE_BLOCKED` (see [remediation plan](docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md) and [remediation baseline](docs/decisions/2026-10-16-nvidia-remediation-baseline.md)). Offline software, packaging, operator workflow, statistical modeling, queue propagation, hierarchical uncertainty, and output/manuscript synchronization tasks `T0`–`T11` are complete offline (`T0`–`T10` accepted offline, `T11` synchronized; see [`t0-independent-review.md`](results/reports/nvidia-remediation-v1/t0-independent-review.md), [`t5-final-acceptance-2026-10-23.md`](results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md), [`t6-round3-verification-2026-10-25.md`](results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md), [`t7-independent-review.md`](results/reports/nvidia-remediation-v1/t7-independent-review.md), [`t8-independent-review.md`](results/reports/nvidia-remediation-v1/t8-independent-review.md), [`t9-independent-review.md`](results/reports/nvidia-remediation-v1/t9-independent-review.md), [`t10-independent-review.md`](results/reports/nvidia-remediation-v1/t10-independent-review.md), and [`t11-independent-review.md`](results/reports/nvidia-remediation-v1/t11-independent-review.md)). Three strict scope boundaries apply:
  1. **Historical Mac/MLX `V10` ([`results/derived/mei-v10-mlx-instrumented-v1/`](results/derived/mei-v10-mlx-instrumented-v1/) and [`results/reports/2026-10-12-v10-engine-residence-diagnostic/`](results/reports/2026-10-12-v10-engine-residence-diagnostic/)):** 72 measured capped requests (`N = M = 32`), `EXPLORATORY_V10_ENGINE_RESIDENCE_ONLY`, `MODEL_CALIBRATION_UNESTABLISHED`, never promoted to `QUALIFIED_MAIN` or NVIDIA evidence.
  2. **NVIDIA A100 Campaign (`nvidia-campaign-v1`):** `G0 SAFE_BLOCKED`, `G2` pending (live `linux/amd64` Docker image build and full `.safetensors` weight shard digest verification not yet executed), `G3`–`G5` pending (`PENDING_GPU_CAPTURE`, `scientific_acceptance = False`).
  3. **Manuscript ([`manuscript/paper1_ru.tex`](manuscript/paper1_ru.tex) / [`manuscript/paper1_ru.pdf`](manuscript/paper1_ru.pdf)):** pre-registration methodological and software-verification draft synchronized with `T0`–`T11` (locked campaign digest `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`), with all empirical NVIDIA cells explicitly marked `[PENDING_GPU_CAPTURE: ...]`; PDF compilation does not imply hardware qualification or scientific sufficiency (`scientific_acceptance = False`).

The WP2-A software workflow below prepares frozen prompt inventories, runs a bounded smoke or explicitly confirmed full seed, and validates immutable evidence independently. Live WP2-A smoke and full-pilot acceptance are not established by these software tests. Exact input lengths have been verified with synthetic fixtures; those fixtures are not a representative scientific workload. A separately accepted vLLM E0 and telemetry-overhead check remain required when NVIDIA access is available. No result or novelty claim should be treated as established before the experiments and prior-art checks are complete.

### Overhead-study evidence boundaries

The inner lifecycle record describes the 18 condition launches and retains their ordered states and evidence references. It does not contain the later independent aggregate decision or prove that the outer supervisor exited successfully.

The canonical aggregate independently validates retained evidence and records the predeclared `ACCEPTED`, `REJECTED`, `INCONCLUSIVE` or `INVALID_EVIDENCE` decision. It binds the finalized lifecycle record, but it cannot claim the later outer-process outcome.

The outer-exit artifact records completion after final checks and binds the lifecycle and canonical-aggregate digests. A successful study requires the compatible lifecycle record, canonical aggregate and actual outer exit; no one artifact is sufficient by itself.

## Authoritative documents

- [Approved research design](docs/specs/2026-09-16-paper1-research-design.md)
- [P1-A01: information boundaries, RQ3 and queueing amendment](docs/decisions/2026-09-20-p1-a01-information-queueing-amendment.md)
- [WP0/WP1 protocol record](docs/protocols/protocol-v1.md)
- [WP0/WP1 implementation plan](docs/plans/2026-09-16-wp0-wp1-research-foundation-implementation-plan.md)
- [First live Mac E0 report](results/reports/2026-09-17-first-live-mlx-e0.md) and [machine-readable readiness](results/reports/e0-eaae8f016de047959d59529cf84c3aaf-readiness.json).
- [Tokenizer preflight report and reproduction instructions](results/reports/2026-09-18-tokenizer-preflight.md).
- Scope or model-escalation decisions will be recorded under `docs/decisions/`.

Approved design: [P1-MEI-01 — Mac engine-event instrumentation](docs/specs/2026-09-23-mac-engine-event-instrumentation-design.md), revision 2 with the researcher's scoped review clarifications. The [implementation plan](docs/plans/2026-09-23-mac-engine-event-instrumentation-implementation-plan.md) passed its final independent software/source correction review on 2026-09-27; see the [v1 engine-event protocol](docs/protocols/mac-engine-events-v1.md) and [dated software review](results/reports/2026-09-26-mac-engine-event-software-review.md). Implementation and live qualification remain separate gates. The completed software tests do not change historical `CLIENT_ONLY` records, establish instrumented measurements, assess overhead, or qualify Mac as the main platform.

P1-A01 preserves the service-model-to-queueing research direction: compare oracle and online service models at the same admission boundary, then predict scenario-level latency without injecting measured future states. Q1-serial remains a baseline; concurrent Q1-state is separately gated. Individualized arrival-time forecasting is deferred. The TOML hash and historical bundles are unchanged, but the documentation revision must be included in a future main-experiment signature. This amendment neither runs Task 7 nor implements statistical/queue models.

## Directory layout

```text
paper1-stochastic-service-queueing/
├── README.md
├── docs/
│   ├── specs/
│   ├── plans/
│   ├── protocols/
│   └── decisions/
├── configs/
├── src/
├── tests/
├── experiments/
├── data/
│   ├── raw/
│   ├── interim/
│   └── processed/
├── models/
├── notebooks/
├── results/
│   ├── tables/
│   ├── figures/
│   └── reports/
├── manuscript/
└── environment/
```

## Working rules

- Raw measurements are immutable and accompanied by checksums.
- Large datasets and model weights are not stored in Git.
- Configuration files, schemas, manifests, analysis code, and figure/table generators are versioned.
- Notebooks are exploratory; reported results must be reproducible from scripts.
- Secrets, access tokens, and licensed traces are never committed.
- The survey project is a prior-art resource, not part of this paper's executable pipeline.
- Validate a finalized E0 bundle with `paper1 validate-readiness --run-dir "$PAPER1_E0_RUN_DIR" --backend "$PAPER1_BACKEND"`; reports never modify raw bundles.
- Run E0 only with its separate non-secret environment evidence manifest; see [environment capture](environment/README.md).

## WP2-A Mac-pilot procedure

Three separate boundaries apply:

1. **Tokenizer preflight is complete** for the earlier four synthetic fixtures. It is not a completed WP2-A smoke, full-pilot run, or scientific result.
2. **Smoke is engineering validation only:** 12 sequential attempts, one per input-length/output-cap cell, with separate smoke prompts and no warm-up. It remains `PILOT_DEBUG` / `CLIENT_ONLY`, even when `SMOKE_VERIFIED`.
3. **Full seeds require explicit authorization after smoke review**, including review of observed duration. Each seed has 200–400 warm-up attempts followed by 240 planned measurement attempts; warm-up is capped at 900 seconds and the whole run at 2700 seconds. A timeout or unstable warm-up may stop early. Never infer total duration from configured output caps, automatically loop over seeds, or interpret `PILOT_PIPELINE_VERIFIED` as main-backend/scientific qualification.

Recorded smoke evidence: `wp2a-fd36e5f31e2b400aa83dfd656088da8a` is `SMOKE_VERIFIED`, with the immutable bundle under `data/interim/wp2a-smoke-20260921T004513Z/raw/`. The original sibling `reports/` and `independent-reports/` outputs remain historical; use the offline-regenerated [post-review descriptive report](results/reports/wp2a-smoke-20260921-reviewed/wp2a-fd36e5f31e2b400aa83dfd656088da8a-validation.md) with its [source and renderer provenance](results/reports/wp2a-smoke-20260921-reviewed/provenance.json). These 12 observations do not estimate a distribution, tail latency, service time, waiting time, deadline reliability, or model adequacy; server timing and queue-state evidence remain unavailable.

All commands below run from this project directory. No command installs dependencies or changes model files. Keep the harness `.venv` separate from the pinned tokenizer/server `.venv-mlx`. The latter currently needs the harness Python 3.12 packages on `PYTHONPATH` when invoking this CLI. If imports are missing, stop and check these existing runtimes; do not silently download a tokenizer or install packages.

### Offline preparation and inventory

Choose a new prepared directory; existing directories, including empty directories or symlinks, are rejected. This command does not start or contact a server:

```bash
export PAPER1_MODEL_SNAPSHOT=/Users/quangtuan/.cache/huggingface/hub/models--mlx-community--Qwen2.5-3B-Instruct-4bit/snapshots/4f83f8f146fdf28b512a06562b671d7af4fab457
export PAPER1_PREPARED_DIR=data/interim/wp2a-prepared-v1

HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.venv/lib/python3.12/site-packages:src \
  .venv-mlx/bin/python -m paper1.cli pilot-prepare \
  --pilot-config configs/wp2a-mac-pilot-v1.toml \
  --protocol configs/protocol-v1.toml --model-snapshot "$PAPER1_MODEL_SNAPSHOT" \
  --output-root "$PAPER1_PREPARED_DIR"

PYTHONDONTWRITEBYTECODE=1 .venv/bin/paper1 pilot-inventory \
  --pilot-config "$PAPER1_PREPARED_DIR/pilot-config.toml" \
  --prompt-bank "$PAPER1_PREPARED_DIR/seed-11/smoke-prompts.json" \
  --planned-workload "$PAPER1_PREPARED_DIR/seed-11/smoke-plan.json" --seed 11 --smoke
```

The atomically published directory contains protocol/config snapshots, a checksum manifest with pinned tokenizer/template provenance, and `seed-11`, `seed-29`, `seed-47` directories. Each seed contains 80 measurement prompts, four separate smoke prompts, one warm-up prompt, a 240-row measurement plan and a 12-row smoke plan. Inventory checks the saved checksums and selected phase/seed/grid without a tokenizer or server; stdout contains only counts/digests. For full inventory, use `measurement-prompts.json` and `measurement-plan.json` and omit `--smoke`. Preparation is exact-token construction, not a scientific sampling claim.

### Fresh environment evidence

Before authorizing live smoke, capture current non-secret hardware, OS, power/thermal and serving evidence into a **new canonical pilot JSON manifest**. Do not reuse the historical E0 environment manifest. The pilot capture needs:

- Top-level `model_snapshot` equal to the exact absolute snapshot path passed to the CLI, `model_revision` equal to `4f83f8f146fdf28b512a06562b671d7af4fab457`, and `engine_version` equal to `0.31.3`.
- Nonempty `hardware_json`, `power_thermal_settings_json`, `serving_config_json` strings containing JSON objects, plus a nonblank `os_version`. Optional `driver_version`/`cuda_version` should be `null` if unavailable; `raw_captures` may retain actual non-secret capture text.
- Serving evidence with `"prompt_cache_size":0` (integer, not boolean), `"generation_mode":"NATURAL_EOS"`, and `"temperature":0` (numeric), matching the pinned launch below. The pinned runtime is MLX-LM 0.31.3, MLX 0.32.2, Transformers 5.17.0; decode concurrency 4, prompt concurrency 1, prefill step 512, no tools or template override.
- Explicitly assessed thermal evidence: `thermal_warning:true` forbids dispatch. Record `false` only when supported by a fresh check. If unavailable, record `thermal_warning:null` and `gpu_temperature:"unavailable"`; do not turn missing sensor evidence into a claim of no warning.

Canonical outer JSON uses sorted keys, UTF-8, compact separators, no NaN, and one trailing newline (the `canonical_json_bytes` convention). Never put credentials into this manifest. Store it separately from raw output; the runner snapshots its exact bytes into the immutable bundle. This procedure does not fabricate or refresh that evidence for you.

### Authorized engineering smoke

After reviewing the environment capture and obtaining authorization, set its path and choose a new smoke output directory:

```bash
export PAPER1_ENVIRONMENT_MANIFEST=environment/wp2a-current/environment.json
export PAPER1_SMOKE_ROOT=data/interim/wp2a-smoke-reviewed
bash experiments/run_wp2a_smoke.sh
```

The wrapper checks the project root, installed versions, frozen inventory and unused port 8080. It starts only the pinned local model with offline flags, temperature 0 and prompt-cache capacity 0; waits for `/v1/models`; runs only `pilot-smoke`; then independently validates the unique new bundle. Its EXIT trap stops only its captured server PID. It never invokes the full-run command or kills an existing listener. Server output is retained in `server.log` outside the raw bundle.

Raw output is under `$PAPER1_SMOKE_ROOT/raw/wp2a-*`; automatic JSON/Markdown reports are under `$PAPER1_SMOKE_ROOT/reports/`; the wrapper's second independent report is under `$PAPER1_SMOKE_ROOT/independent-reports/`. Reports are exclusive and cannot be overwritten or placed inside the raw bundle. The CLI renders from the validated ordered Parquet rows, not in-memory producer records. Exit 0 requires `SMOKE_VERIFIED` or `PILOT_PIPELINE_VERIFIED`; partial/failed validation returns 2. Ctrl-C finalizes retained attempts and reports before preserving interruption semantics.

To independently revalidate later, choose a fresh external report directory:

```bash
.venv/bin/paper1 validate-pilot --run-dir "$PAPER1_PILOT_RUN_DIR" \
  --report-root results/reports/wp2a-recheck-new
```

### Separately authorized full seed

Seeds 11, 29 and 47 were separately authorized and completed once; see the [three-seed summary](results/reports/2026-09-22-wp2a-pilot-summary.md). The command below documents the historical procedure, not an instruction to rerun it. Any repetition or new experiment requires separate authorization after reviewing the evidence and power/thermal limitations.

Do not execute the following until the researcher explicitly authorizes a full seed after reviewing the actual smoke duration and evidence. A matching pinned server and fresh environment capture must already be available. The smoke wrapper is not a full-run launcher.

```bash
.venv/bin/paper1 pilot-run --base-url http://127.0.0.1:8080/v1 \
  --model "$PAPER1_MODEL_SNAPSHOT" --protocol "$PAPER1_PREPARED_DIR/protocol.toml" \
  --pilot-config "$PAPER1_PREPARED_DIR/pilot-config.toml" \
  --prompt-bank "$PAPER1_PREPARED_DIR/seed-11/measurement-prompts.json" \
  --warmup-prompt "$PAPER1_PREPARED_DIR/seed-11/warmup-prompt.json" \
  --planned-workload "$PAPER1_PREPARED_DIR/seed-11/measurement-plan.json" \
  --environment-manifest "$PAPER1_ENVIRONMENT_MANIFEST" --seed 11 \
  --output-root data/interim/wp2a-full-reviewed/raw --confirm-full-pilot
```

The completed historical runs used seeds 11, 29 and 47 with matching seed-specific inputs and separate authorization. Client workload seeds select prompt variants and cell order; they are not sent as model-generation seeds. Natural EOS is allowed: the output caps 32/128/512 are not fixed output lengths. Server queue/service times remain unavailable and must not be inferred from client elapsed time.
