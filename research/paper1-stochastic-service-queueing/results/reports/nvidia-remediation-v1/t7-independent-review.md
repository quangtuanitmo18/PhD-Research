# Independent Task T7 Code Review Report (`T7.0`–`T7.6`)

- **Reviewer Conversation ID:** `3d84923b-2772-4d53-92da-59c6ac7488d2` (`Task T7 Independent Reviewer`)
- **Date:** 2026-10-25
- **Session / Review Round ID:** `t7-2026-10-25-r2`
- **Final Verdict:** `Approved` (`T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW`)
- **Global Gate Status:** `G0 SAFE_BLOCKED` (`G2` pending)

---

## 1. Round 1 Full Audit & Round 2 Diff-Only Verification

| Subtask / Requirement | Round 1 Status | Round 2 Status | Evidence (`file:line`) |
| --- | --- | --- | --- |
| **T7.0 — Worktree Isolation, Baseline Freeze & Protected File Verification** | ⚠️ Partial (`P2-2`) | ✅ Pass | - Protected historical checkpoints (`8/8`) and untouched T5 files (`src/paper1/nvidia_runtime.py`, `tests/test_nvidia_runtime.py`, `tests/test_warmup_clock_contract.py`) verified byte-identical against `.superpowers/sdd/2026-10-25-t7-operator-workflow/baseline-sha256.json:10-67`.<br>- All `27/27` non-transfer AST nodes in `src/paper1/nvidia_campaign.py` (including `CampaignRunner`) verified byte-identical against `.superpowers/sdd/2026-10-25-t7-operator-workflow/campaign-non-transfer-baseline.json:1-31`.<br>- `results/reports/nvidia-remediation-v1/t7-baseline.md:5,46-48` aligned with `baseline-status.txt:1` (`HEAD: 1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`) and `baseline-sha256.json:65-66`. |
| **T7.1 & T7.2 — Archive Export & Non-Extracting Streaming Copy Verification (`nvidia_campaign.py`, `nvidia_commands.py`)** | ✅ Pass (`P3-2`) | ✅ Pass | - `export_campaign_archive` (`src/paper1/nvidia_campaign.py:1770-1875`) enforces absent-leaf-only `export_dir` (`1796-1797`), checks quiescence before and after packing (`_verify_campaign_quiescent_for_export` at `1530-1605`, called at `1804` and `1860`), packs `raw`, `logs`, `manifest`, `qualification`, `sealed-final`, `runs` + root JSONs (`1713-1767`), rejects symlinks/hardlinks (`st_nlink > 1` at `1625`)/non-regular files/weights/secrets (`1612-1677`), adds archive-only `manifest/export-inventory.json` (`paper1-nvidia-export-inventory-v1`), writes external `SHA256SUMS`, and atomically publishes via sibling staging and `_rename_no_replace` (`1806-1873`).<br>- `verify_campaign_copy` (`src/paper1/nvidia_campaign.py:1878-2088`) requires external `SHA256SUMS` (`1970-1993`), requires `receipt_out` outside `export_dir` (`1982-1985`), inspects tar stream without extraction (`1995-2050`), rejects duplicate JSON keys (`_loads_strict_json_object` at `1467-1474`), rejects non-regular/symlink/hardlink/device/FIFO/dir/sparse members and unsafe paths (`1477-1527`), verifies exact member set and `{sha256, size_bytes}` against `manifest/export-inventory.json` (`2009-2050`), cross-checks `manifest/campaign-ledger.json` and `COMPLETE` run artifacts (`1910-1967`, `2056-2068`), and writes `paper1-nvidia-copy-receipt-v2` with `state="COPY_VERIFIED"`, preserved `source_campaign_state`, `provider_termination_performed=False`, and no writable `verified` field (`2071-2088`).<br>- `paper1ctl verify-copy` (`src/paper1/nvidia_commands.py:3701-3704`) explicitly requires both `--sums` and `--receipt-out` at the CLI boundary. |
| **T7.3 — Narrow Stage-Manifest & Unsigned Request Helper (`prepare-operator-inputs.py`)** | ⚠️ Partial (`P2-3`) | ✅ Pass | - `environment/nvidia/prepare-operator-inputs.py:1-594` restricts CLI subcommands strictly to `stage` (`--stage {qualify,estimate}`) and `candidate-main`, verifies `release.json` via `verify_release_descriptor`, validates `PreflightReport` and `QualificationReport`, and emits only candidate manifests and unsigned `.request.json` files (`state="UNSIGNED_HUMAN_CHECKPOINT_REQUIRED"`, `human_approved=False`).<br>- `_require_campaign_quiescent` (`environment/nvidia/prepare-operator-inputs.py:185-210`, called at `242` and `318`) checks `.campaign.lock`, loads `manifest/campaign-ledger.json` if present, and invokes `_verify_campaign_quiescent_for_export` (blocking `launcher.lock.json`, `stop-in-progress.json`, active/live `owned-processes.json`, and `COLLECTING`/`unsafe_unconfirmed_stop` ledgers). |
| **T7.4 — Operator Runbook, Session Template & Release Descriptor (`OPERATOR_HANDOFF.md`, `session.env`, `nvidia_release.py`, `release.json`)** | ✅ Pass | ✅ Pass | - `environment/nvidia/OPERATOR_HANDOFF.md:1-340` defines marked steps `O01`–`O13` and manual recovery appendix.<br>- `environment/nvidia/session.env:1-101` validates absolute `PAPER1_RELEASE_ROOT`, fails closed on mismatched contract/workload SHA-256, rejects `localhost`/`127.0.0.1` SSH targets, separates `PAPER1_MODEL_ASSET_ROOT` from `PAPER1_WORKLOAD_ASSET_ROOT`, and keeps `PENDING_DOCKER_DAEMON_BUILD` / `PENDING_GPU_QUALIFICATION` explicit.<br>- `environment/nvidia/release.json` (`release_descriptor_sha256: f363753dfd65dc91d3ec1d625f8339dcfbec0f734df95da8bcc8d83dae902549`, `build_code_sha256: 33b8b89e8f011dcef6c0c1bd82ff98de3f898233a20ce021f88093f20db65b43`) inventories all `75` source/control files and preserves empty production `weight_file_digests`. |
| **T7.5 — Three-Layer Offline Rehearsal & Adversarial Test Matrix (`test_nvidia_operator_workflow.py`, `operator_workflow_fixtures.py`)** | ✅ Pass | ✅ Pass | - `tests/test_nvidia_operator_workflow.py` (`36 passed`), targeted T7 suite (`94 passed`), and broad T0–T7 regression suite (`309 passed`) pass with `0` failures and `0` skips and lint cleanly under `ruff check --no-cache`. |
| **T7.6 — Limitations Report, Verification Transcript, Integrity Audit & SDD Artifacts** | ❌ Incomplete (`P2-1`, `P2-2`, `P3-1`) | ✅ Pass | - `t7-baseline.md`, `t7-implementation-report.md`, `t7-independent-review.md`, `t7-command-transcript.jsonl`, `t7-test-results.json`, and `t7-limitations.md` are present and verified under `results/reports/nvidia-remediation-v1/`.<br>- `task-t7-operator-workflow.diff` and `task-t7-r1-to-r2.diff` replay cleanly with `--whitespace=error` and match `final-sha256.json` 100%.<br>- Zero untracked `__pycache__` directories exist outside `.venv/`. |

