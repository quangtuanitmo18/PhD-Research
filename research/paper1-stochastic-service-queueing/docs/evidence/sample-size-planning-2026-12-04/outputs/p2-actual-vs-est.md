| Run | Kind | Attempts | Estimate s (base) | Actual s | of which warmup s | Actual / estimate |
|---|---|---|---|---|---|---|
| main7b-E1-P04-FIXED_LENGTH-seed11 | sequential | 220 | 144 | 985 | 296 | 6.83 |
| main7b-OPEN-DEV-RHO092-NATURAL_EOS-seed11 | open loop | 220 | 225 | 276 | 98 | 1.23 |
| main7b-E1-P03-FIXED_LENGTH-seed11 | sequential | 220 | 144 | 468 | 145 | 3.24 |
| main7b-OPEN-DEV-LONG-RHO075-NATURAL_EOS-seed11 | open loop | 5500 | 4806 | 4852 | 96 | 1.01 |
| main7b-PILOT-E6-BURST075-NATURAL_EOS-seed11 | open loop | 1100 | 1032 | 1095 | 95 | 1.06 |
| main7b-CL-MIX1-K16-NATURAL_EOS-seed11 | closed_loop | 220 | 144 | 221 | 69 | 1.53 |
| main7b-E1-P05-FIXED_LENGTH-seed11 | sequential | 110 | 72 | 2532 | 1205 | 35.12 |
| main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11 | open loop | 220 | 399 | 521 | 167 | 1.30 |
| main7b-E1-P02-FIXED_LENGTH-seed11 | sequential | 220 | 144 | 120 | 37 | 0.83 |
| main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed11 | open loop | 220 | 254 | 311 | 109 | 1.23 |
| main7b-CL-MIX1-K04-NATURAL_EOS-seed11 | closed_loop | 220 | 144 | 640 | 199 | 4.44 |
| main7b-CL-MIX1-K01-NATURAL_EOS-seed11 | sequential | 220 | 144 | 2363 | 744 | 16.39 |
| external3b-CL-MIX1-3B-K04-NATURAL_EOS-seed11 | closed_loop | 220 | 91 | 456 | 118 | 5.02 |
| external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11 | open loop | 1100 | 651 | 660 | 60 | 1.01 |
| main7b-E1-P03-FIXED_LENGTH-seed47 | sequential | 220 | 144 | 552 | 145 | 3.83 |
| main7b-E1-P02-FIXED_LENGTH-seed47 | sequential | 220 | 144 | 120 | 37 | 0.83 |
| main7b-CL-MIX1-K04-NATURAL_EOS-seed47 | closed_loop | 220 | 144 | 647 | 200 | 4.48 |
| main7b-OPEN-DEV-RHO092-S-NATURAL_EOS-seed47 | open loop | 550 | 451 | 480 | 77 | 1.06 |
| main7b-CL-MIX1-K16-NATURAL_EOS-seed47 | closed_loop | 220 | 144 | 226 | 71 | 1.57 |
| main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed47 | open loop | 220 | 408 | 543 | 183 | 1.33 |
| main7b-E1-P05-FIXED_LENGTH-seed47 | sequential | 110 | 72 | 2545 | 1209 | 35.30 |
| main7b-E1-P04-FIXED_LENGTH-seed47 | sequential | 220 | 144 | 953 | 299 | 6.60 |
| main7b-OPEN-DEV-LONG-RHO092-NATURAL_EOS-seed47 | open loop | 5500 | 3983 | 4024 | 82 | 1.01 |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-NATURAL_EOS-seed47 | open loop | 1100 | 828 | 898 | 83 | 1.09 |
| main7b-CL-MIX1-K01-NATURAL_EOS-seed47 | sequential | 220 | 144 | 2507 | 762 | 17.38 |
| main7b-OPEN-DEV-RHO075-NATURAL_EOS-seed47 | open loop | 220 | 272 | 333 | 106 | 1.22 |

open loop: estimate 13309 actual 13993 warmup 1155 ratio 1.05
closed/sequential: estimate 1966 actual 15334 warmup 5538 ratio 7.80
all runs: estimate variable 15275; base = 1200 + variable = 16475; upper = 1200 + 1.5 x variable = 24112; actual sum of runs 29327 (first run counted from authorization start); warmup 6693
actual collect window 29 411 s / upper 24 112 s = 1.220; / base 16 475 s = 1.785
