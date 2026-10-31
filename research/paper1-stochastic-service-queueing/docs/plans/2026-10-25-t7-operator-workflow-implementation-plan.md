# T7 Operator Workflow, Export and Copy Verification — Implementation Plan

> **For agentic workers:** Use `superpowers:subagent-driven-development` or
> `superpowers:executing-plans` when available. Execute T7.0–T7.6 in order, with
> RED → minimal implementation → GREEN at each step. A separate reviewer examines
> the final implementation. If skills are unavailable, follow the explicit process
> below; do not install plugins just to execute this plan. No Git commits/pushes.

**Goal:** Deliver an offline-tested operator workflow and an immutable, fully
verifiable campaign transfer, ready for external code review—not GPU rental.

**Architecture:** Keep `paper1ctl` as the existing thin CLI and reuse the current
campaign/evidence/runtime functions. Strengthen only export/copy verification,
add a narrow operator-input preparation script, and make the handoff commands
executable under a clearly isolated test harness. Do not create a new orchestration
framework or rewrite the accepted runtime.

**Tech stack:** Existing Python 3.12 harness, stdlib JSON/TOML/tar/hash/path APIs,
pytest/Ruff and uv lock. No new dependencies. Existing pinned vLLM 0.25.0 image
and model definitions remain unchanged.

**Spec:** [Master remediation plan, T7](2026-10-16-paper1-nvidia-review-remediation-plan.md),
[rental runbook](../specs/2026-10-13-paper1-nvidia-rental-runbook.md),
[T5 acceptance](../../results/reports/nvidia-remediation-v1/t5-final-acceptance-2026-10-23.md),
[T6 final offline review](../../results/reports/nvidia-remediation-v1/t6-round3-verification-2026-10-25.md).
This document expands T7 only; it does not amend scientific design or authorize live work.

**Status:** PLAN_READY_FOR_IMPLEMENTATION. Written 2026-10-25; no T7 implementation
or tests are claimed by this document.

## 1. Execution location and locked constraints

Work exclusively in this existing worktree; do not create another checkout:

```text
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing
```

- Preserve all unrelated tracked/untracked changes. No stage, commit, push, reset,
  rebase, broad cleanup, volume deletion, model download, Docker build/push,
  external SSH, paid GPU action, or provider API call.
- `G0 SAFE_BLOCKED`, G2 pending remain true after T7 offline completion.
- Do not reuse authorization from another task/manifest. This plan authorizes
  local implementation and bounded CPU tests, not production execution.
- Use existing `.venv`; if missing, report the dependency blocker rather than
  silently install packages. Loopback HTTP tests may need user-approved sandbox
  escalation. A skipped TCP test is BLOCKED, never a passing gate.
- Scientific settings remain: A100 SXM 80 GB, Qwen2.5-7B BF16 plus external 3B,
  TP1/PP1, context8192, maxseqs16, batchtokens8192, FCFS, chunked prefill ON,
  prefix cache OFF, async scheduling OFF. No unapproved hardware fallback.
- Preserve 132 runs, 369600 measurement attempts, 336000 target completions,
  seeds11/29/47; DEADLINE-CAL seed101 has 1100 measured attempts and at least
  1000 completions. No quota/threshold reductions or replacement retries.
- Do not inspect FINAL outcomes for scientific decisions. Export may stream/hash
  opaque sealed bytes and inspect administrative schema/identity, not synthesize
  metrics or use outcomes to select models.
- Preserve eight historical checkpoints listed in section 3 of
  `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`.
- Preserve T6 atomic materialization: absent destination, in-root default receipt,
  no-replace publication. Tokenizer-only is never execution-ready. Production
  weight digests remain empty/pending until separately verified—not filled from
  synthetic fixtures. Image-built is not GPU-qualified.
- Cost/time caps are explicit operator inputs, not values inferred from an old
  example or a helper's defaults. A checksum is an integrity binding, not a signature.
- Stage transitions/resume must preserve the existing cumulative budget ledger
  and authorization replay registry. A new stage input is not a budget reset.

Baseline release descriptor SHA-256 at planning time:
`8dd8fb73d296e2ec444d15292a2fede7f187d8db4eb8dc1f7701b68c21842106`.
Campaign contract SHA-256:
`8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21`.
If either differs before editing, inspect and document legitimate intervening work;
never overwrite it to restore these values. Refresh release hashes only after T7 edits.

## 2. Known starting point and file ownership

The current handoff is input to remediation, not a runnable source of truth:
it still uses `calibrate`, `run`, `--authorize-manifest`, stale contract hash,
`.tar.zst`, and unconditional volume deletion. The actual parser supports
`estimate`, `collect`, `--authorization`; current export uses `.tar`/`.SHA256SUMS`.
`--hf-cache` now exists and must not be removed merely because older plan text
warned against undocumented flags. `tests/test_nvidia_operator_workflow.py` does
not exist at planning time.

