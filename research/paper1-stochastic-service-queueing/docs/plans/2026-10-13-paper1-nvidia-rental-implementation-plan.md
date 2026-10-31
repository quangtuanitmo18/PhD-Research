# Paper 1 NVIDIA Rental Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. User policy overrides skill defaults: no stage/commit/push without separate authorization.

**Goal:** Build a verified Linux/NVIDIA release that the researcher can prepare before rental, use to capture Paper 1 measurements in a bounded rental campaign, verify/copy, and shut down without spending GPU time on software development or offline modeling.

**Architecture:** Reuse the existing streaming client, duration parser, scheduler primitives and immutable bundle infrastructure. Add a version-specific admission collector, release/configuration lock, and a small campaign state machine. Package this as a pinned Linux/amd64 image; CPU modeling/evaluation remains separate from the GPU acquisition process and cannot read sealed final outcomes before model freeze.

**Tech Stack:** Python3.12 harness + existing uv.lock/Pydantic/PyArrow/OpenAI client; vLLM0.25.0 candidate image; Linux/amd64; TOML/JSON/Parquet; pytest/Ruff; Bash only for environment/SSH entrypoint, no experiment logic in shell. Main statistical dependencies, if needed, are a separately reviewed/locked CPU analysis environment, not pip-installed into the GPU runtime.

**Spec:** [Vietnamese rental runbook / proposed concrete main design](../specs/2026-10-13-paper1-nvidia-rental-runbook.md), [research design](../specs/2026-09-16-paper1-research-design.md), [P1-A01](../decisions/2026-09-20-p1-a01-information-queueing-amendment.md).

**Status (2026-10-27):** `OFFLINE_REMEDIATION_T0_T11_SYNCHRONIZED_G0_SAFE_BLOCKED` (Gate `G0 SAFE_BLOCKED`; see [remediation plan](2026-10-16-paper1-nvidia-review-remediation-plan.md) and [baseline inventory](../decisions/2026-10-16-nvidia-remediation-baseline.md), which preserves the superseded pre-remediation status claim). Adversarial review on 2026-10-16 identified 21 findings (`R01`–`R21`) across runtime CLI wiring, collector persistence, scheduler state reconstruction, release/Docker packaging, and statistical evaluation. Offline software remediation and verification tasks `T0`–`T10` are accepted offline and `T11` is synchronized (`scientific_acceptance = False`); gates `G2` (live `linux/amd64` Docker image build and full `.safetensors` weight shard digest verification), `G3` (live GPU qualification), `G4` (132-run GPU capture), and `G5` (empirical final evaluation) remain pending (`PENDING_GPU_CAPTURE`).

Task1 files: [`nvidia-campaign-v1.toml`](../../configs/nvidia-campaign-v1.toml), [`nvidia_contract.py`](../../src/paper1/nvidia_contract.py), [`contract tests`](../../tests/test_nvidia_contract.py). Latest targeted verification:45 tests passed (contract/protocol/workload), Ruff and whitespace checks passed. Historical protocol/V10/export/diagnostic checkpoint hashes are unchanged. No main GPU qualification has occurred.

Task2 files: [`nvidia_workload.py`](../../src/paper1/nvidia_workload.py), [`nvidia_release.py`](../../src/paper1/nvidia_release.py), [`workload tests`](../../tests/test_nvidia_workload.py), [`release tests`](../../tests/test_nvidia_release.py), [`release-assets-v1/manifest.json`](../../environment/nvidia/release-assets-v1/manifest.json). Genuine pinned Qwen2.5 `LOCAL_TOKENIZER_SNAPSHOT` verification (`LOCAL_TOKENIZER_INPUTS_CHECKED`, 369,600 measurement attempts + 58,080 warmup attempts) is retained; full weight/shard/release verification remains gated by Remediation Task `T6`.

Tasks 3–6 & 8–10 offline files: [`openai_stream.py`](../../src/paper1/backends/openai_stream.py), [`vllm_admission.py`](../../src/paper1/vllm_admission.py), [`vllm-0.25.0-admission.patch`](../../experiments/patches/vllm-0.25.0-admission.patch), [`nvidia_qualification.py`](../../src/paper1/nvidia_qualification.py), [`nvidia_calibration.py`](../../src/paper1/nvidia_calibration.py), [`nvidia_campaign.py`](../../src/paper1/nvidia_campaign.py), [`nvidia_commands.py`](../../src/paper1/nvidia_commands.py), [`Dockerfile`](../../environment/nvidia/Dockerfile), [`entrypoint.sh`](../../environment/nvidia/entrypoint.sh), [`build-release.sh`](../../environment/nvidia/build-release.sh), [`release.json`](../../environment/nvidia/release.json), [`session.env`](../../environment/nvidia/session.env), [`OPERATOR_HANDOFF.md`](../../environment/nvidia/OPERATOR_HANDOFF.md), [`length_model.py`](../../analysis/main/length_model.py), [`service_model.py`](../../analysis/main/service_model.py), [`queue_models.py`](../../analysis/main/queue_models.py), [`evaluate.py`](../../analysis/main/evaluate.py), [`paper1_ru.tex`](../../manuscript/paper1_ru.tex), [`paper1_ru.pdf`](../../manuscript/paper1_ru.pdf), and their test suites ([`test_vllm_admission.py`](../../tests/test_vllm_admission.py), [`test_nvidia_qualification.py`](../../tests/test_nvidia_qualification.py), [`test_nvidia_calibration.py`](../../tests/test_nvidia_calibration.py), [`test_nvidia_campaign.py`](../../tests/test_nvidia_campaign.py), [`tests/analysis/`](../../tests/analysis/)) — under active remediation per `T0`–`T12`.

