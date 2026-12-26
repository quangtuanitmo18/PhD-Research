# Paper 1 decision note (DRAFT): one freeze over capacity reports from two DEV campaigns (2026-12-05)

- **Status:** **SIGNED** 2026-12-07 as **option A′ with the conditions of 2026-12-07** (§6; reviewer and researcher, §6.5). Option A of §2 is superseded by §5–§6. **Category B**: it changes a provenance and digest rule of the scenario freeze.
- **Found by:** the review of plan A1 batch 3 on branch `feature/paper1-main-campaign-code` (commit `e5e8930`). The finding is pre-existing and was not caused by that commit. It was confirmed by reading the code; nothing was run on real data.

## 1. The defect

**How each capacity report gets its config digest:**
- In campaign v4, 7B is calibrated by `nvidia-campaign-v4-dev` and 3B by `nvidia-campaign-v4-dev-3b`.
- `estimate` stamps each capacity report with the config digest of its own campaign:
  - `config_sha256` comes from the stage manifest's per-campaign `contract_sha256` (`src/paper1/nvidia_commands.py:3834`, `:4706`, `:4798`, `:4808`; `prepare-operator-inputs.py:473-501`);
  - the estimate stage requires the qualification config to equal that campaign's contract (`:489`).
- So `capacity-main7b.json` carries sha(`nvidia-campaign-v4-dev.toml`), and `capacity-external3b.json` carries sha(`nvidia-campaign-v4-dev-3b.toml`).

**Where the freeze refuses:** `freeze_rates_and_deadlines` refuses whenever the two reports differ in `source_sha256`, `config_sha256` or `runtime_sha256`:

```
conflicting {attr} between main7b and external3b capacity reports
```

(`src/paper1/nvidia_calibration.py:566-572`).

