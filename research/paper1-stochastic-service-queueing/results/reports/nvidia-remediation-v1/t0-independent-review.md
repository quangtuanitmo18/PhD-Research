# Task T0 Independent Review Report

- **Reviewer Role:** `Task T0 Independent Reviewer` (`research` subagent)
- **Reviewer Conversation ID:** `a07ec35d-9791-4daf-9286-98d58d60f3c2`
- **Transcript Log:** `/Users/quangtuan/.gemini/antigravity/brain/a07ec35d-9791-4daf-9286-98d58d60f3c2/.system_generated/logs/transcript.jsonl`
- **Review Timestamp:** 2026-10-16T11:50:56Z
- **Verdict:** **Approved** (for Gate `G0 SAFE_BLOCKED` scope)

---

### Spec Compliance

All requirements of Task **T0 ("Chặn pass giả và lưu baseline")** in `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` (lines 71–97) are satisfied:

1. **Baseline & Provenance Inventory (`docs/decisions/2026-10-16-nvidia-remediation-baseline.md`):**
   - Preserves the verbatim pre-remediation status claim from `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md` before marking the current gate `REVIEW_REJECTED_PENDING_REMEDIATION` (`G0 SAFE_BLOCKED`).
   - Records pre-T0 SHA-256 digests across 42 source, analysis, test, configuration, and packaging files; independent verification confirmed all 38 files untouched by T0 match their recorded SHA-256 digests byte-for-byte, and only the 4 T0-touched files (`README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`, `src/paper1/nvidia_commands.py`, `tests/test_nvidia_campaign.py`) changed.
   - Records all 8 protected historical evidence checkpoint SHA-256 digests (`configs/protocol-v1.toml`, `configs/wp2a-mac-pilot-v1.toml`, `configs/nvidia-campaign-v1.toml`, V10 derived timing/manifest, V10 diagnostic results/predictions, and `environment/nvidia/release-assets-v1/manifest.json`); all 8 remain unchanged on disk.
   - Documents tracked/untracked workspace scope and locked dependency versions from `uv.lock` plus the pinned upstream vLLM commit (`702f4814fe54fabff350d43cb753ae3e47c0c276`).

2. **Fail-Closed CLI Gate (`src/paper1/nvidia_commands.py`):**
   - Preserves `campaign_main(argv: Sequence[str] | None = None) -> int`.
   - `_require_valid_manifest_authorization` rejects missing/unreadable files, non-dict JSON, shell command keys (`shell_command`, `cmd`, or any key containing `"shell"`), invalid/non-lowercase-64-hex `manifest_sha256`, missing/blank or mismatched `run_scope` (when `expected_scope` is passed), and boolean, non-numeric, non-finite (`NaN`/`Inf`), or non-positive (`<= 0`) `max_seconds` and `max_usd`.
   - `_verify_release_digests` rejects `schema_version != "paper1-nvidia-release-v1"` (including `{"schema_version": "anything"}`) and missing/empty `file_digests`, and verifies on-disk SHA-256 digests for all listed files and `workload_assets` when present.
   - Unimplemented runtime subcommands (`prepare-assets`, `preflight`, `qualify`, `estimate`, `freeze`, `collect`) and `stop-owned` when `manifest/launcher.lock.json` exists all fail closed with exit code `2` and never emit fake pass receipts (`verified: true`, `preflight_ok: true`, `QUALIFIED`, `main_allowed: true`, `estimated: true`, `MAIN_READY`) or unlink an active launcher lock.

3. **Regression & Counterexample Tests (`tests/test_nvidia_campaign.py`):**
   - `test_qualify_rejects_bad_authorization` matches the T0 specification and verifies nonzero return and absence of `qualification.json`.
   - `test_t0_blocks_fake_pass_receipts_and_empty_release_manifest` covers `{"schema_version": "anything"}`, empty `file_digests`, fail-closed behavior of `qualify`, `estimate`, `preflight`, `collect`, and `freeze` (even when synthetic `preflight.json`/`qualification.json`/`estimate.json` exist), and preservation of active `manifest/launcher.lock.json` under `stop-owned`.
   - `test_pre_remediation_release_manifest_fails_closed_on_remediated_source` replaced the pre-T0 `test_checked_in_nvidia_release_manifest_passes_offline_check` in-place to verify that the pre-remediation `environment/nvidia/release.json` fails closed (`rc == 2`) once source files change.
   - All 13 tests in `tests/test_nvidia_campaign.py` and additional adversarial authorization probes pass; `git diff --check` is clean.

4. **Status Updates (`README.md`, `docs/plans/2026-10-13-paper1-nvidia-rental-implementation-plan.md`):**
   - Both documents update the NVIDIA rental release and offline analysis status to `REVIEW_REJECTED_PENDING_REMEDIATION` (Gate `G0 SAFE_BLOCKED`), cross-reference the remediation plan and baseline inventory, and preserve existing artifacts on disk for audit provenance.

### Issues (Critical / Important / Minor)
- **Critical:** None.
- **Important:** None for T0 scope.
- **Minor (Forward-looking to T1/T6, not blocking T0):**
  - `status` in `src/paper1/nvidia_commands.py` (lines 247–263) still creates `args.root` and writes `status-report.json`; as scheduled in Task T1 (plan line 109), `status` must become strictly read-only and scope campaign paths under `<root>/<campaign-id>`.
  - `_verify_release_digests` (line 150) joins `base_root / rel_path` without rejecting absolute paths or `..` traversal segments; Task T1/T6 release-manifest validation must enforce relative, non-traversing paths and full inventory coverage.

### Assessment
**Approved**