## Global Constraints

- All work stays in the existing `codex/paper1-wp0-wp1` worktree/project; preserve user changes and V1–V10/raw/derived sealed evidence. No broad Git or filesystem cleanup.
- One primary7B and one external3B on one A100 SXM80; primary BF16, TP1, PP1, context8192, maxseqs16, batchtokens8192, fcfs, chunked prefill ON, prefix cache OFF, async scheduling OFF, GPU utilization0.90.
- Exact model revisions are `a09a35458c702b33eeacc393d103063234e8bc28` and `aa8e72537993ba99e69dfaafa59ed015b17504d1`. Verify LICENSE, file bytes and tokenizer, not just model names.
- `max_tokens` is not actual N; fixed and natural modes are distinct; missing C/Q remains null; no client-count substitution.
- C/Q is the post-first-schedule decision state; initial W excludes post-admission preemption waiting, which belongs to S.
- Keep protocol TOML bytes and historical schemas intact; new artifacts get explicit versions.
- Default main ordinary N=2000/run, tail N=10000/run; 3 replicates11/29/47; fixed attempt budgets2200/11000; warmup200–400 with440-attempt ceiling; no success-target replacement loop.
- Main matrix132 runs/336000 target completions; exact table and splits in runbook. E0/overhead/CAP-CAL/DEADLINE-CAL/probes/warmup are additional, separately counted.
- Every wait/dispatch/drain has a finite bound; request timeout300s, drain600s, warmup1800s, generator outstanding safety limit512.
- All new `paper1ctl` commands must have no-live defaults and explicit authorization/manifest binding for GPU work. No provider billing key needed inside experiment; no auto-terminate provider API.
- Main signatures include researcher/supervisor as required by existing protocol. Approval of this plan is not fabricated live authority.
- FINAL outcomes are captured but not used by calibration, model/feature selection or prediction inputs. Full offline tests may use synthetic final fixtures only.
- Validate artifact contents from source, not only reported statuses. Reviewers can reject a task independently; implementer/reviewer are separate per user's existing workflow.

## Delivery tracks and gates

| Track | Tasks | Gate / dependency |
| --- | --- | --- |
| GPU acquisition release | 1–6 | Offline `READY_TO_RENT_FOR_QUALIFICATION` |
| GPU validation | 7 | Real E0/state/overhead + costs/signatures → MAIN_READY |
| Offline scientific analysis | 8–9 | Can be implemented before renting using fixtures; measured fits wait for development data |
| Manuscript/reproduction | 10 | Paper draft, not journal acceptance |

Implement Tasks1–6 and fixture-only parts of Tasks8–9 before paying for main collection. Task7 is the unavoidable hardware step; do not claim fake-engine tests certify GPU semantics. `QUALIFICATION_FAILED` is a valid terminal result; do not repair software on an expensive idle GPU by default.

## File map: deliberately small modules

```text
configs/nvidia-campaign-v1.toml                  concrete runbook choices / cells / budgets
src/paper1/nvidia_contract.py                    strict configuration + expanded run inventory
src/paper1/nvidia_release.py                     allowlist package, source/model/image lock, receipts
src/paper1/nvidia_workload.py                    tokenizer-exact prompts / splits / schedules
src/paper1/vllm_admission.py                     collector contract + state reconstruction/joins
experiments/patches/vllm-0.25.0-admission.patch   minimal reviewed pinned-engine hook
src/paper1/nvidia_qualification.py               Linux capture / compatibility / overhead decision
src/paper1/nvidia_calibration.py                 bounded capacity probes / ETA / deadlines
src/paper1/nvidia_campaign.py                    state machine / ownership / resume / artifacts
src/paper1/nvidia_commands.py                    paper1ctl CLI (thin dispatch only)
environment/nvidia/Dockerfile                   reproducible Linux image
environment/nvidia/entrypoint.sh                key-only SSH and idle supervisor, no auto-inference
environment/nvidia/build-release.sh             offline build/test/package steps, no implicit push
analysis/main/length_model.py                   capped discrete length estimator
analysis/main/service_model.py                  positive service families and feature contracts
analysis/main/queue_models.py                   Q0/Q1-serial/gated Q1-state
analysis/main/evaluate.py                       frozen-model final evaluation / figures / tables
analysis/main/requirements.lock                 optional CPU numerical dependencies, reviewed first
tests/test_nvidia_*.py                          mirror module contracts
tests/test_vllm_admission.py                    source/clock/state/identity corruption fixtures
tests/analysis/test_*.py                        probabilistic/software acceptance tests
```

Do not retrofit `mei_*` as NVIDIA commands. Reuse small verified pure functions where their schema/clock semantics match, not a framework rewrite. Existing `runner.py`/`backends/openai_stream.py` edits must be backward-compatible and targeted; old Mac tests stay unchanged except new assertions where necessary.