| File | Permitted T7 responsibility |
| --- | --- |
| `src/paper1/nvidia_campaign.py` | Export/copy functions and narrowly related helpers only |
| `src/paper1/nvidia_commands.py` | Export/copy JSON output and expected errors; operator glue only if demonstrated necessary |
| `environment/nvidia/prepare-operator-inputs.py` (new) | Offline stage/candidate input preparation; no model server/approval generator |
| `environment/nvidia/OPERATOR_HANDOFF.md` | Correct executable steps, prerequisites, failures and human actions |
| `environment/nvidia/session.env` | Non-secret absolute path configuration and validated identities |
| `src/paper1/nvidia_release.py` | Add new helper/handoff to required source inventory only |
| `environment/nvidia/release.json` | Regenerate after source/inventory edits; retain pending live gates |
| `tests/test_nvidia_operator_workflow.py` (new) | Command contract, transfer integrity, failures and rehearsal |
| `tests/operator_workflow_fixtures.py` (new) | Test-only temporary campaigns/transports/fixtures |
| `tests/test_nvidia_campaign.py` | Update export/copy expectations for the new explicit contract |
| `tests/test_nvidia_release_integration.py` | Prove helper/handoff survive staging and installation layout |
| `results/reports/nvidia-remediation-v1/t7-*` | Logs, verification, traceability and limitations |

Do not modify `nvidia_runtime.py`, `vllm_admission.py`, calibration algorithms,
evidence validators, accepted warm-up tests, protocol, model settings or analysis.
If a genuine blocker requires that scope, stop with a minimal reproduction and
request a scope decision. In `nvidia_campaign.py`, keep `CampaignRunner`, timing,
lock/budget, run-bundle schema and scientific state transitions unchanged. This
file's whole-file hash will necessarily change for export; verify the accepted
class/functions remain unchanged rather than claiming all five T5 file hashes
can stay identical. The other four protected T5 files must stay byte-identical.

## 3. Contracts to implement

### 3.1 Export and integrity—not scientific completeness

Preserve public Python signatures:

```python
export_campaign_archive(campaign_root: Path, export_dir: Path) -> tuple[Path, Path]
verify_campaign_copy(archive_path: Path, *, sums_path: Path | None,
                     receipt_out: Path) -> dict[str, Any]
```

Lock these semantics:

- `export_dir` is a **new absent leaf directory per export attempt**, even if empty
  directories previously worked. Its parent may exist. Stage archive and sums
  together in an owned sibling temporary directory, then publish the entire
  directory by the existing no-replace primitive. Do not leave a final `.tar`
  without sums on failure. Do not overwrite/reuse a previous export attempt.
- Retain `<campaign_id>.tar` and `<campaign_id>.SHA256SUMS`; no compression change.
- Export only stopped/quiescent campaign evidence. Refuse an active launcher or
  active owned process; use the existing ownership checks without signaling.
  Recheck ledger and inventoried source identity/hash before publication; if
  source changes during export, fail without publishing, and do not retry silently.
- Include campaign evidence beneath `raw`, `logs`, `manifest`, `qualification`,
  `sealed-final`, and `runs` (the latter includes mirrored/partial evidence).
  Root-level compatibility files `preflight.json`, `qualification.json`,
  `estimate.json`, `main.json` are included when present. No weights/cache/private
  keys, external referenced directories or arbitrary source-tree traversal.
- Reject symlink ancestors, symlink leaves, hard-linked source files, non-regular
  files, unsafe names and secret-key files; never silently omit required evidence.
  Do not redact source bytes while calling the archive an exact evidence copy.
  Keep source files/ledger unchanged.
- Add **archive-only** `manifest/export-inventory.json` with schema
  `paper1-nvidia-export-inventory-v1`, `campaign_id`,
  `source_ledger_sha256`, `source_campaign_state`, `files` mapping each exact
  relative member name to `{sha256, size_bytes}`. Exclude the inventory itself
  from its own map. Reject a source file at this reserved path, rather than
  overwriting it. Every other regular member, including logs and partial data,
  must appear exactly once; no self-hash cycle.
- Serialize the inventory from bytes actually packed, bind it to the archived
  ledger, and recheck the source snapshot before publishing. Stream raw file
  hashes in chunks; do not `read_bytes()` a multi-GB archive.
- For COMPLETE runs require `bundle.json`, `observations.json`,
  `warmup-evidence.json`, `drain-evidence.json` in canonical `raw/<run_id>` or
  `sealed-final/<run_id>` and the existing ledger→bundle SHA match. For partial,
  failed or not-started runs preserve available evidence/status and report absent
  artifacts honestly; do not invent successful bundles.
- Archive inventory proves exported content integrity, not that every planned
  run completed or every external dependency was exported. Preserve source state
  and separate run counters. Do not promote PARTIAL/FAILED to CAPTURE_COMPLETE.
