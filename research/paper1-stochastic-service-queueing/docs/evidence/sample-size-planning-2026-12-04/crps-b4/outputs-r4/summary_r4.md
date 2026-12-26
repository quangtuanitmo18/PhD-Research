### Item 1

| family | rows (top10 + random5) | max \|b4-brute\| | max \|current-brute\| | rows b4 closer | rows \|current-brute\| > current est | rows \|b4-brute\| > b4 est (r4) | max brute res_diff | sides with |
|---|---|---|---|---|---|---|---|---|
| token_linear | 15 | 1.3e-15 | 3.5e-13 | 15/15 | 0 | 0 (old est: 1) | 3e-15 | b4 |
| lognormal | 15 | 2.2e-15 | 3.5e-13 | 15/15 | 0 | 0 (old est: 4) | 2e-16 | b4 |
| weibull | 15 | 5.6e-16 | 3.7e-10 | 15/15 | 15 | 0 (old est: 2) | 1e-16 | b4 |
| gamma | 15 | 2.7e-15 | 5.6e-13 | 15/15 | 0 | 0 (old est: 0) | 3e-15 | b4 |

### Item 5

| family | k | rows | b4 s/row single (mean; max) | current s/row in pool of 8 (mean) | current failures | max \|b4-brute\| | max \|current-brute\| | rows \|b4-brute\| > b4 est | rows \|cur-brute\| > cur est | b4 est max | current est max | brute res_diff max |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| weibull | 1.2 | 20 | 0.056; 0.062 | 20.7 | 0 | 4.7e-15 | 6.2e-09 | 0 | 20 | 1.0e-14 | 5.8e-10 | 2e-16 |
| weibull | 2.0 | 20 | 0.059; 0.078 | 22.1 | 0 | 4.4e-15 | 6.3e-10 | 0 | 20 | 8.4e-15 | 8.1e-11 | 2e-16 |
| weibull | 4.0 | 20 | 0.060; 0.082 | 22.9 | 0 | 2.0e-15 | 4.5e-10 | 0 | 20 | 7.8e-15 | 4.1e-11 | 1e-16 |
| gamma | 1.2 | 20 | 0.212; 0.288 | 155.5 | 0 | 5.6e-15 | 6.4e-11 | 0 | 20 | 1.1e-10 | 5.9e-12 | 2e-16 |
| gamma | 2.0 | 20 | 0.181; 0.238 | 102.5 | 0 | 2.7e-15 | 7.9e-13 | 0 | 0 | 4.9e-11 | 1.7e-10 | 7e-16 |
| gamma | 4.0 | 20 | 0.157; 0.193 | 106.5 | 0 | 3.1e-15 | 1.6e-14 | 0 | 0 | 2.0e-11 | 4.0e-13 | 1e-16 |