## Task 1 — Configuration and complete run accounting

**Files:** create `configs/nvidia-campaign-v1.toml`, `src/paper1/nvidia_contract.py`, `tests/test_nvidia_contract.py`.

**Interfaces:** `load_campaign(path)->CampaignConfig`; `expand_runs(config)->tuple[RunPlan,...]`; RunPlan has `run_id,model_id,stage,cell_id,generation_mode,replicate_seed,split,completion_target,attempt_budget,timeout_s,warmup_min,warmup_max`. Frozen config serializes canonical JSON. No I/O or GPU actions in expansion.

- [x] RED: create the accounting/invariant tests below and observe missing implementation failure.

```python
from pathlib import Path
from paper1.nvidia_contract import load_campaign, expand_runs

def test_core_accounting_matches_specified_runbook():
    runs = expand_runs(load_campaign(Path("configs/nvidia-campaign-v1.toml")))
    assert len(runs) == 132
    assert len({r.run_id for r in runs}) == 132
    assert sum(r.completion_target for r in runs) == 336_000
    assert sum(r.attempt_budget for r in runs) == 369_600
    assert {r.replicate_seed for r in runs} == {11, 29, 47}
    assert all(r.attempt_budget > r.completion_target for r in runs)
    assert all(r.split == "FINAL" for r in runs if r.stage in {"E3", "E4", "E5"})
```

- [x] Implement strict immutable dataclasses/enums, unknown-field rejection, unique run IDs and exact runbook matrix. Alias model IDs are `main7b`/`external3b`; generated instance-specific UUIDs belong to later runtime capture, not invented config.
- [x] Add rejection tests for context overflow, invalid cap/mode, negative rate/budget, duplicate cells, changing frozen limits and hidden retries.
- [x] GREEN: `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_contract.py`; Ruff changed paths. Review config expansion before Task2.

## Task 2 — Offline assets, workload and leakage boundaries

**Files:** create `nvidia_workload.py`, `nvidia_release.py`, their tests; reuse tokenization/checksum/no-replace primitives without modifying historical outputs.

**Interfaces:** `build_assets(config, snapshot_paths, destination)->AssetManifest`; `verify_assets(manifest)->VerificationReport`; `estimate_budget(plans, probe_rates, fixed_seconds, hourly_rate)->BudgetReport`. Build accepts only local verified snapshots; separate prepare-assets command can download pinned files with explicit destination before measurement. BudgetReport stores measured sources, variables and lower/base/upper scenarios.

- [x] RED tokenizer fixture test:

```python
def test_assets_keep_families_and_targets_disjoint(asset_fixture):
    manifest = asset_fixture.build()
    rows = asset_fixture.read_rows(manifest)
    groups = {s: {r.prompt_group_id for r in rows if r.split == s}
              for s in ("TRAIN", "SELECTION", "FINAL")}
    assert not (groups["TRAIN"] & groups["FINAL"])
    assert not (groups["SELECTION"] & groups["FINAL"])
    assert all(asset_fixture.token_count(r.messages) == r.expected_input_tokens for r in rows)
    assert all(r.expected_input_tokens + r.output_tokens_max <= 8192 for r in rows)
```

`asset_fixture` is a deterministic temporary fixture in the new test file: fake tokenizer counts list tokens; actual tokenizer verification runs as a separate offline asset gate before release. Never mark fake-tokenizer tests as actual Qwen evidence.

- [x] Implement three preassigned task classes, deterministic variant IDs, related-prompt grouping and exact-token padding/trimming before freeze. Main32 budget impossibility is an error, not reclassification.
- [x] Materialize RNG marks/unit-rate exponential schedule skeletons for every fixed attempt budget; run hashes and phases preserved. After calibration, deterministically map each skeleton to concrete offsets and hash them before main freeze. Closed-loop inventory and Poisson arrival-time inventory are distinct. E4 piecewise integrated-intensity sampler gets an analytical mean-count test.
- [x] Implement source allowlist packaging including untracked source, with rejection of `.env`, credentials, SSH keys, raw/history/model binaries. Store build code digest and dependency locks. No Git mutation required.
- [x] Budget test: two sequential plans of100 requests each at2req/s plus10s fixed => base110s. Open-loop schedule estimate uses actual last arrival offset, not service throughput division. Mark uncertainty as planning buffer.
- [x] Tests: schema/corruption/symlink/path-escape/no-overwrite/token-group and deterministic replay. Review source/hash inventory and LICENSE handling.

## Task 3 — Version-specific vLLM admission telemetry and payloads

**Files:** create `vllm_admission.py`, pinned patch, `test_vllm_admission.py`; modify streaming backend only for explicit vLLM request settings and identity plumbing; add regression in `tests/backends/test_openai_stream.py`.

**Interfaces:** `validate_admission_trace(events, request_rows, config)->StateValidation`; `join_state(request_rows, validated_trace)->tuple[QualifiedRequest,...]`. Event fields: `request_id,engine_request_id,event_kind,decision_id,monotonic_ns,clock_domain_id,running_ids,waiting_ids,preempted_ids,terminal_reason`; all identities are checked, missing remains null and blocks state-dependent use.

- [x] RED simultaneous-admission fixture and test:

