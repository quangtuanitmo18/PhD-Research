# S11 planning probabilities with the record 1 TRAIN cells (2026-12-08)

Batch plan A8; Plan D Task 16 additions; record 2 of 2026-12-07 §1.6 (ruling part D); record 1 of 2026-12-07 §8 last bullet; reviewer ruling 2026-12-08. A **new** bundle: the signed planning bundle `docs/evidence/sample-size-planning-2026-12-04/` is read only and not modified (batch plan Q8).

PLANNING ONLY. Engineering/planning evidence from a synthetic world calibrated to pilot-2 numbers (PILOT_ONLY); not NVIDIA campaign evidence. No FINAL data were read; nothing frozen was fitted or tuned. No prompt text exists in any input.

## 1. Result

120 replications of the whole DEV design (4 parts × 30, replications 0–119):

| Probability | k / n | p | Wilson 95 % | Stop line 0.8 |
|---|---|---|---|---|
| P(at least one eligible kernel) | 120 / 120 | 1.00 | [0.969, 1.00] | above |
| P(all TSV gates, c support to 16), conservative | 120 / 120 | 1.00 | [0.969, 1.00] | above |
| P(all TSV gates, c support to 16), optimistic | 120 / 120 | 1.00 | [0.969, 1.00] | above |
| beside: P(3B support 16 on OPEN-DEV-3B TRAIN rows) | 120 / 120 | 1.00 | [0.969, 1.00] | — |

- Eligible kernels in every replication: `lognormal_rho` and `gamma_rho`, at step 1 (no Duan step needed). The base `lognormal`, `gamma` over-predict the SELECTION mean (ratio means 1.021, 1.017; CI upper ends up to 1.044 / 1.041) and both Weibull kernels under-predict it (0.962, 0.946); none of them was eligible in any replication.
- Support: `max_supported_c_adm` = 16 on both bases for 7B and 3B in every replication. The binding level is c = 1: minimum over replications 179 OPEN-DEV TRAIN rows at c = 1 for 7B, 262 for 3B (n_min 100).
- Since both eligible kernels are `*_rho`, the conservative and optimistic readings coincide here.

## 2. What is and is not modelled

Per replication, `analysis.rehearsal.s11_v4.planning_replication` simulates every run of `worlds_v4.WP_DEV_RUNS` in WP and applies production code:
- eligible kernel: `service_model.fit_service` (six kernels of `FAMILIES_V4`, `*_rho` on OPEN-DEV TRAIN, others on CL-MIX1 + OPEN-DEV TRAIN), `mean_preservation_check` on the 9 OPEN-DEV SELECTION runs, then `duan_mean_scale` / `apply_mean_scale` if needed. Equality with `select_service_family_v4` steps 1–2 is pinned by `tests/analysis/test_s11_v4.py::test_eligible_kernels_match_select_service_family_v4`. The CRPS ranking is not run (it picks the winner only).
- G3 support: `wp5_gates.g3_support` (F3, n_min 100) on the fit rows of a `*_rho` and of a non-rho kernel; conservative = support 16 on the rows of every eligible kernel, optimistic = on some eligible kernel's rows.
- Not modelled (also in `not_modelled` of the output): G1, G4, G7 (not world quantities); G2 PASS by construction (K = 16 ceiling, no other blocking, no preemption in WP); G3 dry run cannot leave support 16 = K; **G6 not simulated**; G5 not computed (diagnostic; the S11 world runs of Plan D Task 16 compute it); arrival rates use the world's true λ_cap (the two-replicate estimate's error is not modelled).
- Caveat: WP is the signed planning world; its service law is close to what the `*_rho` kernels can express, so these probabilities are statements about that world, not about the A100.

## 3. Design (cells)

