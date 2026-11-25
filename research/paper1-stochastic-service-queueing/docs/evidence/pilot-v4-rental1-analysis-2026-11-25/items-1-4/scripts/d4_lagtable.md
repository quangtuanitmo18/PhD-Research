| run | split | rho | n | median lag ms | p90 | p99 | max | n>5ms | n>50ms | late_at_gate | min_gate_slack_s | origin->first planned (s) | CPU quota | nr_throttled delta | throttled_time delta (s) | cpu use / quota-time |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| external3b-OPEN-DEV-3B-RHO075-seed11 | TRAIN | 0.75 | 1100 | 0.037 | 0.171 | 3.660 | 9.7 | 5 | 0 | 0 | 0.190 | 0.121 | 27.2 | 0 | 0.000 | 0.027 (=0.7 cpu) |
| main7b-OPEN-DEV-LONG-RHO075-seed11 | TRAIN | 0.75 | 5500 | 0.036 | 0.155 | 3.406 | 9.0 | 26 | 0 | 0 | 0.095 | 2.559 | 27.2 | 0 | 0.000 | 0.019 (=0.5 cpu) |
| main7b-OPEN-DEV-LONG-RHO092-seed47 | SELECTION | 0.92 | 5500 | 0.040 | 0.396 | 4.699 | 92.0 | 51 | 2 | 0 | 0.023 | 0.391 | 27.2 | 0 | 0.000 | 0.026 (=0.7 cpu) |
| main7b-OPEN-DEV-NOSAMPLER-RHO092-seed47 | SELECTION | 0.92 | 1100 | 0.039 | 0.301 | 3.794 | 10.6 | 7 | 0 | 0 | 0.125 | 0.391 | 27.2 | 0 | 0.000 | 0.023 (=0.6 cpu) |
| main7b-OPEN-DEV-RHO040-seed11 | TRAIN | 0.4 | 220 | 0.032 | 0.072 | 326.108 | 517.0 | 4 | 4 | 4 | -0.517 | 0.256 | 27.2 | 0 | 0.000 | 0.014 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO040-seed47 | SELECTION | 0.4 | 220 | 0.032 | 0.057 | 3.000 | 4.1 | 0 | 0 | 0 | 0.124 | 0.522 | 27.2 | 0 | 0.000 | 0.014 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO075-seed11 | TRAIN | 0.75 | 220 | 0.037 | 0.119 | 2.997 | 7.1 | 2 | 0 | 0 | 0.220 | 0.073 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |
| main7b-OPEN-DEV-RHO075-seed47 | SELECTION | 0.75 | 220 | 0.036 | 0.188 | 4.054 | 6.7 | 1 | 0 | 0 | 0.192 | 0.073 | 27.2 | 0 | 0.000 | 0.016 (=0.4 cpu) |
| main7b-OPEN-DEV-RHO092-seed11 | TRAIN | 0.92 | 220 | 0.037 | 0.090 | 3.125 | 4.7 | 0 | 0 | 0 | 0.213 | 0.265 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |
| main7b-OPEN-DEV-RHO092-S-seed47 | SELECTION | 0.92 | 550 | 0.041 | 0.642 | 4.870 | 7.3 | 3 | 0 | 0 | 0.168 | 0.207 | 27.2 | 0 | 0.000 | 0.020 (=0.5 cpu) |
| main7b-PILOT-E6-BURST075-seed11 | TRAIN | 0.75 | 1100 | 0.035 | 0.111 | 2.439 | 35.6 | 5 | 0 | 0 | 0.117 | 0.025 | 27.2 | 0 | 0.000 | 0.017 (=0.5 cpu) |