```python
def test_joint_admission_uses_same_post_decision_state():
    events = decision_fixture(queued=("a", "b", "c"), admitted=("a", "b"))
    report = validate_admission_trace(events, request_fixture("a", "b", "c"), config_fixture())
    assert report.first_admission["a"].C_adm == 2
    assert report.first_admission["b"].C_adm == 2
    assert report.first_admission["a"].Q_adm == 1
    assert report.first_admission["b"].Q_adm == 1
```

Fixtures are defined in `tests/test_vllm_admission.py` to emit QUEUED, one schedule decision with post-state, FIRST_SCHEDULED and terminal events with consistent timestamps. Tests mutate exactly one field each for wrong IDs, duplicate admission, absent completion, clock mismatch and preemption double-counting.

- [x] Inspect **tagged v0.25.0 upstream source** in CPU workspace, record hashes and actual hook locations. Hook at completion of first scheduler decision, not HTTP entry or prefill beginning; verify meaning of scheduler running/waiting/skipped sets. Stop/revise mapping if semantics cannot match runbook, do not monkeypatch by name assumption.
- [x] Patch emits tiny buffered events with correct simultaneous-decision post-state; no scheduling decisions, model outputs or order changes. Retain A upstream and B/C identical patched sources. Missing B/C source identity blocks overhead gate.
- [x] Backend FIXED_LENGTH explicitly sends `ignore_eos=true,min_tokens=M,max_tokens=M`; natural sends `ignore_eos=false`. Keep actualN/finish reason and validate N=M for fixed after execution. Existing MLX requests do not receive unsupported vLLM flags.
- [x] Add terminal/error/cancel/re-admission trace tests and parity of API-duration boundaries to event-derived W/S/T on fixtures. Ignore aggregate gauge as authoritative per-request state.
- [x] Run all existing telemetry/client/runner/readiness tests plus new ones. Independent source review before image freeze. Live qualification stays Task7.

## Task 4 — Linux image, capture and reproducible operational release

**Files:** create three `environment/nvidia/` files, `nvidia_qualification.py`, tests; add `paper1ctl = "paper1.nvidia_commands:main"` only when Task6 provides module.

**Interfaces:** `capture_runtime()->RuntimeEvidence`; `check_runtime(release,evidence)->PreflightReport`; `verify_compatibility(response_fixtures, source_mapping)->CompatibilityReport`. Report strings cannot assert success without corresponding evidence hashes.

- [x] RED tests: reject wrong model revision/image digest/driver support, missingGPU/MIG, foreign listener, free disk<100GB before run, secret-bearing captures and invented compatibility flag. Accept unsupported optional temperature field as null, not no-warning.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Build from verified upstream image digest, not literal `latest`. Install required OS tools at image build time. Create isolated harness Python3.12 venv from reviewed Linux lock; engine runtime retains upstreamTorch/CUDA. Record full resolved versions and CLI help. (`Dockerfile` and staged build context verified offline in `T6`; live `linux/amd64` container build receipt remains gated on `G2`.)
- [x] Implement key-only sshd/custom Pod entrypoint: no password, no automatic inference/restart, write host keys on container start, read public key only from provider-designated configuration. Never embed private keys in image.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Capture host nvidia-smi/driver/device, container runtimeCUDA, CPU/RAM/disk limits and complete effective serving config. Sanitize logs by allowlist. Version-specific flag compatibility is checked from actual image and from pinned response/source evidence. (Offline runtime capture/parser verified in `T5`/`T6`; live host GPU capture requires `G3`.)
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` CPU build/smoke test on Linux/amd64 or emulation; test CLI help/schema/release verification/SSH file copy. GPU health remains unchecked, explicitly report it.
- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Generate non-secret session instructions with actual image digest/paths; user supplies SSH address/account and authorized cost ceiling. Registry publication requires separate permission; release is not RENT_READY until image can be pulled by the selected provider. (`session.env` and `OPERATOR_HANDOFF.md` verified offline in `T7`/`T11`; built image digest and full weight digests remain pending `G2`.)

## Task 5 — Bounded qualification, calibration and estimator

**Files:** complete `nvidia_qualification.py`; create `nvidia_calibration.py`, `tests/test_nvidia_qualification.py`, `tests/test_nvidia_calibration.py`.

**Interfaces:** `run_qualification(config, backend, evidence_sink)->QualificationReport`; `capacity_search(probe, config)->CapacityReport`; `freeze_rates_and_deadlines(capacity, deadline_calibration, skeletons)->ScenarioFreeze`. DEADLINE-CAL is a separately authorized1100-attempt/≥1000completion/seed101 calibration per model before main. Dependency injection makes CPU tests incapable of live inference by default.

- [x] RED budget/precision tests:

```python
def test_unbracketed_capacity_is_not_promoted(always_stable_probe):
    report = capacity_search(always_stable_probe, calibration_config())
    assert report.status == "CAPACITY_UNRESOLVED"
    assert report.probe_count <= 7

def test_inconclusive_overhead_blocks_main(overhead_inconclusive_fixture):
    report = qualify_fixture(overhead_inconclusive_fixture)
    assert not report.main_allowed
    assert report.status == "INCONCLUSIVE"