- Verify without extraction: strict names, exact member set, size and SHA for all
  files, no duplicate names, no normalized aliases (`./`, `//`), `..`, absolute
  POSIX/Windows paths, backslashes, links, devices, FIFOs or sparse entries.
  Emit only regular-file members from this exporter; reject other member types.
- Parse ledger and inventory JSON strictly (objects, schema, required field
  types, duplicate-key rejection); validate campaign/run IDs and splits before
  using them in paths. Unsupported schemas fail clearly, not optimistic fallback.
- Sums must contain exactly the expected archive basename and valid SHA-256.
  Production `verify-copy` requires sums for success. Preserve optional Python
  argument for malformed-archive inspection tests, but no COPY_VERIFIED receipt
  without an external checksum binding. The trusted sender checksum must be
  retained separately; replacing both archive and its checksum is not prevented
  by hashes alone and must not be described as cryptographic authentication.
- Receipt schema: `paper1-nvidia-copy-receipt-v2`; fields `campaign_id`,
  `archive_name`, `archive_sha256`, `export_inventory_sha256`,
  `source_ledger_sha256`, `source_campaign_state`, `state="COPY_VERIFIED"`,
  `completed_runs`, `partial_runs`, `failed_runs`, `missing_runs`,
  `provider_termination_performed=false`. Counts are recomputed from verified
  ledger entries. No writable `verified` flag; no inference of scientific readiness.
- Write receipt outside archive and published export directory, to an absent
  no-symlink path with atomic no-replace publication. Malformed input leaves no
  receipt and does not change any source/archive bytes. Repeating to an occupied
  receipt path fails safely. Legacy archives without inventory are audit-readable
  but cannot receive a v2 success receipt; do not modify legacy evidence.

### 3.2 CLI results

Keep the current command names and parser flags. Do not add `run`/`calibrate`
aliases to make obsolete documentation pass. `export` and `verify-copy` print one
JSON object on success with exact output paths/state; expected errors produce
structured diagnostics and exit `2`, not a traceback or empty success. Catch
specific IO/tar/JSON/value/type errors at the CLI boundary; do not suppress
unexpected programming defects as success. `status` stays read-only.

Successful export stdout schema:

```json
{"schema_version":"paper1-nvidia-export-result-v1","campaign_id":"fixture-campaign","archive_path":"/tmp/fixture/export-001/fixture-campaign.tar","sums_path":"/tmp/fixture/export-001/fixture-campaign.SHA256SUMS","archive_sha256":"64-lowercase-hex-from-actual-archive"}
```

This is a shape illustration, not valid production evidence. Actual tests compare
computed bytes/hashes and returned absolute paths. `verify-copy` stdout is the
receipt object just verified/written; never derive success from stdout alone.

### 3.3 Operator inputs and authorization boundary

Create `environment/nvidia/prepare-operator-inputs.py` as a narrow script using
the installed harness, not a new `paper1ctl` orchestration command. It must have
`--help`, validate every path/input, and fail without partial publication.

Two modes only:

```text
stage --campaign ID --root PATH --scope qualify|estimate --release PATH
      --max-seconds NUMBER --max-usd NUMBER --output-dir NEW_PATH
candidate-main --campaign ID --root PATH --cost-approval PATH --output-dir NEW_PATH
```

`stage` reuses `build_stage_manifest(...)` from `nvidia_evidence.py`. Verify the
release and deserialize/validate the stored preflight report first. Bind
`source_sha256` to release `build_code_sha256`, `config_sha256` to release
`contract_sha256`, and `runtime_sha256` to the verified preflight report's
`evidence_sha256`. This last field fingerprints the accepted preflight evidence,
not the model weights or a caller-supplied string. Use these same bindings across
qualification/calibration and test that provenance drift fails. Output
`stage-manifest.json` and an unsigned `authorization.request.json` carrying the
exact candidate hash, campaign, explicit `stage_scope` and ceilings. It must not
set human approval text, run inference, call network, or advance campaign state.
Use `stage_scope=qualify` then `stage_scope=estimate`; the latter also requires
the verified qualification result. Never substitute workload-manifest SHA.

The runtime currently consumes `<campaign>/manifest/stage-manifest.json` for both
stages. Keep immutable per-stage candidate/authorization copies. In the handoff,
install the qualify copy before qualification. Before replacing that active file
with the estimate copy, validate the qualify result, preserve and rehash the old
file under its stage-specific history directory, ensure no active process, then
atomically replace **only this explicitly mutable active-stage file**. Do not
overwrite signed/approved per-stage copies or the replay registry. Test failure
before replacement leaves the old active file intact. This is operator input
management, not a redesign of T1 validators.

