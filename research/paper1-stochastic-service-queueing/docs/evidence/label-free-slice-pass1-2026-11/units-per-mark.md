# Real label-free slice (pass 1, 2026-11-16): prompts and partition units per MIX1 cell

Source: `coverage-report.json` of the slice drawn from the engine lengths (this bundle), field
`effective_n`. Counts only. A partition unit is the unit of the split assignment (near-duplicate
cluster / user group); prompts of one unit are not independent draws.

| L bin | Split | Prompts | Partition units | Largest unit's share of the cell |
|---|---|---|---|---|
| 64 | TRAIN | 7309 | 2747 | 0.057 |
| 64 | SELECTION | 6901 | 2786 | 0.028 |
| 64 | FINAL | 6915 | 2785 | 0.022 |
| 256 | TRAIN | 2158 | 867 | 0.045 |
| 256 | SELECTION | 2256 | 843 | 0.055 |
| 256 | FINAL | 2233 | 838 | 0.117 |
| 1024 | TRAIN | 1086 | 427 | 0.080 |
| 1024 | SELECTION | 1239 | 416 | 0.152 |
| 1024 | FINAL | 1179 | 428 | 0.157 |
| 4096 | TRAIN | 258 | 114 | 0.085 |
| 4096 | SELECTION | 283 | 123 | 0.127 |
| 4096 | FINAL | 292 | 123 | 0.072 |

For the paper's limitations (DR-3 R3.12): mark 4096 is thin in units as well as in prompts —
FINAL 292 prompts from 123 partition units, TRAIN 258 prompts from 114 units, SELECTION 283 from 123.
The R3.12 gate (at least 200 TRAIN prompts per mark) is met with 258; it counts prompts, not units.
No cell is over the effective-n trigger (largest unit share above 0.25).