```

Create local fixtures/fakes with fixed counters/clock; no waiting120s in unit tests. Probe count refers to4 ladder+3bisection and excludes the separately recorded120s closed-loop r0 run.

- [x] Implement both-model E0+state probe and2regimes×6blocks×3conditions×84requests overhead; exact3024/model. Regimes use burst4 and burst32 with maxseqs16 unchanged;20setup sequential,64measured. Preserve all A/B/C attempts, warmup exclusion, fixed-generation pairing and no replacement.
- [x] Reuse reviewed block-log ratio arithmetic if schema matches; otherwise new adapter with hand-calculated5%boundary tests. Overlap5/6 required per regime; queue5/6 required onlyburst32. Never treat insufficient interval precision as pass.
- [x] Implement bounded capacity algorithm and pass inequalities exactly from runbook. Predeclare1s resource samples, request/drain/warmup/attempt limits. Store raw captures and uncertain bracket; no free-running search.
- [x] Implement time/cost estimator from observed cell probes and post-CAP concrete offsets; deadline grid only from separate DEADLINE-CAL, not later OPEN-DEV. Bind both-model calibration and derived schedules before main. Test that OPEN-DEV/FINAL file reads are forbidden at this stage and changing FINAL outcomes cannot affect output.
- [x] Verify error paths: timeout, saturation, noisy queue, dispatch lag, insufficient completions, missing operator cost approval. Review before campaign state machine can allow main.

## Task 6 — Campaign runner, no-duplicate resume and copy verification

**Files:** create `nvidia_campaign.py`, `nvidia_commands.py`, tests; minimal package script registration; test portability with real existing client/storage fixtures.

**Interfaces:** `campaign_main(argv)->int`; `advance_campaign(context)->CampaignState`; states `PREPARED,PREFLIGHT_OK,QUALIFIED,ESTIMATED,MAIN_READY,COLLECTING,CAPTURE_COMPLETE,PARTIAL,FAILED,COPY_VERIFIED`. Artifact statuses and scientific sufficiency are separate. `resume` is not an implicit retry.

- [x] RED state-machine tests:

```python
def test_completed_or_started_run_is_never_replayed(campaign_fixture):
    c = campaign_fixture.with_states("COMPLETE", "FAILED", "PLANNED_NOT_STARTED")
    c.resume()
    assert c.backend.started_run_ids == [c.run_ids[2]]

def test_gpu_exit_does_not_authorize_provider_termination(campaign_fixture):
    c = campaign_fixture.complete()
    assert not c.provider_actions
    assert c.copy_receipt is None
```

Fixture supplies fake backend/clock/storage and raises on any provider API call. Include Ctrl-C, SSH-disconnect persistence, stale locks, competing launcher and partial finalization tests.

- [x] Implement all `paper1ctl` commands in runbook as thin entrypoints. GPU-action commands require exact main/qualification manifest digest + run scope + cost/time ceiling authorization; no generic shell command field in manifest.
- [x] Single owned GPU/server + local client; no Python result-analysis jobs during acquisition. Server restarts only at predeclared model/replicate boundaries; drain and warm-up at cell boundaries. Model order counterbalanced across macroblocks: 7B11→3B11→3B29→7B29→7B47→3B47 after qualification/calibration; shuffle cells within each role/replicate using frozen seed, hold FINAL visibility separate.
- [x] E1 sequential, E2 closed-loop and E3/E4 precomputed open-loop use distinct adapters. Schedule lag/outstanding cap is explicit; reject coordinated omission. Unsent requests are never missing without explanation.
- [x] E4 warm-up uses steady0.6×lambda_cap, not the low/highperiodic process. Drain before every measurementwindow; retain emptyqueue evidence and reset E4phase0. Label E3/E4/E5queue finite-window empty-start and mirror in simulator; do not claim stationary empirical means solely from warm-up.
- [x] Hash-addressed per-run no-replace commit + campaign receipt/checkpoint. Handle source drift, GPU UUID change or image change as newconfiguration, not seamless same-h resume. Failure bundle remains terminal; future rerun needs newID/reason/authority.
- [x] Export preserves raw/logs/manifest/qualification/sealed-final. Archive verifier rejects traversal/absolute members/symlink escapes; rehash each raw bundle. Copy receipt outside immutable package; no provider terminate on mere exit0.
- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Full fake campaign counts and zero-overwrite test; offline release-check on clean extraction; source/secret scanner. Review gate: all commands exist, tests pass, operator transcript captured and no undocumented environment variable required. (Offline `O01`–`O13` rehearsal verified in `T7` with `OFFLINE_FIXTURE` / `NOT_SSH_VALIDATED`; live SSH/GPU execution remains gated on `G2`–`G4`.)

## Task 7 — Hardware session: qualification then capture, not coding on rented GPU

**Files produced:** `environment/nvidia/<campaign>/`, `data/raw/nvidia/<campaign>/`, calibration/reports/receipts outside raw. They are generated evidence, not handwritten expected JSON.

- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Before rental: Task1–6 reviewed, CPU fixtures pass, release/model assets available; primary runbook switches only to `READY_TO_RENT_FOR_QUALIFICATION` with exact source/image lock.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` User deploys selected GPU/volume/image; directSSH test and verify host/image/GPU. Do not create account or spend money automatically.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Preflight → E0/state/overhead → both-model CAP-CAL/DEADLINE-CAL/probes → concrete schedule/deadline/ETA freeze. Fail means stop/save/review; not a loop of automatic repair attempts.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Freeze runtime/main/cost manifest and obtain required human signatures. Confirm enough prepaid balance/volume and finite max duration. If unavailable, save state and release GPU.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Collect already-planned DEVELOPMENT and sealed FINAL. Validate raw accounting, source hashes and terminal status; export and independently verify Mac copy.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Stop owned process and user terminates providerPod only after copy receipt and persistent backup verified. Record charge duration/cost facts from provider, not estimate only.
- [ ] `[REQUIRES_G2_OR_LIVE_GPU]` Declare exactly captured/missing/failed conditions and support; `CAPTURE_COMPLETE` is not `SCIENTIFIC_DATA_SUFFICIENT`. Do not run entire fulltest suite or graph updater while acquiring measurements.

