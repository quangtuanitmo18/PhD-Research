### a. Per-family timing (v4 contract, fitted shapes, M = 1024)

| family | shape (row 0) | b4 s/row single (n) | b4 failures / est > 1e-8 | current sel s/row in pool (n) | current final s/row in pool (n) | current failures sel/final | max \|b4 - current\| sel | current est max sel | speed-up sel (in-pool / b4) |
|---|---|---|---|---|---|---|---|---|---|
| token_linear | 0.15 | 0.019 (100) | 0 / 0 | 32.2 (16) | 34.6 (16) | 0/0 | 3.4e-13 | 2.9e-12 | 1688x |
| lognormal | 0.1177 | 0.019 (100) | 0 / 0 | 33.3 (16) | 34.2 (16) | 0/0 | 2.8e-13 | 3.4e-12 | 1740x |
| lognormal_q | 0.1176 | 0.019 (100) | 0 / 0 | 34.6 (16) | 35.7 (16) | 0/0 | 2.7e-13 | 3.4e-12 | 1805x |
| lognormal_rho | 0.1176 | 0.019 (100) | 0 / 0 | 34.8 (16) | 35.8 (16) | 0/0 | 2.8e-13 | 3.4e-12 | 1819x |
| lognormal_rho_q | 0.1175 | 0.019 (100) | 0 / 0 | 34.5 (16) | 35.1 (16) | 0/0 | 2.7e-13 | 3.4e-12 | 1792x |
| gamma | 72.18 | 0.113 (100) | 0 / 0 | 194.0 (16) | 200.8 (16) | 0/0 | 5.5e-13 | 3.4e-11 | 1723x |
| gamma_q | 72.38 | 0.108 (100) | 0 / 0 | 198.8 (16) | 196.9 (16) | 0/0 | 5.7e-13 | 3.4e-11 | 1844x |
| gamma_rho | 72.37 | 0.110 (100) | 0 / 0 | 183.9 (16) | 188.8 (16) | 0/0 | 5.7e-13 | 3.4e-11 | 1666x |
| gamma_rho_q | 72.43 | 0.107 (100) | 0 / 0 | 183.4 (16) | 190.3 (16) | 0/0 | 5.8e-13 | 3.4e-11 | 1708x |
| weibull | 8.297 | 0.054 (100) | 0 / 0 | 24.1 (16) | 24.7 (16) | 0/0 | 3.7e-10 | 3.0e-11 | 443x |
| weibull_q | 8.312 | 0.055 (100) | 0 / 0 | 24.5 (16) | 24.0 (16) | 0/0 | 3.7e-10 | 3.0e-11 | 446x |
| weibull_rho | 8.31 | 0.055 (100) | 0 / 0 | 26.2 (16) | 24.5 (16) | 0/0 | 3.7e-10 | 3.0e-11 | 479x |
| weibull_rho_q | 8.313 | 0.055 (100) | 0 / 0 | 25.4 (16) | 24.7 (16) | 0/0 | 3.7e-10 | 3.0e-11 | 463x |

### a(i). Freeze family selection, 10 000 SELECTION rows

| candidate set | sum of current s/row in pool | current wall, 8 workers | sum of b4 s/row | b4 wall, 1 process |
|---|---|---|---|---|
| 12 kernel candidates (DR-2 R4.3/R4.4) | 997.6 s | 997.6 × 10 000 / 8 / 3600 = **346 h** | 0.734 s | 0.734 × 10 000 / 3600 = **2.04 h** |
| 12 kernel candidates + token_linear | 1029.8 s | 1029.8 × 10 000 / 8 / 3600 = **358 h** | 0.753 s | 0.753 × 10 000 / 3600 = **2.09 h** |
| 4 base families (set of the old 91 h figure) | 283.7 s | 283.7 × 10 000 / 8 / 3600 = **98 h** | 0.205 s | 0.205 × 10 000 / 3600 = **0.57 h** |

### a(ii). FINAL scoring, 29 000 rows, winner + B0 (token_linear), for_selection=False

