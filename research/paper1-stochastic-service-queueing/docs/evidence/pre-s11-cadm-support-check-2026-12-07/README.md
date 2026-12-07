# F3 c_adm support check (PILOT_ONLY projection), 2026-12-07

Reviewer's first-priority check after the phase-1 audit (`../pre-s11-red-team-audit-2026-12-07/`, commit 678f9af).

- **Rule (WP5 F3, signed):** `max_supported_c_adm` = largest c such that every level 1..c has at least n_min = 100 completed NATURAL_EOS TRAIN rows, "computed from the rows actually used to fit the SELECTION-winning admission-online kernel".
- **Basis:** Pilot 2 main7b TRAIN rows (`scripts/c2/load_train.py` output of the audit, not committed: 3.5 MB), seed 11, 220 rows per OPEN-DEV run; LONG excluded (DEV has no LONG cell). Scaled to DEV TRAIN: OPEN-DEV RHO040/075/092 at 2 000 rows x seeds 11, 29 (`configs/nvidia-campaign-v4-dev.toml`). Each run's first request is counted once at c = 1 (empty system), not scaled: pilot RHO075, RHO092 and the 5 500-row LONG-075 run each have exactly one c = 1 row.
- **Result** (`cadm_projection.out`):
  - rows used by a `*_rho` kernel (OPEN-DEV only, DR-2 R4.4 point 1): c = 1 has about **24** rows (< 100), so `max_supported_c_adm = 0`. Every schedule admits requests into an empty system at c = 1, so G3's dry run goes out of support in every cell: **a `*_rho` winner cannot be simulated by Q1-state at any load**.
  - rows used by a non-rho kernel (CL-MIX1 + OPEN-DEV): K01/K02 supply c = 1, 2; every level 1..16 projects to >= 455 rows, so `max_supported_c_adm = 16`.
- **Uncertainty:** the 0.40 rate rests on one non-first c = 1 row in 219; the 95 % Clopper-Pearson upper bound (2.5 %) gives about 100 rows. The projection is low-central with an upper bound at the threshold.
- **Why it matters:** in the phase-1 pilot probe only `*_rho` / `*_rho_q` families passed mean preservation (audit §2, C1.1). If that holds on DEV, G3 fails and M3 is not simulated at all, regardless of G5.
- Not run: the closed-loop shares at K02/K08 (not in Pilot 2) are assumed 0.98-0.99; they do not affect the `*_rho` result.