**Consequence:**
- Under the signed pod order (sample-size record §6A.1), the **DEV-3B scenario freeze** (step 3) holds a verbatim copy of the 7B report next to the 3B report, so it refuses.
- The **FINAL scenario freeze** holds both copies, so it refuses too.
- The A1 end-of-plan review confirmed the `config_sha256` conflict from the code (`prepare-operator-inputs.py:205-240` takes each campaign's own file digest). It also notes that `runtime_sha256` comes from each campaign's own stage manifest or preflight evidence (`src/paper1/nvidia_commands.py:3835-3838`), so it probably conflicts in the same loop. **The fix must cover all three attributes**: source, config and runtime.
- Inferred, not run: `build_main_manifest` provenance (`src/paper1/nvidia_evidence.py:972-980`) would also refuse a capacity report whose config is neither the FINAL digest nor an allowed one. `runtime_sha256` would also differ unless every campaign shares one preflight digest.

**Why the tests did not catch it:** the test fixtures seat both models in one directory under that directory's own digest. Plan A1 batch 3 had to build its DEV freezes from the FINAL directory's own files to get past this.

## 2. Options

| Option | Change | Category / cost |
|---|---|---|
| **A (recommended)** | The freeze accepts a different `config_sha256` (and `runtime_sha256`) per model when each equals the signed contract digest of the campaign that calibrated that model: 7B → v4-dev, 3B → v4-dev-3b, read from the release descriptor. The freeze record keeps both digests per model. `build_main_manifest` provenance accepts exactly those two for the FINAL capacity copies. `source_sha256` must still be equal, because it is the same release. | B. Pod code, then a new image. Small, and it keeps the signed campaign split. |
| B | Calibrate 3B inside `nvidia-campaign-v4-dev` (one config, one digest). | B. Changes the signed DR-4 campaign layout and the pod order. Larger. |
| C | Stamp capacity reports with a shared "calibration config" digest instead of the per-campaign contract digest. | B. Changes what the digest means for every campaign. Larger and riskier. |

## 3. What signing this note would allow

- Option A becomes a task in plan A1, before Task 6 and before the release cut. It touches `nvidia_calibration.py` (the freeze check), `nvidia_evidence.py` (provenance) and the freeze record.
- **A required test:** DEV and DEV-3B seated as separate fixture campaigns, each with its own contract digest; both capacity files copied verbatim into DEV-3B and then into FINAL. The DEV-3B freeze and the FINAL freeze must both pass, and a report carrying a third, unsigned digest must be refused.
- The same test proves C8 (the FINAL scenario freeze equals the DEV calibrations) on real-shaped inputs.

## 4. Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | | | |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | — | not signed here; superseded by the signature of §6.5 (option A′) |

## 5. Appended (2026-12-05): reviewer's conditions, and what condition 1 found — STOP AND REPORT

**Reviewer ruling (relayed by the researcher in chat, 2026-12-05):** option A accepted with three conditions to be written into this note before signature; "no further review unless condition 1 shows a weakened guarantee". Proposed sign-off words: "Config-digest note accepted, option A, with the three conditions of 2026-12-05."
1. State what each of `source_sha256`, `config_sha256`, `runtime_sha256` hashes; the fix must not weaken any same-release, same-image or same-host guarantee between a model's DEV calibration and its FINAL runs; campaign-independent parts of `runtime_sha256` must stay equal across both capacity reports and FINAL; if that cannot be shown, stop and report.
2. Exactly two allowed config digests, read from the release descriptor (7B ← v4-dev, 3B ← v4-dev-3b); the freeze record keeps both, per model.
3. Tests: swapped digests refused (both directions); a report from any other contract (e.g. pilot) refused; `source_sha256` mismatch still refused.

**Condition 1, answered from the code** (read-only research at `6dbb2a5`; "read" = seen in code, "inferred" = reasoned, not run on data; paths under `research/paper1-stochastic-service-queueing/`):

| Digest | What it hashes | Where |
|---|---|---|
| `source_sha256` | the release `build_code_sha256`: sha256 over sorted `relpath:digest` of all tracked files, which include all five v4 configs | `src/paper1/nvidia_release.py:765-769`, `:412-416`; taken in `environment/nvidia/prepare-operator-inputs.py:192-202` (read) |
| `config_sha256` | sha256 of the campaign's own contract TOML (v4 falls through to `file_digests["configs/<cid>.toml"]`, kept equal to `phase_campaigns_v4[cid].contract_sha256`) | `prepare-operator-inputs.py:205-248`; `nvidia_release.py:2930-2954`, `:3657-3668` (read) |
| `runtime_sha256` | `PreflightReport.evidence_sha256` = canonical hash of the whole preflight payload | `src/paper1/nvidia_evidence.py:604-663` (read) |

- **`runtime_sha256` mixes stable and per-capture parts.** Stable: `release_id`, `image_digest`, `gpu_uuid`, `gpu_name`, `gpu_total_memory_mib`, `mig_mode`, `driver_version`, `cuda_runtime_version`, `torch_version`, `vllm_version`, `harness_python_version`, `vllm_cli_help_sha256`, `effective_serving_config_sha256`, `observed_model_revisions`, `host_cpu` (and counts). Per capture or campaign-specific: `gpu_temperature_c`, `nvidia_smi_sha256` (includes the temperature), free disk, listening ports, foreign GPU pids, and `sanitized_log_sha256` (tail of the first log in `<campaign_dir>/logs`, `src/paper1/nvidia_qualification.py:1855-1891`). **So two campaigns on the same pod, image and release get different `runtime_sha256` by construction** (read, conclusion inferred).
- **Config half of option A: safe.** `source_sha256` equality pins both contract digests through one release; the campaign-independent `compute_shared_calibration_config_sha256` (`src/paper1/nvidia_contract.py:1736-1750`) is identical for v4-dev, v4-dev-3b, v4-final and v4-main (`9b6c4059260e4463…`, computed read-only); and C8 already binds each FINAL copy to the exact DEV report bytes through `capacity_evidence_sha256` (`nvidia_evidence.py:782-805`; `src/paper1/nvidia_commands.py:5908-6000`).
- **Runtime half of option A, as worded: cannot be shown safe.** `runtime_sha256` has no signed counterpart to equal, so "allow a different runtime digest per model" would drop the only runtime binding. **Condition 1 therefore triggers: stop and report.**

**Pre-existing gaps found on the way (not caused by option A):**
1. **Same host is not enforced anywhere today.** DR-4 R4.12's host-change check `host_identity_evidence` (`src/paper1/nvidia_calibration.py:442-468`) is never called (only named in a docstring, `nvidia_commands.py:5922`).
2. **The FINAL shared-calibration reuse check is in effect a no-op in v4.** `_verify_cli_shared_calibration_reuse` (`nvidia_commands.py:6886-7025`) looks for `source-calibration-fingerprint.json`, then `source-preflight-report.json`, then a hard-coded sibling `nvidia-campaign-v2-dev` (`:6938-6943`); with none present it compares FINAL's preflight with itself and passes (read; v4 consequence inferred). If a DEV preflight is supplied, it requires equal `runtime_sha256` (`nvidia_evidence.py:1047`) and fails by construction.
3. **A fourth refusal the note missed: `raw_file_inventory` key conflicts.** Both capacity reports carry their own campaign's `qualification/overhead-raw.jsonl`, `e0-*.json`, `state-*.json` with different digests, and the freeze (`nvidia_calibration.py:577-587`) and the candidate merge (`nvidia_commands.py:7170-7184`) refuse conflicting keys. This would still refuse after the three digests are fixed (inferred).
4. **`build_main_manifest` provenance** accepts config only in `{cfg, shared_cal, source_qual}` and runtime only by strict equality (`nvidia_evidence.py:966-981`, `:2171-2198`), and collect re-verifies the same (`:1952-2026`). The freeze record holds one value per digest (`nvidia_calibration.py:574-576`), so per-model digests change its payload and `freeze_sha256`.

**Proposed option A′ (for the reviewer; not signable yet):**
- **Config:** as option A, with conditions 2 and 3 (two allowed contract digests from `phase_campaigns_v4` of the release descriptor; both recorded per model; swapped/other-contract refused; source mismatch refused).
- **Runtime:** do not compare `runtime_sha256` across campaigns. Instead, the freeze and FINAL take verified copies of the DEV and DEV-3B `qualification/preflight-report.json` (each checked: its `evidence_sha256` equals that capacity report's `runtime_sha256`), and require the stable preflight fields listed above to be equal across both DEV preflights and the FINAL preflight. A `gpu_uuid`/host difference is allowed only with R4.12 host evidence (`host_identity_evidence`, which then gets called). No new report field; a new input file per DEV campaign, following the existing `source-preflight-report.json` convention.
- **`raw_file_inventory`:** namespace each capacity report's inventory by its source campaign (or key the merge per model), so equal keys from two campaigns do not collide.
- **Reuse check:** replace the hard-coded `nvidia-campaign-v2-dev` lookup with the v4 DEV/DEV-3B preflight copies above, so the check is no longer a no-op.
- This makes the same-release/same-image/same-host guarantee **stronger than today** (today only same release is enforced, transitively). It is a larger change than option A: freeze, `build_main_manifest`, collect re-verification and the reuse check, plus tests. It must land before the image.

**Sign-off:** not signable until the reviewer rules on A′.

## 6. Appended (2026-12-07): reviewer ruling on option A′, its conditions, and the condition-2 check

**Reviewer ruling (relayed by the researcher in chat, 2026-12-07):** stopping at condition 1 was right; **option A′ (§5) is accepted** with the conditions below written into this note, then the researcher signs. No further review unless condition 2 finds a field that differs by construction. Reviewer sign-off words: "Config-digest note accepted, option A′, with the conditions of 2026-12-07."

### 6.1 Conditions (binding on the implementation)

1. **Two field lists, closed.** The check compares the *stable* preflight fields of §6.2 and ignores the *per-capture* fields of §6.2. **A payload field in neither list makes the check refuse**, so a new field is compared by default.
2. **Checked before signature** that every stable field is equal across campaigns on one pod (§6.3). Fields that are model-specific are compared per model (DEV ↔ FINAL for 7B, DEV-3B ↔ FINAL for 3B); §6.3 found none.
3. **Same host:** `gpu_uuid` and `host_cpu` equal across DEV, DEV-3B and FINAL. A difference is accepted only with the R4.12 host evidence, and `host_identity_evidence` is then called (§6.4).
4. **The reuse check fails closed:** a missing DEV or DEV-3B preflight copy is a refusal; it never falls back to comparing FINAL with itself; the hard-coded `nvidia-campaign-v2-dev` lookup is removed.
5. **`raw_file_inventory` is namespaced per source campaign.**
6. **Tests:** DEV, DEV-3B and FINAL as three separate fixture campaigns with real-shaped preflights pass both freezes; a changed `image_digest`, `gpu_uuid`, `vllm_version` or serving config is refused; swapped config digests and a pilot contract are refused; a `source_sha256` mismatch is refused; a raw-inventory collision no longer refuses.
7. **End-to-end rehearsal before the rental**, with tiny run counts and three separate campaign directories: qualify/estimate → DEV-7B → DEV-3B → DEV export → pre-FINAL gate → FINAL scenario freeze and collect → S6 → export. Locally on the T3 fake engine first, then on the T9 CPU pod. Any refusal found there is reported before the image is used.

### 6.2 The two field lists (complete; from `preflight_report_payload`, `src/paper1/nvidia_evidence.py:604-648`, 28 keys)

- **Stable (compared):** `schema_version`, `captured_on_gpu_host`, `gpu_health_checked`, `release_id`, `image_digest`, `gpu_count`, `gpu_name`, `gpu_uuid`, `gpu_total_memory_mib`, `mig_mode`, `driver_version`, `cuda_runtime_version`, `torch_version`, `vllm_version`, `harness_python_version`, `vllm_cli_help_sha256`, `effective_serving_config_sha256`, `observed_model_revisions`, `vcpu_count`, `ram_total_gb`, `host_cpu` (all sub-keys).
- **Per-capture (not compared):** `workspace_free_disk_gb`, `listening_ports`, `listening_sockets`, `foreign_gpu_pids`, `gpu_temperature_c`, `nvidia_smi_sha256` (includes the temperature), `sanitized_log_sha256` (tail of `<campaign_dir>/logs`).
- **Completeness checked by running:** for all 27 preflight files under `~/paper1-results`, the payload rebuilt with the current code reproduces the recorded `evidence_sha256`, and no key falls outside the two lists.

**Rules the implementation must add (found in the check):**
- **`release_id` does not identify the release.** It is a constant string (`paper1-nvidia-release-v2-20261023`, `src/paper1/nvidia_release.py:3695`), equal across three different images. "Same release" is enforced by `source_sha256` (and "same image" by `image_digest`), not by `release_id`.
- **A missing `host_cpu` refuses.** Older captures (rental 1, stage-C attempt 3, T3, T9-2g/2h) lack it; every v4 main-campaign capture is made by the current code, which writes it.
- **Only payload fields count.** `serving_config_source`, `probe_status`, `probe_errors`, `base_image_digest`, `built_image_digest`, `container_image_identity_source` and the top-level `paper1_environment` (which includes `PAPER1_CAMPAIGN_DIR`) sit in `preflight-report.json` but outside the payload, so `evidence_sha256` does not cover them. They are not compared.

### 6.3 Condition 2: the check on existing preflights (read-only; scripts in Claude Code's scratchpad, not in this repo)

- **Result: no stable field differs by construction.** Within every group of captures that share `gpu_uuid`, image and host CPU, all stable fields are equal; only `listening_sockets` or `workspace_free_disk_gb` (per-capture) differ.
- **Limit, stated plainly:** no real GPU pod has preflights from two campaign directories. Pilot 2, rental 1 and stage-C attempt 3 each have one capture, copied into several folders with identical `evidence_sha256`. The closest two-directory test is the pilot-2 dry-run pair on the fake-GPU Mac host (`/workspace/campaigns/…` and `/workspace/campaigns-a4b/…`): all stable fields equal. On a fake host the hardware values are injected, so this shows that the code paths taking `campaign_dir` (image-identity receipt, REVISION files, planned serving config, `host_cpu`) do not change stable values. It does not show repeat real hardware probes agree. **Condition 7's rehearsal on the T9 pod is the first two-campaign test on one real host.**
- **Model-specific fields: none.** One preflight covers both models: `observed_model_revisions` holds both `main7b` and `external3b` and must equal the release's pair (`src/paper1/nvidia_qualification.py:1150-1160`, `:2561-2562`), so a DEV-3B pod must still hold both models. `effective_serving_config_sha256` is built from the planned main7b condition-C command in every campaign and drops `--model`, `--served-model-name`, `--port` and `--seed` (`nvidia_qualification.py:1717-1720`; `src/paper1/nvidia_runtime.py:3425-3432`, `:3562-3604`): main7b and external3b, two campaign directories and two seeds all give `9f854409…`. Each model's actual launch is still checked at collect (`nvidia_runtime.py:4452-4470`). **If a v4 config ever adds `extra_server_args`, this hash would differ by campaign**; none sets it today.
- **Across the three real pods:** driver, CUDA, torch, vLLM, Python, vCPU 27, RAM 232.83 GB, CLI help hash, serving hash and model revisions are all equal; only `gpu_uuid`, `image_digest` and `host_cpu` differ. So `gpu_uuid` and `host_cpu` are what identify the host.

### 6.4 Condition 3: what `host_identity_evidence` is

- It is a **per-model capacity check**, not a hardware check (`src/paper1/nvidia_calibration.py:438-468`): inputs `model_id`, the frozen DEV λ_cap and a new CAP-CAL λ_cap measured on the new host; `final_may_start` when the relative difference is ≤ 5 %; it reads no preflight field; it is called nowhere today.
- So under condition 3, a **host change** is defined as a difference in `gpu_uuid` or `host_cpu` between DEV, DEV-3B and FINAL, and it is accepted only with **two** such records (7B and 3B), each from a CAP-CAL run on the new host. The frozen DEV λ_cap still defines ρ_nom.

### 6.5 Sign-off

| Role | Name | Date | Words used |
|---|---|---|---|
| Reviewer | (reviewer) | 2026-12-07 | "Config-digest note accepted, option A′, with the conditions of 2026-12-07." (relayed by the researcher in chat, 2026-12-07) |
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | 2026-12-07 | "Sign digest note" (in chat, 2026-12-07, after the conditions of §6 were written in) |