## Task 8 — Main service model and discrete output-length model, CPU only

**Files:** create `analysis/main/length_model.py`, `service_model.py`, `tests/analysis/test_service_models.py`, `tests/analysis/test_length_model.py`; dependencies in separate lock after explicit approval. Do not modify sealed V10 report implementation.

**Interfaces:** `fit_length(train, contract)->LengthModel`; `pmf(model,x,z,M)->array[M+1]`; `fit_service(train,family,contract)->ServiceModel`; `oracle_cdf(model,s,x,z,N)->float`; `online_cdf(service,length,s,x,z,M)->float`; `freeze_models(models,selection_report)->ModelManifest`.

- [x] RED fundamental probability tests:

```python
def test_online_marginalizes_instead_of_using_test_length():
    oracle = lambda s, n: {1: 0.25, 2: 0.75}[n]
    assert mixture_cdf(1.0, oracle, {1: 0.4, 2: 0.6}) == pytest.approx(0.55)

def test_fixed_length_point_mass_recovers_oracle():
    oracle = lambda s, n: min(1.0, s / (n + 1))
    assert mixture_cdf(2.0, oracle, {4: 1.0}) == oracle(2.0, 4)
```

`mixture_cdf(s, oracle, pmf)` is a pure function in `length_model.py`; rejects negative/nonfinite/non-normalized mass and lengths outside0..M. Imports and fixtures belong in tests; no references to unspecified helper modules.

- [x] Primary length estimator proposal: capped discrete-time logistic hazard over n=0..M-1 with features `[1,log1p(n),log1p(Lin),log1p(M),log(C_adm),task_onehot]`, fixed L2 penalty1e-3 (intercept unpenalized), train-only normalization and fixed optimizer limits. P(N=n)=survival_to_n×hazard_n; terminal massP(N=M)=remaining survival. This treats capped observations correctly; do not infer uncapped EOS distribution pastM. Fixed mode uses point mass. Record saturation/nonconvergence and all class encodings.
- [x] Service baseline: empirical and token-linear; positive-support LN/Gamma/Weibull with conditional mean link features `[1,log1p(Lin),log1p(N),log(C_adm),task_onehot]`, separate fixed/natural strata. Q adds only declared ablation feature `log1p(Q_adm)` selected on selection data. Constant family dispersion first. Online numerical evaluation sums over discrete N using same state and class as oracle; no futureW/trajectory or heldout labels.
- [x] Freeze numerical bounds/init/convergence settings in analysis contract and synthetic recovery before fitting real data. Any optimizer configuration change versions analysis, not silent favorable restart. Use independent quadrature/closed-form CRPS tests; no transcribed statistics.
- [x] Grouped fitting with TRAIN only, select via mean per-run CRPS on SELECTION, tie rule simplest model; lengthmodel held fixed across families. Record all candidate failures; no winner if state support/censoring invalid. Scope extrapolation separately rather than dropping difficult cells.
- [x] Calibration/residuals, block uncertainty and input feature availability tests; file-open guard rejects FINAL during fit/selection. Freeze artifacts/code/datasets before evaluator can open final outcomes.

## Task 9 — Queue propagation and scientific evaluation, CPU only

**Files:** create `queue_models.py`, `evaluate.py`, tests. **Interfaces:** `mg1_mean(lambda_,ES,ES2)->float|NoStationaryMean`; `simulate_serial(arrivals,service_law,seed)->Simulation`; `simulate_state(arrivals,kernel,K,seed,contract)->Simulation`; `evaluate_final(frozen_manifest, final_bundles)->EvaluationReport`.

- [x] RED analytical/event tests:

```python
def test_mg1_reference_and_instability():
    assert mg1_mean(0.2, 2.0, 8.0) == pytest.approx(4.0 / 3.0)
    with pytest.raises(NoStationaryMean):
        mg1_mean(0.5, 2.0, 8.0)

def test_serial_fcfs_timeline():
    result = simulate_serial([0.0, 1.0, 5.0], fixed_services([2.0, 3.0, 1.0]), 11)
    assert result.waits == [0.0, 1.0, 0.0]
    assert result.departures == [2.0, 5.0, 6.0]
```

Define exception in `queue_models.py` and `fixed_services` test fixture providing request-index service values; production simulation draws from frozen kernel, never test outcomes.