`candidate-main` reuses
`prepare_candidate_main_manifest(..., runtime_hooks=None, persist_schedules=False)`.
Supply explicit `max_seconds`, `max_usd`, and `operator_cost_approved`—never rely
on its defaults. Input cost-approval is a human-provided JSON record with
`campaign_id`, positive finite ceilings, `operator_cost_approved=true`, nonempty
`approved_by`; a separate cost-intent record is not a main-manifest approval.
Output `candidate-main.json`, `approvals.request.json` and
`main-authorization.request.json`; these are requests, not valid approvals.
Do not create `manifest/main-manifest.json`, `manifest/approvals.json`, or MAIN_READY.
The existing `freeze` recomputes and validates the exact candidate hash after the
human supplies `researcher_approval` and `supervisor_approval`. A changed candidate
requires renewed approval; never repair an approval hash automatically.

| Action | Hash binding | Human-controlled input |
| --- | --- | --- |
| Optional weights download | Actual release-descriptor SHA | Explicit prepare-assets authorization; not executed in T7 |
| `qualify --authorization` | Qualify stage-manifest canonical SHA | Campaign scope, qualify scope and explicit ceilings |
| `estimate --authorization` | Estimate stage-manifest canonical SHA | Separate estimate scope/authorization |
| `freeze --approvals` | Recomputed candidate main-manifest SHA | v2 approvals, cost consent, researcher/supervisor approvals |
| `collect --manifest` | Frozen main-manifest SHA | Main authorization or the exact accepted combined form |

Document the unusual current `collect --manifest` behavior: it passes through
`_require_valid_manifest_authorization(..., stage_scope="main")`; the frozen main
manifest and approvals must also exist at their canonical campaign paths. Test
the selected separate-authorization form rather than guessing from the flag name.
Do not pass the source release SHA as the stage/main manifest hash.

## 4. Work packages and RED/GREEN gates

### T7.0 — Preserve baseline and establish a reproducible test scope

**Files:** new worktree `.superpowers/sdd/2026-10-25-t7-operator-workflow/`
and project `results/reports/nvidia-remediation-v1/t7-baseline.md`.
**Consumes:** T5/T6 acceptance records and current dirty worktree.
**Produces:** `baseline-files/`, `baseline-sha256.json`, `baseline-status.txt`,
`test-commands.json` with command/cwd/exit code and honest existing failures.

- [ ] Read AGENTS.md, this plan, master T7, T6 Round3 report and affected source.
- [ ] Record Git status/HEAD; snapshot every file this plan allows editing before
  editing it. Include untracked files explicitly; Git diff alone is insufficient.
- [ ] Verify the eight protected checkpoints and T5 accepted hashes. Save the
  exact `CampaignRunner` source and existing non-transfer functions for comparison.
- [ ] Run baseline commands below; distinguish sandbox blocks from code failures.
  Do not fix unrelated baseline failures inside T7.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -p no:cacheprovider tests/test_nvidia_campaign.py tests/test_nvidia_release.py tests/test_nvidia_release_integration.py
.venv/bin/python -m paper1.nvidia_commands --help
```

**Gate:** baseline is recoverable; no scientific/source change yet. Agent can
continue without asking for approval again for ordinary in-scope CPU work.

### T7.1 — Atomic export with complete evidence inventory

**Files:** `nvidia_campaign.py`, new `tests/operator_workflow_fixtures.py`,
new `tests/test_nvidia_operator_workflow.py`, affected campaign tests.
**Consumes/produces:** unchanged export signature; new archive inventory contract
in section 3.1. Keep all test-only builders in the fixture file.

- [ ] Implement test fixture `make_campaign(root: Path, *, partial: bool=False)
  -> Path`: create a small campaign using existing `CampaignRunner`/fake backend
  patterns in `tests/test_nvidia_campaign.py`, real bundle serialization, literal
  request observations and a sealed fixture run. It must use a temporary fixture
  identity, never write production directories. Produce partial fixture through
  the real failure path, not by marking all runs complete by hand.
- [ ] Write RED tests for missing inventory, source changes during read, active
  launcher, existing empty/nonempty export destination, symlink ancestor/leaf,
  failure writing sums, and failure publishing the final directory.
- [ ] Verify each new test fails at the expected behavior, not missing imports.
- [ ] Implement export with owned sibling staging; add only small helpers in
  `nvidia_campaign.py` for safe inventory/stream hashing. Use existing no-follow
  and no-replace primitives; do not invent an unsafe fallback on unsupported OS.
- [ ] For complete and partial fixtures inspect all archive members against
  independently enumerated fixture files. Compare raw bytes and source hashes.
- [ ] Run GREEN; update only export-related old tests for absent leaf destination.

Representative mandatory test (fixture function defined above):

```python
def test_export_does_not_publish_half_pair(tmp_path, monkeypatch):
    campaign = make_campaign(tmp_path / "campaign")
    destination = tmp_path / "export-001"
    original = Path.write_text
    def fail_sums(path, *args, **kwargs):
        if path.name.endswith(".SHA256SUMS"):
            raise OSError("injected sums write failure")
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "write_text", fail_sums)
        with pytest.raises(OSError, match="injected"):
            export_campaign_archive(campaign, destination)
    assert not destination.exists()
    archive, sums = export_campaign_archive(campaign, destination)
    assert archive.is_file() and sums.is_file()
