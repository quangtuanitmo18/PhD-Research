Table 4. External validation on 3B: error of p99(T) and of P(T ≤ d0) with 95 % per-run intervals and the verdict from all four quantities (synthetic rehearsal)

| ρ_nom | model | 3B parameters | e p99(T) | e P(T ≤ d0) | verdict (all four) | G5 (diagnostic), M3 rows |
|---|---|---|---|---|---|---|
| 0.40 | L1 | recalibrated (primary) | 0.438 [0.412; 0.464] | 0.0552 [0.0441; 0.0664] | FAIL |  |
| 0.40 | L1 | zero-shot | 0.45 [0.422; 0.477] | 0.0534 [0.0421; 0.0648] | FAIL |  |
| 0.40 | M3-online | recalibrated (primary) | 0.123 [0.107; 0.139] | 0.0162 [0.00664; 0.0259] | PASS | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.40 | M3-online | zero-shot | 0.117 [0.1; 0.135] | 0.015 [0.00528; 0.0248] | PASS | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | L1 | recalibrated (primary) | 0.336 [0.228; 0.444] | 0.0139 [-0.00642; 0.0342] | FAIL |  |
| 0.85 | L1 | zero-shot | 0.291 [0.189; 0.392] | 0.03 [0.0149; 0.0451] | INCONCLUSIVE |  |
| 0.85 | M3-online | recalibrated (primary) | -0.0612 [-0.114; -0.00802] | 0.0213 [0.0159; 0.0268] | FAIL | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | M3-online | zero-shot | -0.0683 [-0.121; -0.0155] | 0.021 [0.0155; 0.0265] | FAIL | G5 not evaluated (3B has no SELECTION, DR-4) |

1. both 3B FINAL loads coincide with 3B TRAIN loads: 0.40, 0.85