| winner | current s/row in pool (W + B0) | current wall, 8 workers | b4 s/row (W + B0) | b4 wall, 1 process |
|---|---|---|---|---|
| token_linear | 34.6 s | 34.6 × 29 000 / 8 / 3600 = **35 h** | 0.019 s | 0.019 × 29 000 / 3600 = **0.15 h** |
| lognormal | 68.8 s | 68.8 × 29 000 / 8 / 3600 = **69 h** | 0.038 s | 0.038 × 29 000 / 3600 = **0.31 h** |
| lognormal_q | 70.3 s | 70.3 × 29 000 / 8 / 3600 = **71 h** | 0.038 s | 0.038 × 29 000 / 3600 = **0.31 h** |
| lognormal_rho | 70.4 s | 70.4 × 29 000 / 8 / 3600 = **71 h** | 0.038 s | 0.038 × 29 000 / 3600 = **0.31 h** |
| lognormal_rho_q | 69.7 s | 69.7 × 29 000 / 8 / 3600 = **70 h** | 0.038 s | 0.038 × 29 000 / 3600 = **0.31 h** |
| gamma | 235.4 s | 235.4 × 29 000 / 8 / 3600 = **237 h** | 0.132 s | 0.132 × 29 000 / 3600 = **1.06 h** |
| gamma_q | 231.5 s | 231.5 × 29 000 / 8 / 3600 = **233 h** | 0.127 s | 0.127 × 29 000 / 3600 = **1.02 h** |
| gamma_rho | 223.4 s | 223.4 × 29 000 / 8 / 3600 = **225 h** | 0.129 s | 0.129 × 29 000 / 3600 = **1.04 h** |
| gamma_rho_q | 224.9 s | 224.9 × 29 000 / 8 / 3600 = **227 h** | 0.126 s | 0.126 × 29 000 / 3600 = **1.02 h** |
| weibull | 59.3 s | 59.3 × 29 000 / 8 / 3600 = **60 h** | 0.074 s | 0.074 × 29 000 / 3600 = **0.59 h** |
| weibull_q | 58.7 s | 58.7 × 29 000 / 8 / 3600 = **59 h** | 0.074 s | 0.074 × 29 000 / 3600 = **0.60 h** |
| weibull_rho | 59.1 s | 59.1 × 29 000 / 8 / 3600 = **60 h** | 0.074 s | 0.074 × 29 000 / 3600 = **0.59 h** |
| weibull_rho_q | 59.3 s | 59.3 × 29 000 / 8 / 3600 = **60 h** | 0.074 s | 0.074 × 29 000 / 3600 = **0.60 h** |

### b. Tiny shapes (v4 contract, forced shape)

| family | k | rows | b4 s/row (mean; max) | b4 raises / refines / est > 1e-8 | max \|b4-brute\| | rows \|b4-brute\| > b4 est | b4 est max | current s/row in pool | current raises | max \|cur-brute\| | rows \|cur-brute\| > cur est | brute res_diff max |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| gamma | 0.25 | 20 | 0.293; 0.613 | 0 / 0 / 0 | 8.2e-14 | 0 | 3.9e-10 | 175.0 | 0 | 4.3e-08 | 15 | 1e-14 |
| gamma | 0.4 | 20 | 0.256; 0.378 | 0 / 0 / 0 | 1.8e-14 | 0 | 9.1e-11 | 173.8 | 0 | 7.0e-09 | 20 | 6e-15 |
| gamma | 0.6 | 20 | 0.242; 0.364 | 0 / 0 / 0 | 2.9e-14 | 0 | 3.3e-11 | 175.5 | 0 | 1.5e-09 | 20 | 9e-16 |
| gamma | 0.8 | 20 | 0.225; 0.348 | 0 / 0 / 0 | 9.8e-15 | 0 | 1.8e-11 | 151.4 | 0 | 4.4e-10 | 20 | 1e-15 |
| gamma | 1 | 20 | 0.214; 0.254 | 0 / 0 / 0 | 4.9e-15 | 0 | 1.6e-10 | 81.9 | 0 | 1.6e-10 | 20 | 4e-16 |
| weibull | 0.6413 | 20 | 0.055; 0.056 | 0 / 0 / 0 | 1.7e-14 | 0 | 8.3e-14 | 20.8 | 0 | 4.7e-08 | 15 | 4e-15 |
| weibull | 0.8 | 20 | 0.057; 0.061 | 0 / 0 / 0 | 1.6e-14 | 0 | 3.3e-14 | 20.9 | 0 | 4.9e-08 | 20 | 1e-15 |
| weibull | 1 | 20 | 0.055; 0.056 | 0 / 0 / 0 | 3.0e-15 | 0 | 1.7e-14 | 22.9 | 0 | 9.0e-09 | 20 | 4e-16 |

Closed-form arbiter (two identical components):

