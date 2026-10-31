# Task T7 Offline Operator Workflow — Limitations & Gate Boundaries (`2026-10-25`)

- **Task Status:** `T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW`
- **Global Gate Status:** `G0 SAFE_BLOCKED` (`G2` pending)
- **Session / Review Round ID:** `t7-2026-10-25-r2`

## 1. Offline Verification Boundaries (No Live GPU / Docker / SSH / Provider Actions)

1. **Three-Layer Rehearsal Separation (`OFFLINE_FIXTURE` vs. Live Evidence):**
   - **Layer 1 (`SUBPROCESS_OFFLINE`):** Executes real subprocess invocations for `build-release.sh --verify-context-only`, `release-check --descriptor-only --offline`, `prepare-operator-inputs.py` (`stage` and `candidate-main`), `export`, and `verify-copy` across isolated sender/receiver directories.
   - **Layer 2 (`COMPONENT_REHEARSAL`):** Exercises the marked `OPERATOR_HANDOFF.md` command sequence (`O01`–`O13`) through the real CLI parser and `campaign_main(argv, runtime_hooks=...)`, keeping authorization, schema validation, canonical SHA-256 hashing, scenario/schedule freeze, tar archiving, and deep copy verification 100% real while injecting deterministic local fixtures only at hardware/transport/probe boundaries.
   - **Layer 3 (`REAL_LOOPBACK_TCP`):** Executes the accepted T5 loopback HTTP/SSE tests (`tests/test_warmup_clock_contract.py`) with `runtime_hooks=None` over actual `127.0.0.1` TCP sockets without in-memory fallback.
   - **Boundary:** Every Layer-2 rehearsal artifact carries `evidence_kind: "OFFLINE_FIXTURE"` and `transport_validation: "NOT_SSH_VALIDATED"`. None of these layers constitutes live NVIDIA A100-SXM4-80GB qualification (`GPU_QUALIFIED`), container build verification (`G2`), or live campaign approval (`MAIN_READY`).

2. **Pending Production Gates in `environment/nvidia/release.json`:**
   - `built_image_digest`: `PENDING_DOCKER_DAEMON_BUILD` (no live `docker buildx build` or registry push was executed).
   - `qualification_status`: `PENDING_GPU_QUALIFICATION` (no live GPU or vLLM 0.25.0 server was started).
   - `models.main7b.weight_file_digests` and `models.external3b.weight_file_digests`: `{}` (no multi-GB Hugging Face weight shards were downloaded; production verifier continues to fail closed on missing pinned weight digests when `require_full_weights=True`).

3. **Transport & Provider Termination Boundaries:**
   - Remote host transfer steps in `environment/nvidia/OPERATOR_HANDOFF.md` (`O03` for package copy/install to `/opt/paper1` and `O12` for `.tar`/`.SHA256SUMS` pull and local `verify-copy`) are grammar- and path-validated offline and rehearsed via local isolated sender-to-receiver directory copy (`NOT_SSH_VALIDATED`). Real SSH connectivity, remote filesystem permissions, and network throughput require a live operator host session.
   - `paper1ctl stop-owned` (`O11`) terminates only the harness-owned local process group verified via `launcher.lock.json` (`campaign_id`, `pid`, `pgid`, `start_identity`, `ownership_token`) and never invokes cloud provider billing or pod termination APIs (`provider_termination_performed: false`). Manual provider billing stop (`O13`) remains a human operator action after `O12` (`COPY_VERIFIED`).

4. **Integrity vs. Scientific Sufficiency Separation:**
   - `state: "COPY_VERIFIED"` in `paper1-nvidia-copy-receipt-v2` (which intentionally omits any mutable boolean `verified` field) certifies only that the transferred `<campaign_id>.tar` stream, external `SHA256SUMS`, archive-internal `manifest/export-inventory.json` (`paper1-nvidia-export-inventory-v1`), `manifest/campaign-ledger.json`, and `COMPLETE` run artifacts (`bundle.json`, `observations.json`, `warmup-evidence.json`, `drain-evidence.json`) are byte-complete and untampered relative to the exported campaign state (`COMPLETE`, `PARTIAL`, or `FAILED`).
   - It does **not** certify capture completeness for a `PARTIAL` or `FAILED` campaign (`source_campaign_state` is preserved distinctly alongside `completed_runs`, `partial_runs`, `failed_runs`, and `missing_runs`), nor does it certify `SCIENTIFIC_DATA_SUFFICIENT` (`G5`), which requires Tasks `T8`–`T12` and live measurement data.
