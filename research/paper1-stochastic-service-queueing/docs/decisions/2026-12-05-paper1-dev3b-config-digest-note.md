# Paper 1 decision note (DRAFT): one freeze over capacity reports from two DEV campaigns (2026-12-05)

- **Status:** DRAFT, for the reviewer, then the researcher's signature. **Category B**: it changes a provenance and digest rule of the scenario freeze.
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
| Researcher | Nguyen Quang Tuan (quangtuanitmo18) | | |