---

## 2. Round 1 Findings & Round 2 Resolution Log

1. **`[P2-1]` Missing T7.6 Verification Artifacts & SDD Progress Update:**
   - **Resolution (`t7-2026-10-25-r2`):** Created `t7-implementation-report.md`, `t7-command-transcript.jsonl` (`52` JSONL records), `t7-test-results.json`, and `t7-independent-review.md`, and updated `.superpowers/sdd/2026-10-25-t7-operator-workflow/progress.md` through `T7.6`.
2. **`[P2-2]` Contract Wording in `t7-limitations.md` and `HEAD`/Digest Alignment in `t7-baseline.md`:**
   - **Resolution (`t7-2026-10-25-r2`):** Updated `t7-limitations.md` to reference `O03`/`O12`, `manifest/export-inventory.json` (`paper1-nvidia-export-inventory-v1`), `manifest/campaign-ledger.json`, and `state: "COPY_VERIFIED"` (noting that `paper1-nvidia-copy-receipt-v2` omits any mutable boolean `verified` field), and aligned `t7-baseline.md` with `baseline-status.txt` and `baseline-sha256.json`.
3. **`[P2-3]` Active-Process Quiescence Check in `install_active_stage_manifest`:**
   - **Resolution (`t7-2026-10-25-r2`):** Added `_require_campaign_quiescent` in `environment/nvidia/prepare-operator-inputs.py:185-210` (called before validation at line `242` and before atomic replacement at line `318`) and added regression assertions in `tests/test_nvidia_operator_workflow.py:671-730` covering `launcher.lock.json`, `.campaign.lock`, `stop-in-progress.json`, active `owned-processes.json`, and `COLLECTING` `campaign-ledger.json`.
4. **`[P3-1]` Untracked `__pycache__` Directories:**
   - **Resolution (`t7-2026-10-25-r2`):** Removed all untracked `__pycache__` directories outside `.venv/` and verified clean `git status --porcelain=v1 -uall`.
5. **`[P3-2]` Explicit `--receipt-out` Requirement on `paper1ctl verify-copy`:**
   - **Resolution (`t7-2026-10-25-r2`):** Required `--receipt-out` explicitly at `src/paper1/nvidia_commands.py:3703-3704`.

---

## 3. Final Assessment

- **Critical (`P1`):** `0`
- **Important (`P2`):** `0`
- **Minor (`P3`):** `0`
- **Verdict:** **`Approved`** (`T7_OFFLINE_READY_FOR_EXTERNAL_REVIEW`; `G0 SAFE_BLOCKED` and `G2` pending preserved).
