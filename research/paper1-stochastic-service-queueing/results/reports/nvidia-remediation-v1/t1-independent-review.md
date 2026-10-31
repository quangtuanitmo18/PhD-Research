# Task T1 Independent Review Report (Round 3 — Final)

- **Reviewer Role:** `Task T1 Independent Reviewer` (`research` subagent)
- **Reviewer Conversation ID:** `68b3ac23-253e-4afe-815c-21cce8c3e6ff`
- **Transcript Log:** `/Users/quangtuan/.gemini/antigravity/brain/68b3ac23-253e-4afe-815c-21cce8c3e6ff/.system_generated/logs/transcript.jsonl`
- **Review Timestamp (Round 3):** 2026-10-16T17:38:29Z
- **Verdict:** **Approved** (`64 passed` across T1 suites; `1899 passed` across full repository; all Round 1, Round 2, and Round 3 `[P1]`/`[P2]` defects resolved)

---

### Spec Compliance & Round 3 Verification

All requirements of Task **T1 ("Khóa schema, authorization và evidence chain")** (`docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md`, lines 99–123) and all three Round 2 `[P1]` blockers have been closed and verified in a strict read-only audit:

1. **`[P1 #1]` Closed — Mandatory `context.main_manifest` at both `ESTIMATED -> MAIN_READY` and `MAIN_READY -> COLLECTING` (`src/paper1/nvidia_campaign.py:89-168, 226-232`):**
   - Extracted `_verify_main_ready_context(context)` (`src/paper1/nvidia_campaign.py:89-168`), invoked on both `ESTIMATED -> MAIN_READY` and `MAIN_READY -> COLLECTING`.
   - Removed the `else:` fallback branch that previously accepted a bare 64-hex `context.manifest_sha256` when `context.main_manifest is None`. Now `if context.main_manifest is None:` unconditionally raises `ValueError("transition requires main_manifest payload (paper1-nvidia-main-manifest-v2)")`.
   - `_verify_main_ready_context` recomputes `verify_manifest_integrity(context.main_manifest, campaign_id=context.campaign_id, require_main_schema=True, expected_stage_scope="main")`, cross-checks `manifest_sha256`, `qualification_evidence_sha256`, `capacity_evidence_sha256`, `scenario_freeze_sha256`, and cross-report provenance (`source_sha256`, `config_sha256`, `runtime_sha256`, `raw_file_inventory`) against `context.qualification_report`, `context.capacity_reports`, and `context.scenario_freeze`, and verifies `context.approvals_payload` via `validate_approvals(...)`.
   - Covered by `test_p1_r3_1_advance_campaign_rejects_missing_main_manifest_at_main_ready` (`tests/test_nvidia_evidence.py:1070-1122`).

2. **`[P1 #2]` Closed — `CampaignRunner` and `collect` enforce `paper1-nvidia-main-manifest-v2`, stage-scoped authorizations, verified approvals, frozen `capacities_rps`, and `MAIN_READY` ledger state (`src/paper1/nvidia_campaign.py:435-619`, `src/paper1/nvidia_commands.py:94-180, 232-279`, `src/paper1/nvidia_evidence.py:146-195, 796-995`):**
   - `CampaignRunner.__init__` and `initialize_ledger` call `verify_manifest_integrity(self.verified_manifest, campaign_id=self.campaign_id, require_main_schema=True, expected_stage_scope="main")`, rejecting `paper1-nvidia-stage-manifest-v2` and recomputing canonical digests and cross-report provenance of the embedded `qualification_evidence`, `capacity_evidence["main7b"]`, `capacity_evidence["external3b"]`, and `scenario_freeze` payloads.
   - `CampaignRunner.__init__` enforces that `lambda_cap_by_model` matches `verified_manifest["scenario_freeze"]["capacities_rps"]` and requires verified human approvals (`verified_approvals` or `manifest/approvals.json`) validated via `validate_approvals(...)`.
   - `validate_authorization(..., expected_stage_scope=...)` and `verify_manifest_integrity(..., expected_stage_scope=...)` bind authorizations and stage manifests to `"qualify"`, `"estimate"`, or `"main"`. `_require_valid_manifest_authorization` in `src/paper1/nvidia_commands.py` enforces `stage_scope="qualify"` for `qualify`, `stage_scope="estimate"` for `estimate`, and `stage_scope="main"` (with `require_main_manifest=True` + `manifest/approvals.json`) for `collect`.
   - `CampaignRunner._validate_ledger_ready_for_main` rejects any on-disk ledger not in `{MAIN_READY, COLLECTING, PARTIAL}` (preventing pre-`MAIN_READY` ledgers such as `ESTIMATED` from being collected or auto-promoted).
   - Covered by `test_p1_r3_2_runner_and_collect_reject_stage_manifest_and_require_main_manifest_and_approvals` (`tests/test_nvidia_evidence.py:1125-1262`).

3. **`[P1 #3]` Closed — Corrupted replay registry (`.consumed-authorizations.json`) and `campaign-ledger.json` fail closed without overwriting files (`src/paper1/nvidia_evidence.py:198-360`):**
   - `_load_registry_entries(registry_path)` strictly distinguishes a missing file (`not registry_path.exists() and not registry_path.is_symlink()`) from a symlink, non-regular file, unreadable file, invalid JSON, non-list JSON, or entry failing schema validation (`campaign_id`, `authorization_sha256`, `execution_id`, `terminal`), raising `ValueError("corrupted authorization replay registry ...")`.
   - `record_authorization_usage` calls `_load_registry_entries(registry_path)` before writing, so any corrupted `.consumed-authorizations.json` raises `ValueError` immediately and preserves the corrupted file intact on disk.
   - `load_consumed_authorizations` propagates `_load_registry_entries` errors and fails closed with `ValueError("corrupted campaign ledger ...")` if any `*/manifest/campaign-ledger.json` is a symlink, non-regular file, invalid JSON, non-JSON-object, or has an invalid `campaign_id`.
   - Covered by `test_p1_r3_3_corrupted_replay_registry_or_ledger_fails_closed_and_preserves_file` (`tests/test_nvidia_evidence.py:1265-1315`).

---

### Summary of Previous Round 2 Fixes Preserved

- **`[P1 #1 (R2)]`** Mandatory upstream evidence on every transition in `advance_campaign()` (`test_p1_1_advance_campaign_rejects_missing_evidence_on_every_transition`).
- **`[P1 #2 (R2)]`** No `run_scope` auto-fill or self-compared `manifest_sha256` (`test_p1_2_runner_rejects_missing_run_scope_and_self_compared_manifest_hash`).
- **`[P1 #3 (R2)]`** Default wall-clock expiration and replay protection wired into callers (`test_p1_3_expired_authorization_and_post_completion_replay_are_rejected_by_default`).
- **`[P1 #4 (R2)]`** Cross-report provenance enforced in `build_main_manifest()` (`test_p1_4_build_main_manifest_rejects_empty_or_mismatched_upstream_provenance`).
- **`[P2 #5 (R2)]`** No cross-campaign legacy ledger fallback in `src/paper1/nvidia_commands.py` (`test_p2_5_status_and_verify_do_not_fall_back_to_other_campaign_ledger_at_root`).

---

### Issues (Critical / Important / Minor)

- **Critical (`[P0]` / `[P1]`):** None.
- **Important (`[P2]`):** None.
- **Minor (`[P3]`):** None.

---

### Assessment

**Approved** — Task T1 ("Khóa schema, authorization và evidence chain") satisfies all specification and security invariants with zero remaining blockers.