```

Inject at the actual chosen IO boundary if implementation uses binary file writes;
the test must prove the failure was reached, not merely register an unused mock.

Run: `.venv/bin/pytest -q tests/test_nvidia_operator_workflow.py -k export`.
**Gate:** exact full/partial evidence is exported atomically; source is unchanged.

### T7.2 — Verify every archive member and publish bound copy receipts

**Files:** transfer verifier in `nvidia_campaign.py`; export/verify-copy CLI branches
in `nvidia_commands.py`; same fixture/test files.
**Consumes:** T7.1 archive, separately retained sender checksum.
**Produces:** verified v2 receipt outside the immutable export, JSON stdout, exit0/2.

- [ ] Add fixture helper `rewrite_tar(source: Path, target: Path, *,
  remove: str | None=None, replace: dict[str, bytes] | None=None) -> Path` that
  rewrites real tar members and recomputes only the outer sums beside target.
  It must preserve the inner export inventory unchanged for tamper tests.
- [ ] RED: mutate an observation/log/partial artifact while leaving bundle intact
  and recompute outer sums; verification must reject on inner inventory mismatch.
- [ ] RED: removal/addition, duplicate member, traversal, backslash/drive path,
  symlink/hardlink/FIFO/device/sparse entry, truncated tar/JSON, invalid ledger
  root/state/run ID/split, wrong filename in sums, missing sums, occupied receipt,
  and changed source/archive between hash and read. Batch similar cases parametrically.
- [ ] Implement streaming member verification without extraction, exact member set,
  metadata type checks and ledger→bundle validation; write receipt only after all
  checks pass. Source state/counts remain independent from COPY_VERIFIED.
- [ ] Implement JSON result/error output in the two CLI branches, preserving
  parser compatibility and direct Python return types. Do not modify collect.
- [ ] GREEN: valid complete AND partial copies verify; partial retains its original
  state/counts; malformed cases have no success receipt and preserve old bytes.

```python
def test_copy_rejects_modified_observations_with_refreshed_outer_sum(tmp_path):
    campaign = make_campaign(tmp_path / "campaign")
    archive, _ = export_campaign_archive(campaign, tmp_path / "export-001")
    with tarfile.open(archive, "r") as stream:
        name = next(m.name for m in stream if m.name.endswith("/observations.json"))
    altered = rewrite_tar(archive, tmp_path / "altered.tar", replace={name: b"{}"})
    receipt = tmp_path / "receipts" / "copy.json"
    with pytest.raises(ValueError):
        verify_campaign_copy(altered, sums_path=altered.with_suffix(".SHA256SUMS"),
                             receipt_out=receipt)
    assert not receipt.exists()
```

Run: `.venv/bin/pytest -q tests/test_nvidia_operator_workflow.py tests/test_nvidia_campaign.py`.
**Gate:** no missing/modified/extra payload is hidden by a valid outer checksum;
re-running does not replace an existing export/receipt.

### T7.3 — Prepare inputs without fabricating approvals

**Files:** new `environment/nvidia/prepare-operator-inputs.py`; fixture/tests;
`nvidia_release.py` inventory only; regenerate `release.json` after edits.
**Interfaces:** exact two script modes and outputs in section 3.3, existing
`build_stage_manifest`, `prepare_candidate_main_manifest`, and validators.

- [ ] RED: script help/parser contract, absent/corrupt prerequisites, wrong campaign,
  invalid/nonfinite ceilings, existing output, source/runtime hash mismatch,
  changed candidate after approval, and missing human approval.
- [ ] Use verified on-disk preflight/qualification fields for stage identity.
  The helper emits candidates/requests only. It must not produce success evidence,
  valid human signatures, authorization replay entries or main readiness.
- [ ] Implement the explicitly controlled active-stage installation described in
  section 3.3 as documented Python shell snippets using validated files and the
  existing atomic primitives; test those same snippets. No generic shell executor.
- [ ] Candidate-main consumes explicit human cost intent and existing calibration
  evidence. Call the existing function with all budget/approval args explicit.
  Prove its recomputed manifest matches subsequent `freeze` for unchanged inputs.
- [ ] Include helper and handoff in `REQUIRED_RELEASE_SOURCE_FILES`; current
  staging copies inventory files and Docker already copies `environment/nvidia`.
  Do not add test fixture code to the production inventory/image.
- [ ] GREEN: helper survives staged package/installed layout; main approvals remain
  absent until provided externally. Fixture approvals are labeled in test provenance.

```python
def test_stage_request_is_not_a_human_main_approval(operator_fixture):
    # operator_fixture supplies temporary validated fixture reports and ceilings.
    result = operator_fixture.run_input_script("stage", scope="qualify")
    request = json.loads((result / "authorization.request.json").read_text())
    candidate = json.loads((result / "stage-manifest.json").read_text())
    assert request["manifest_sha256"] == candidate["manifest_sha256"]
    assert request["stage_scope"] == "qualify"
    assert "researcher_approval" not in request
    assert "supervisor_approval" not in request
    assert not (operator_fixture.campaign / "manifest/main-manifest.json").exists()