- [x] Q0/Q1-serial share isolated S0; finite moments/Poisson/IID/stability checked. Q1 means versus PK have explicit Monte Carlo uncertainty; p99/deadline from simulator, not mean formula.
- [x] Q1-state only after state/admission/support contract signed; K16 is proposal not inferred law. Test K1 reduction, simultaneous departures→arrivals→jointadmission, Cincludes tagged and no resampling, queue drift, conservation and unsupported-state failure.
- [x] Final evaluator opens immutable model manifest before rawlabels. Separate service oracleonline diagnostics (observed admissionZ allowed) from end-to-end predictions (simulateZ internally). Measured Q2 remains reference; replay cannot masquerade as independent prediction.
- [x] Evaluate mean/p95/p99/deadline/throughput/errors, bursty and zero-shotE5, then optional calibratedE5 from separatedevelopment. All-attempt deadline bounds retain unresolvedcensoring. Restore runbook uncertainty/adequacy semantics and no nearzero relative divide.
- [x] Escalation decision only from selection: primary paired CRPS≥10% gain with uncertainty; ModelB/E6 requires separate spec/plan and possibly extra rental. Never auto-build complex iterationmodel during rented campaign.
- [x] Test FINAL poisoning changes evaluation only, not model/λ/deadline/K/family artifacts; fixed manifest mismatchblocks evaluation. Preserve negative/inconclusive results.

## Task 10 — Reproducible paper package and operator handoff

**Files:** generated versioned `results/tables/`, `results/figures/`, `results/reports/nvidia-<version>/`; manuscript source under `manuscript/`; update only current status docs with historically scoped entries.

- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Create requirements-to-results table for RQ1–RQ4 (`RQ1`, `RQ2`, `RQ3`, `RQ4a`, `RQ4b`); every claimed number has source bundle/model/evaluation digest. Explicitly mark skipped cells, finite scopes, lack of productiontraffic and hardwaretransfer boundaries. (Offline `v3` per-stratum schema and generators verified on synthetic fixtures in `T11`; empirical NVIDIA cells remain `[PENDING_GPU_CAPTURE: ...]` until `G4`/`G5`.)
- [x] One CPU reproduction command regenerates tables/figures from verified processed data + frozen model, without GPU/network. Tests compare machine-readable outputs, not imagepixels alone.
- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Write Russian manuscript sections per original spec and Englishabstract; no new evidence in conclusion. Novelty remains bounded by survey/closestpriorart; do not promise journal acceptance. (Pre-registration methodological draft synchronized in `T11` with `G0 SAFE_BLOCKED` and `\PendingGpuCapture`; final empirical numbers await `G4`/`G5`.)
- [x] Compile/render manuscript under LaTeX skill when this task is executed; inspect citations, equations, tables and figures. Do not require paidGPU for this.
- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Independent reviewer checks evidence trace, scientificclaims and full runbook on cleanrelease; archivecode/checksums/license/config and remove secrets from shareable package without rewriting raw originals. (Offline review completed through `T0`–`T11`; post-capture scientific sufficiency review awaits `G5`.)
- [ ] `[SCOPED_OFFLINE_ONLY_SEE_T6_T7_T11]` Final operator handoff includes exact release-specific commands, expected outputs, failurebranches, bill-stop instructions and tested host/platform constraints. Only then say “follow these steps”; do not call this plan itself runnablesoftware. (`OPERATOR_HANDOFF.md` `O01`–`O13` verified offline in `T7`/`T11`; live rental execution awaits `G2`.)

## Remediation Traceability Table (`T0`–`T11`)

