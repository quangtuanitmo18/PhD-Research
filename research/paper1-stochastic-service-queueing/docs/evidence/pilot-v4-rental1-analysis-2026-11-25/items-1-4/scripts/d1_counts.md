| model | split | stage set | mark (max_tokens) | n | n capped (actual==max) | n natural (actual<max) | finish=length | finish=stop | other/None | disagreements | actual>max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 64 (32) | 2021 | 1922 | 99 | 1920 | 101 | 0 | 2 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 256 (128) | 2025 | 1882 | 143 | 1882 | 143 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 1024 (256) | 1916 | 1727 | 189 | 1727 | 189 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | 4096 (512) | 1958 | 1720 | 238 | 1720 | 238 | 0 | 0 | 0 |
| main7b | TRAIN | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,PILOT-E6 | ALL marks | 7920 | 7251 | 669 | 7249 | 671 | 0 | 2 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 64 (32) | 2083 | 2020 | 63 | 2016 | 67 | 0 | 4 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 256 (128) | 2097 | 1993 | 104 | 1991 | 106 | 0 | 2 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 1024 (256) | 2021 | 1932 | 89 | 1932 | 89 | 0 | 0 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | 4096 (512) | 2049 | 1737 | 312 | 1736 | 313 | 0 | 1 | 0 |
| main7b | SELECTION | CL-MIX1,OPEN-DEV,OPEN-DEV-LONG,OPEN-DEV-NOSAMPLER | ALL marks | 8250 | 7682 | 568 | 7675 | 575 | 0 | 7 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 64 (32) | 266 | 255 | 11 | 255 | 11 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 256 (128) | 293 | 269 | 24 | 269 | 24 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 1024 (256) | 268 | 244 | 24 | 244 | 24 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | 4096 (512) | 273 | 233 | 40 | 233 | 40 | 0 | 0 | 0 |
| external3b | TRAIN | OPEN-DEV-3B | ALL marks | 1100 | 1001 | 99 | 1001 | 99 | 0 | 0 | 0 |
| main7b | TRAIN+SELECTION | all | ALL | 16170 | 14933 | 1237 | 14924 | 1246 | 0 | 9 | 0 |
| external3b | TRAIN+SELECTION | all | ALL | 1100 | 1001 | 99 | 1001 | 99 | 0 | 0 | 0 |
| both | both | all | ALL | 17270 | 15934 | 1336 | 15925 | 1345 | 0 | 9 | 0 |