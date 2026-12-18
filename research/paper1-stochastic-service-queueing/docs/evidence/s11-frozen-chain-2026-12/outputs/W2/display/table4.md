Table 4. External validation on 3B: error of p99(T) and of P(T ≤ d0) with 95 % per-run intervals and the verdict from all four quantities (synthetic rehearsal)

| ρ_nom | model | 3B parameters | e p99(T) | e P(T ≤ d0) | verdict (all four) | G5 (diagnostic), M3 rows |
|---|---|---|---|---|---|---|
| 0.40 | L1 | recalibrated (primary) | 0.0952 [0.0665; 0.124] | 0.021 [0.0165; 0.0255] | PASS |  |
| 0.40 | L1 | zero-shot | 0.0865 [0.0591; 0.114] | 0.0222 [0.0175; 0.0269] | PASS |  |
| 0.40 | M3-online | recalibrated (primary) | -0.0191 [-0.0522; 0.014] | 0.00374 [0.000896; 0.00658] | PASS | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.40 | M3-online | zero-shot | -0.0231 [-0.0562; 0.00997] | 0.00505 [0.00215; 0.00795] | PASS | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | L1 | recalibrated (primary) | 0.0578 [-0.0223; 0.138] | 0.0302 [0.00738; 0.0531] | INCONCLUSIVE |  |
| 0.85 | L1 | zero-shot | 0.0639 [-0.0133; 0.141] | 0.0273 [0.00445; 0.0501] | INCONCLUSIVE |  |
| 0.85 | M3-online | recalibrated (primary) | -0.0532 [-0.106; -0.000132] | 0.0278 [0.0126; 0.043] | INCONCLUSIVE | G5 not evaluated (3B has no SELECTION, DR-4) |
| 0.85 | M3-online | zero-shot | -0.0566 [-0.109; -0.00401] | 0.0292 [0.0139; 0.0444] | INCONCLUSIVE | G5 not evaluated (3B has no SELECTION, DR-4) |

1. both 3B FINAL loads coincide with 3B TRAIN loads: 0.40, 0.85