```

Implement `operator_fixture` in `tests/operator_workflow_fixtures.py` with temporary
paths, actual evidence serializers and a subprocess invocation of the script.
Do not monkeypatch script results or integrity validators.

Run: `.venv/bin/pytest -q tests/test_nvidia_operator_workflow.py -k 'input or approval or stage'`.
**Gate:** no hand-entered hash or automatically fabricated approval is needed to
prepare reviewable candidates; actual live approvals remain human checkpoints.

### T7.4 — Rewrite the handoff with tested command/environment contracts

**Files:** `OPERATOR_HANDOFF.md`, `session.env`, tests; generated `release.json`.
**Consumes:** current parser, T6 layout, script/export contracts above.
**Produces:** separately labeled offline checks, future live instructions,
failure branches, and manifest-bound operator checkpoints.

- [ ] RED: extract every runnable `bash` block marked `<!-- t7-step: ID -->`;
  parse real `paper1ctl` arguments; reject obsolete commands/options and unnamed
  steps. Define all environment variables, cwd and executable before use.
- [ ] Use `PAPER1_RELEASE_ROOT=/opt/paper1` on the image and an operator-selected
  extracted release root on local/transfer hosts. Store all derived paths absolute.
  Use the installed harness executable on image; never assume `.venv` exists there.
- [ ] Keep endpoint/key/port inputs explicit and non-secret; do not print private
  keys, tokens or full environments. Do not default unknown remote host to localhost.
  Recompute/check contract SHA against release; fail on caller-provided mismatch,
  never silently overwrite a conflicting environment variable.
- [ ] Write the step table below into the handoff with actual script commands,
  output paths, expected exit/state, and failure response for each step.
- [ ] Distinguish the serving image from upstream base image; preserve index vs
  Linux/amd64 digest identities. Do not set G2 by reusing upstream digest as built
  harness image digest. Document T6 live prerequisites as pending.
- [ ] Include model-root and workload-root as distinct paths. Current runtime
  config has overlapping `asset_root` consumers; use the explicit existing
  `prepared_assets_receipt` for model evidence and `workload_dir`/schedule paths
  for workload. Test the chosen config through actual consumers before publishing.
- [ ] Document exact runtime-config creation: model paths, URL mappings/ownership,
  event source/clock provenance, workload/skeleton inputs, and where the current
  collectors read them. Missing engine/server prerequisite is BLOCKED, not a
  fabricated `probe_outputs` dictionary in the live instructions.
- [ ] Remove volume deletion and automatic termination instructions. Normal closeout
  copies/verifies first; emergency budget/host failure may require human billing
  stop sooner, recorded as unverified recovery risk. Never advise unlimited spend
  merely because a copy failed. Harness only stops owned processes, not billing.
- [ ] GREEN: valid command blocks parse, hashes match, and directory/path expectations
  work from an isolated staged copy with no source-checkout fallback.

| ID | Location / command | Required evidence and exit behavior |
| --- | --- | --- |
| O01 | Local `release-check --descriptor-only --offline` | Source descriptor only; exit0 does not authorize live work |
| O02 | Local stage/transfer helper API | Fresh package path; verify isolated copy before transfer |
| O03 | Future host package copy/install + `cd` | Explicit human-authorized transport; verify destination bytes |
| O04 | Future host `prepare-assets` | Pinned full weights/digests; absent model destination; otherwise exit2 |
| O05 | Future host `release-check --receipt ... --require-full-weights --asset-root ...` | Real build receipt and full model evidence |
| O06 | Future host `preflight --release ... --campaign ... --root ...` | Real runtime/ownership/config; valid preflight report |
| O07 | Input helper stage qualify → human authorization → `qualify` | Correct stage/campaign hash and explicit budget |
| O08 | Input helper stage estimate → human authorization → `estimate` | Verified qualification; capacity/deadline/ETA outputs |
| O09 | Candidate helper → human approvals → `freeze --approvals ...` | Candidate hash unchanged; exact main manifest/schedules |
| O10 | `collect --manifest ... --release ...`, then `status`, `verify --measurement-only` | Main authorization + frozen main/approvals; do not treat PARTIAL as complete |
| O11 | `stop-owned`, `export --destination NEW_LEAF` | Stop only owned processes, preserve failure evidence, export quiescent state |
| O12 | Copy `.tar`/`.SHA256SUMS`, local `verify-copy` | Actual paths from exporter; independent receipt outside export |
| O13 | Human billing closeout | No provider API; no deletion of weights/volume/raw |

`verify --measurement-only` currently has narrower semantics than complete campaign
acceptance; document exactly what it proves rather than upgrading it in prose.

### T7.5 — Bounded, honest end-to-end rehearsal

**Files:** new operator fixtures/tests; report transcripts. No production fake mode.
**Consumes:** marked handoff blocks, parser, helper and transfer implementations.
**Produces:** separate command-contract, component-rehearsal and real loopback-TCP
transcripts; none is labeled GPU qualification.

- [ ] Create three layers, explicitly report them separately:
  1. Actual subprocess commands from the handoff for descriptor/staging/helper/
     export/copy/verify, in isolated sender/receiver directories.
  2. Orchestration rehearsal using the same parsed argv and
     `campaign_main(argv, runtime_hooks=...)`; inject only hardware/transport/probe
     boundaries with deterministic temporary fixtures. Validators, authorization,
     hashing, archive, manifest freeze and state logic stay real.
  3. Existing T5 real loopback HTTP/SSE tests with `runtime_hooks=None` where they
     already cover production dispatch. Do not claim layer2 executes every live
     shell command literally or validates a real Docker/GPU engine.
- [ ] Test provenance envelope includes `evidence_kind=OFFLINE_FIXTURE`, temporary
  fixture campaign ID, current source hash, input hashes and no-production-use note.
  Fixtures may have internally consistent mock hardware/weights, but never edit
  production release pins, fabricate real researcher/supervisor approvals, or
  copy fixture outputs into accepted production campaign evidence directories.
- [ ] Reuse T1/T5/T6 serializers/builders and tested local HTTP fixtures. Do not
  hard-code a passing qualification/state receipt, monkeypatch a verifier to True,
  alter production thresholds/counts, or add an environment variable that disables
  gates. Small fixture run plans must be explicitly test-only, not campaign edits.
- [ ] Exercise success through export→copy→COPY_VERIFIED plus failure cases:
  missing full weights, failed preflight/qualification, bad auth/hash, denied main
  approval, interrupted/budget-stopped collection, failed copy and tampered archive.
  Failure must preserve partial evidence and block later success-dependent steps.
- [ ] Assert no external network/provider operation: only approved loopback fixture
  endpoints. Use local temporary directory copy as fake transport, with before/after
  hashes and an explicit NOT_SSH_VALIDATED label. Do not SSH to a real machine.
- [ ] Capture argv/cwd, redacted stdout/stderr, exit code, before/after artifact
  hashes and expected-vs-observed result for every step. Mocked observations must
  be disclosed. Never print sealed outcomes into the report.

Representative transcript assertion:

```python
def test_partial_copy_is_integrity_verified_not_capture_complete(operator_fixture):
    result = operator_fixture.rehearse(partial=True)
    assert result.receipt["state"] == "COPY_VERIFIED"
    assert result.receipt["source_campaign_state"] == "PARTIAL"
    assert result.receipt["partial_runs"] > 0
    assert result.receipt["provider_termination_performed"] is False
    assert result.source_bytes_unchanged
