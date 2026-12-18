Table 4. External validation on 3B: error of p99(T) and of P(T ≤ d0) with 95 % per-run intervals and the verdict from all four quantities (synthetic rehearsal)

| ρ_nom | model | 3B parameters | e p99(T) | e P(T ≤ d0) | verdict (all four) | G5 (diagnostic), M3 rows |
|---|---|---|---|---|---|---|
| 0.40 | L1 | recalibrated (primary) | 1.78 [1.76; 1.8] | -0.103 [-0.114; -0.093] | FAIL |  |
| 0.40 | L1 | zero-shot | 1.77 [1.75; 1.8] | -0.103 [-0.114; -0.0928] | FAIL |  |
| 0.40 | M3-online | recalibrated (primary) | 0.0977 [0.0864; 0.109] | -0.0437 [-0.0517; -0.0357] | INCONCLUSIVE | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.40 | M3-online | zero-shot | 0.0839 [0.0728; 0.0951] | -0.0453 [-0.0532; -0.0374] | INCONCLUSIVE | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | L1 | recalibrated (primary) | 1.19 [1.06; 1.32] | 0.0948 [0.0736; 0.116] | FAIL |  |
| 0.85 | L1 | zero-shot | 1.22 [1.11; 1.34] | 0.0852 [0.0646; 0.106] | FAIL |  |
| 0.85 | M3-online | recalibrated (primary) | -0.137 [-0.181; -0.0925] | 0.0961 [0.0746; 0.118] | FAIL | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | M3-online | zero-shot | -0.114 [-0.157; -0.0716] | 0.0681 [0.0467; 0.0894] | INCONCLUSIVE | G5 not evaluated (3B has no SELECTION, DR-4) |

1. both 3B FINAL loads coincide with 3B TRAIN loads: 0.40, 0.85