| Remediation Task | Legacy `2026-10-13` Tasks Covered | Remediation Scope & Gate Boundary | Independent Review Report | Regression Test Modules |
| --- | --- | --- | --- | --- |
| `T0` | All (`1`–`10`) | Freeze baseline SHA-256 inventory, quarantine pre-remediation status claims, set `G0 SAFE_BLOCKED` | [`t0-independent-review.md`](../../results/reports/nvidia-remediation-v1/t0-independent-review.md) | `tests/test_nvidia_contract.py` |
| `T1` | Task `3` | Pinned vLLM 0.25.0 source audit (`702f4814fe54fabff350d43cb753ae3e47c0c276`) and hook mapping | [`t1-independent-review.md`](../../results/reports/nvidia-remediation-v1/t1-independent-review.md) | `tests/test_vllm_admission.py` |
| `T2` | Task `3` | Streaming backend (`openai_stream.py`) request identity chain, `FIXED_LENGTH` / `NATURAL_EOS` flags, and vLLM patch | [`t2-independent-review.md`](../../results/reports/nvidia-remediation-v1/t2-independent-review.md) | `tests/backends/test_openai_stream.py`, `tests/test_vllm_admission.py` |
| `T3` | Task `3` | Admission collector two-phase receipt confirmation, exclusive file creation, and deadline-bounded `close(timeout_s)` | [`t3-independent-review.md`](../../results/reports/nvidia-remediation-v1/t3-independent-review.md) | `tests/test_vllm_admission.py` |
| `T4` | Task `3` | Whole-engine scheduler lifecycle state machine, joint-decision atomicity, and temporal consistency before qualifying `C_adm`/`Q_adm` | [`t4-independent-review.md`](../../results/reports/nvidia-remediation-v1/t4-independent-review.md) | `tests/test_vllm_admission.py` |
| `T5` | Tasks `5`, `6` | Real HTTP/SSE runtime adapter, warm-up clock & frozen schedule contract, qualification/calibration/capture wiring | [`t5-independent-review.md`](../../results/reports/nvidia-remediation-v1/t5-independent-review.md), [`t5-final-acceptance-2026-10-23.md`](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md) | `tests/test_nvidia_runtime.py`, `tests/test_warmup_clock_contract.py`, `tests/test_nvidia_qualification.py`, `tests/test_nvidia_calibration.py`, `tests/test_nvidia_campaign.py` |
| `T6` | Tasks `2`, `4` | Two-layer release descriptor (`release.json`) & receipt, `prepare-assets` weight/tokenizer separation, `Dockerfile` upstream interpreter & locked venv | [`t6-independent-review.md`](../../results/reports/nvidia-remediation-v1/t6-independent-review.md), [`t6-round3-verification-2026-10-25.md`](../../results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md) | `tests/test_nvidia_release.py`, `tests/test_nvidia_release_integration.py`, `tests/test_nvidia_workload.py` |
| `T7` | Tasks `6`, `7`, `10` | Executable `OPERATOR_HANDOFF.md` (`O01`–`O13`), `prepare-operator-inputs.py`, atomic `export`, and deep `verify-copy` | [`t7-independent-review.md`](../../results/reports/nvidia-remediation-v1/t7-independent-review.md) | `tests/test_nvidia_operator_workflow.py` |
| `T8` | Task `8` | Canonical frozen model manifest `v2`, external freeze anchor receipt, and distribution-correct CRPS (`probability_scores.py`) | [`t8-independent-review.md`](../../results/reports/nvidia-remediation-v1/t8-independent-review.md) | `tests/analysis/test_service_models.py`, `tests/analysis/test_probability_scores.py` |
| `T9` | Task `9` | Isolated `S0` eligibility, regime-separated queue ladder (`Q0`, `Q1-serial`, `Q1-state`, `Q2`), and zero-leakage `FINAL` evaluation | [`t9-independent-review.md`](../../results/reports/nvidia-remediation-v1/t9-independent-review.md) | `tests/analysis/test_queue_models.py`, `tests/analysis/test_evaluation.py` |
| `T10` | Task `9` | Two-stage hierarchical cluster-block bootstrap (`uncertainty.py`), `D6-A2` boundary rule, `D9` residual rule, `D10` paired cluster Model B gate | [`t10-independent-review.md`](../../results/reports/nvidia-remediation-v1/t10-independent-review.md) | `tests/analysis/test_uncertainty.py`, `tests/analysis/test_evaluation.py` |
| `T11` | Task `10` | Per-stratum `v3` `rq_rows` (`RQ1`–`RQ4b`), three-mode trust-anchored reproduction, residual diagnostics, documentation & manuscript sync (`paper1_ru.tex`/`.pdf`) | [`t11-independent-review.md`](../../results/reports/nvidia-remediation-v1/t11-independent-review.md) | `tests/analysis/test_evaluation.py`, `tests/test_nvidia_operator_workflow.py` |

## Verification matrix and local commands

At execution time use the project venv and bytecode/cache suppression so historical closure proofs do not drift. New files do not exist yet; these are future acceptance commands, not claims of passing now.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_contract.py tests/test_nvidia_workload.py tests/test_nvidia_release.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_vllm_admission.py tests/test_nvidia_qualification.py tests/test_nvidia_calibration.py tests/test_nvidia_campaign.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/analysis
.venv/bin/ruff check --no-cache src tests experiments
git diff --check
```

Run existing backend/runner/e0/readiness/storage suites after overlappingchanges; broader repo suite once beforerelease. Record real sandbox-only failures separately, do not suppress a failingtest as success. Run `graphify update .` after codechanges and beforefreeze, never during live collection. Protect existingraw/exports by before/after SHA inventory.

| Requirement | Authoritative task |
| --- | --- |
| No paidGPU for software preparation | 1–6 |
| Immutable model/runtime/source/config | 2–4 |
| Correct W/S/T + admission state | 3,5,7 |
| Workload tokens/modes/splits | 1–2,8 |
| Open/closed-loop distinction | 5–6 |
| Complete errors/censoring/no replacement | 1,5–6,9 |
| Runtime/price based on actual probes | 5,7 |
| One-session capture with protected finalsets | 2,6,8–9 |
| Copyverified before billingtermination | 6–7 |
| Oracle/online and queue validity | 8–9 |
| E5/no automatic expensiveextensions | 1,7,9 |
| Paper artifact/reproducibility | 10 |

## Self-review / approval boundaries

All tasks refer to the same config/state/CLI contract. Counts132/336000/369600 and qualification3024/model are deliberate. Shared-file sequence: backend changesTask3 precede imageTask4; qualificationTask5 precedes launcherTask6; Task7 consumesreviewed release; Task8–10 CPUlogic is fixturetested beforeactualanalysis. Fitting and FINAL evaluation remain ordered even if acquisition occurs in one rental.

Unavoidable runtime-specific facts (driver/UUID/imageafterbuild/livecapacity) are generated and verified by named tasks, not blank values to guess. No planned command exists merely because it is written here. This document completes planning only; next action is implementation of Tasks1–6 with separate implementer/reviewer, then separately authorized GPUqualification. No stage/commit/rental/inference was performed by creating this plan.