`worlds_v4.WP_DEV_RUNS`, pinned against the configs by `tests/analysis/test_worlds_v4.py::test_wp_dev_runs_follow_the_record1_configs`: NATURAL_EOS TRAIN runs of `configs/nvidia-campaign-v4-dev.toml` (7B CL-MIX1 K01–K16, OPEN-DEV RHO020 2 × 1 000, RHO040/075/092 2 × 2 000) and `configs/nvidia-campaign-v4-dev-3b.toml` (3B CL-MIX1-3B K01–K16 incl. K12, OPEN-DEV-3B RHO020 2 × 1 500, RHO040/075/085 2 × 2 000), plus the 9 OPEN-DEV SELECTION runs (0.40/0.75/0.92 × seeds 47/61/79 × 2 000). Not simulated: E1 (S0 only) and CL-MIX1 SELECTION (not in the family selection). Closed loop: Exp(5 ms) think time (Plan D Task 13). The 3B world is the 7B world at the 3B λ_cap (record 1 §5a "signed, 3B" row).

## 4. Command (from the Paper 1 directory, worktree `feature/paper1-main-campaign-code` at `9281c0f`, Python 3.12 main venv)

```bash
B=docs/evidence/sample-size-planning-2026-12-08
for s in 0 30 60 90; do
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. .venv/bin/python -B -m analysis.rehearsal.s11_v4 planning \
    --repo-dir . --replications 30 --start $s --out $B/outputs/parts/planning-$s.json > $B/outputs/parts/planning-$s.log 2>&1 &
done; wait
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:. .venv/bin/python -B -m analysis.rehearsal.s11_v4 merge \
  $B/outputs/parts/planning-{0,30,60,90}.json --out $B/outputs/s11-planning-probabilities.json
```

Runtime ≈ 20 min per part (4 parts in parallel, ≈ 40 s per replication).

## 5. SHA-256

Inputs:
```
330696804a50fea8a544df330abd4580fd3d531bd3c58ecbe6a54e916a7d3930  docs/evidence/sample-size-planning-2026-12-04/outputs/world-cal-pilot2.json
c46fa4a40dac5343b8b41919539f618ea235f0b491ab5b8411388c6a57bb8a02  docs/evidence/sample-size-planning-2026-12-04/outputs/s11-planning-full.json  (tests only: WP's mu vs the signed world)
e18709891a55ed0ea4620bceba1c5aafb6661dc027448a9a30ac82872613cffa  configs/nvidia-campaign-v4-dev.toml  (tests only: cell list pin)
aab64b06eb520c306821fbdf2882dc87cbe47e97c60942e7c8609b81ceecc704  configs/nvidia-campaign-v4-dev-3b.toml  (tests only: cell list pin)
```
Scripts (copies of `analysis/rehearsal/` at `9281c0f`):
```
cea4705f7f25c648f23f2455ce9e3f3c401e14b8eb52a6799c4acb61227efd57  scripts/worlds_v4.py
eb2a8b59d0faaf5ef3bf698b4b085c3136d76fbb9c437a3b11c57f4205a670b8  scripts/s11_v4.py
```
Outputs:
```
49dd2961d5774447d1926133a041cf4161e146796c2c4f60826a4dfcdbdf216a  outputs/s11-planning-probabilities.json
bb338a2be5df596d662ff46e9dcc09dc7dd7e3dfe950b885f14166d8cff7a106  outputs/parts/planning-0.json
5962c0641a2c3da334e5b30358262efcd1000f7b6485a03a59d2f5da48b599a6  outputs/parts/planning-30.json
8b393536bf2492a85fdb2f7782fe66facdd9e3b7e41fab06b4cc5eeee16b35ff  outputs/parts/planning-60.json
567d2f0f4a2f129e563adf0be8e7cfdc1931c4b18567137a45f3b38a13a8e445  outputs/parts/planning-90.json
13ef8c542bd1d68b1d630ee142a7b9084561a99e383714bbb5a1543c6b15e557  outputs/parts/planning-0.log
9141ab9b39f77136e69846ab85d476a42d38ea56567e50a678845f3b8b045d77  outputs/parts/planning-30.log
92b8e881311304c0b7cc4be099a3e9b114a352298f235e8dc50469969535903f  outputs/parts/planning-60.log
26f29349791556dc6f2dfffc2a94c0a343a868baea285508245a6b09447f50eb  outputs/parts/planning-90.log
```

No cap, threshold or decision was changed on the basis of these numbers; they go to the controller.