```

`rehearse(partial: bool)` is a test-only method implemented in the fixture module;
return a small test dataclass containing `receipt` and `source_bytes_unchanged`,
computed by running the actual steps and comparing file bytes—not preset values.

Run: `.venv/bin/pytest -q -rs tests/test_nvidia_operator_workflow.py tests/test_warmup_clock_contract.py`.
**Gate:** all promised layers have actual passing evidence or explicit blockers.
If a full offline chain needs unavailable capability, stop/report the precise
boundary; do not silently substitute a hand-made pass or call T7 complete.

### T7.6 — Final regression and review handoff

**Files:** release metadata, master plan status, T7 reports/SDD artifacts.
**Produces:** `T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW` only after gates pass; never
READY_TO_RENT, MAIN_READY for a live campaign, or GPU_QUALIFIED.

- [ ] Regenerate release descriptor using `build_release_descriptor_payload` only
  after code/session/helper/handoff changes; ensure helper/handoff are inventoried.
  Preserve empty pending production weight digests and build/qualification statuses.
- [ ] Run the targeted and broad suites below, Ruff, shell syntax, whitespace,
  protected hashes, staged/installed layout verification and patch replay.
- [ ] Compare accepted T5 functions/class byte-for-byte against T7.0 snapshot.
  Explain intentional whole-file `nvidia_campaign.py` changes; no false 5/5 claim.
- [ ] Independent reviewer examines all T7 changes once. Group issues by pattern;
  fixes in one batch. Maximum three review/fix rounds across T7; R2/R3 review only
  fix deltas. If blockers remain after R3, stop and request an approach decision.
- [ ] Save `t7-implementation-report.md`, `t7-independent-review.md`,
  `t7-command-transcript.jsonl`, `t7-test-results.json`, and `t7-limitations.md` in
  `results/reports/nvidia-remediation-v1/`. Use one session/round identifier per entry.
- [ ] SDD folder contains before/after SHA tables, new-file inventory, complete T7
  diff plus fix-only diffs per review round. Reapply to baseline in a temporary
  directory and compare exact final hashes. Include untracked files explicitly.
- [ ] Update master plan T7 checkboxes/status only to what was verified. Preserve
  prior reports as history. Run `graphify update .` AST-only after code changes.
- [ ] Hand the user the paths, final verdict, commands/results, changed files and
  limitations. Do not automatically start T8, GPU rental, or send to another chat.

```sh
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_operator_workflow.py tests/test_nvidia_campaign.py tests/test_nvidia_release.py tests/test_nvidia_release_integration.py
PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -q -rs -p no:cacheprovider tests/test_nvidia_operator_workflow.py tests/test_nvidia_release.py tests/test_nvidia_release_integration.py tests/test_nvidia_campaign.py tests/test_nvidia_evidence.py tests/test_nvidia_qualification.py tests/test_nvidia_runtime.py tests/test_nvidia_contract.py tests/test_nvidia_calibration.py tests/test_vllm_admission.py tests/test_nvidia_workload.py tests/test_warmup_clock_contract.py tests/backends/test_openai_stream.py
.venv/bin/ruff check --no-cache src/paper1/nvidia_campaign.py src/paper1/nvidia_commands.py src/paper1/nvidia_release.py environment/nvidia/prepare-operator-inputs.py tests/test_nvidia_operator_workflow.py tests/operator_workflow_fixtures.py tests/test_nvidia_campaign.py tests/test_nvidia_release_integration.py
bash -n environment/nvidia/session.env environment/nvidia/build-release.sh environment/nvidia/entrypoint.sh
PYTHONDONTWRITEBYTECODE=1 bash environment/nvidia/build-release.sh --verify-context-only
git diff --check
graphify update .
```

No fixed test-count quota: report actual collected/passed/failed/skipped totals.
An assertion weakened or test deleted to force GREEN is not acceptance.

## 5. Completion checklist and stop conditions

- [ ] Every marked handoff command has a real parser test and named execution layer.
- [ ] User can identify inputs for each command without inventing a manifest/hash.
- [ ] New helper cannot fabricate approvals or start inference/provider actions.
- [ ] Complete and partial archives retain every inventoried evidence file.
- [ ] Refreshed outer checksum cannot hide changed/missing/extra inner payload.
- [ ] Malformed tar/JSON/path/receipt inputs fail without output mutation.
- [ ] Existing destinations and failed publication preserve user bytes; retry uses
  a fresh path or safely retries an unpublished path without manual deletion.
- [ ] COPY_VERIFIED is separate from capture completeness/scientific sufficiency.
- [ ] Session/contract/image identities agree with regenerated release metadata.
- [ ] Actual TCP tests pass with appropriate permission or are explicitly blocked.
- [ ] T5 behavior and eight historical checkpoints are preserved.
- [ ] Final reviewer evidence and replayable untracked-inclusive diff are present.
- [ ] Live gates/weights/Docker/GPU/provider actions remain pending and unperformed.

Stop for missing human authority, unanticipated need to change T1–T6 invariants,
unrelated conflicting edits, missing dependencies, or a third unresolved review
round. Continue all safe independent tasks before reporting the exact blocker.
Do not request approval after each ordinary green work package; the user intends
one end-to-end implementation handoff followed by external review.

## 6. Prompt to give Antigravity

```text
Implement the complete T7 plan at:
/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/research/paper1-stochastic-service-queueing/docs/plans/2026-10-25-t7-operator-workflow-implementation-plan.md

Work in the existing paper1-wp0-wp1 worktree. Read the plan and referenced T5/T6
acceptance records first. Complete T7.0–T7.6 sequentially with test-first fixes,
then an independent reviewer. Preserve all existing user work and historical data.
Do not stage/commit/push, download weights, build/push Docker, rent/run GPU,
SSH to a real host, call provider APIs, delete volumes, or start T8.
Do not weaken validators or convert fixture evidence into production readiness.
Keep G0 SAFE_BLOCKED and G2 pending. Save the baseline, actual test transcripts,
complete/fix-only diffs, independent review, and limitations at the plan's paths.
Maximum three review/fix rounds; later rounds review only their fix delta.
When done, report exact changed files, results and artifact paths so Codex can
perform the external review. Stop for genuine authority/scope blockers, not for
routine in-scope implementation decisions.
```