| family | k | max \|current - closed\| | current est there | current raises | max \|b4 - closed\| | b4 est max | b4 raises |
|---|---|---|---|---|---|---|---|
| gamma | 0.25 | 7.1e-11 | 2.7e-09 | 0 | 1.0e-15 | 5.1e-12 | 0 |
| gamma | 0.4 | 1.9e-08 | 2.7e-09 | 0 | 8.8e-16 | 4.1e-13 | 0 |
| gamma | 0.6 | 4.8e-09 | 8.9e-10 | 0 | 1.1e-16 | 1.3e-13 | 0 |
| gamma | 0.8 | 1.5e-09 | 5.0e-10 | 0 | 2.0e-16 | 7.2e-14 | 0 |
| gamma | 1 | 5.9e-10 | 4.5e-10 | 0 | 6.3e-16 | 6.3e-13 | 0 |
| weibull | 0.6413 | 1.1e-10 | 5.5e-10 | 0 | 8.7e-17 | 4.1e-15 | 0 |
| weibull | 0.8 | 1.0e-09 | 2.1e-09 | 0 | 2.2e-16 | 3.7e-15 | 0 |
| weibull | 1 | 2.7e-08 | 3.2e-09 | 0 | 1.8e-16 | 3.6e-15 | 0 |

### d. Fallback counts (b4_r5; rule: b4 if covered and estimate <= 1e-8, else current)

| run | family | rows | not covered / raises | estimate > 1e-8 | fall back |
|---|---|---|---|---|---|
| v1_100rows | token_linear | 100 | 0 | 0 | **0** |
| v1_100rows | lognormal | 100 | 0 | 0 | **0** |
| v1_100rows | weibull | 100 | 0 | 0 | **0** |
| v1_100rows | gamma | 100 | 0 | 0 | **0** |
| v4_100rows | token_linear | 100 | 0 | 0 | **0** |
| v4_100rows | lognormal | 100 | 0 | 0 | **0** |
| v4_100rows | lognormal_q | 100 | 0 | 0 | **0** |
| v4_100rows | lognormal_rho | 100 | 0 | 0 | **0** |
| v4_100rows | lognormal_rho_q | 100 | 0 | 0 | **0** |
| v4_100rows | gamma | 100 | 0 | 0 | **0** |
| v4_100rows | gamma_q | 100 | 0 | 0 | **0** |
| v4_100rows | gamma_rho | 100 | 0 | 0 | **0** |
| v4_100rows | gamma_rho_q | 100 | 0 | 0 | **0** |
| v4_100rows | weibull | 100 | 0 | 0 | **0** |
| v4_100rows | weibull_q | 100 | 0 | 0 | **0** |
| v4_100rows | weibull_rho | 100 | 0 | 0 | **0** |
| v4_100rows | weibull_rho_q | 100 | 0 | 0 | **0** |
| small_r4 | weibull:1.2 | 20 | 0 | 0 | **0** |
| small_r4 | weibull:2.0 | 20 | 0 | 0 | **0** |
| small_r4 | weibull:4.0 | 20 | 0 | 0 | **0** |
| small_r4 | gamma:1.2 | 20 | 0 | 0 | **0** |
| small_r4 | gamma:2.0 | 20 | 0 | 0 | **0** |
| small_r4 | gamma:4.0 | 20 | 0 | 0 | **0** |
| small_r4_values_bitwise_equal_to_r4 | values bitwise equal to the r4 run: 120 of 120 | | | | |
| tiny_r5 | gamma:0.25 | 20 | 0 | 0 | **0** |
| tiny_r5 | gamma:0.4 | 20 | 0 | 0 | **0** |
| tiny_r5 | gamma:0.6 | 20 | 0 | 0 | **0** |
| tiny_r5 | gamma:0.8 | 20 | 0 | 0 | **0** |
| tiny_r5 | gamma:1 | 20 | 0 | 0 | **0** |
| tiny_r5 | weibull:0.6413 | 20 | 0 | 0 | **0** |
| tiny_r5 | weibull:0.8 | 20 | 0 | 0 | **0** |
| tiny_r5 | weibull:1 | 20 | 0 | 0 | **0** |
| edge_r5 | token_linear | 10 | 0 | 0 | **0** |
| edge_r5 | lognormal | 10 | 0 | 0 | **0** |
| edge_r5 | weibull | 10 | 0 | 0 | **0** |
| edge_r5 | gamma | 10 | 0 | 0 | **0** |
