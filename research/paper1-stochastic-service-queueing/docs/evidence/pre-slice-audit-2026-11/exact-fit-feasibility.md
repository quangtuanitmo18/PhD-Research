# Exact-fit feasibility (read-only run, 2026-11-12)

Verdict: all (L, split) blocks feasible; every block reaches needed + reserve (71 for TRAIN/SELECTION/FINAL, 13 for WARMUP). No cap on sources was applied. Total wall time of the full run: 105 s (1:45).

Split sizes (P1A, 92,060 prompts in pool; split via balanced_assign over partition units, same as draw_slice): TRAIN 27,566; SELECTION 27,565; FINAL 27,667; WARMUP 9,262. max_candidates = DEFAULT_MAX_CANDIDATES = 20,000, WINDOW = 4.

| L | split | needed | reserve | EXACT_FIT | windows tried | sources walked (windows x 4) | sources in EXACT_FIT entries | failures | count_tokens calls | wall s | s/window |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 32 | TRAIN | 64 | 7 | 71 | 71 | <= 284 | 71 | 0 | 716 | 0.1 | 0.0 |
| 32 | SELECTION | 64 | 7 | 71 | 71 | <= 284 | 71 | 0 | 768 | 0.1 | 0.0 |
| 32 | FINAL | 64 | 7 | 71 | 71 | <= 284 | 71 | 0 | 838 | 0.1 | 0.0 |
| 32 | WARMUP | 8 | 5 | 13 | 13 | <= 52 | 13 | 0 | 131 | 0.0 | 0.0 |
| 64 | TRAIN | 64 | 7 | 71 | 77 | <= 308 | 107 | {'SEARCH_BUDGET_EXHAUSTED': 6} | 2509 | 0.3 | 0.0 |
| 64 | SELECTION | 64 | 7 | 71 | 72 | <= 288 | 112 | {'SEARCH_BUDGET_EXHAUSTED': 1} | 1585 | 0.2 | 0.0 |
| 64 | FINAL | 64 | 7 | 71 | 76 | <= 304 | 126 | {'SEARCH_BUDGET_EXHAUSTED': 5} | 1736 | 0.2 | 0.0 |
| 64 | WARMUP | 8 | 5 | 13 | 15 | <= 60 | 20 | {'SEARCH_BUDGET_EXHAUSTED': 2} | 624 | 0.1 | 0.01 |
| 128 | TRAIN | 64 | 7 | 71 | 87 | <= 348 | 149 | {'SEARCH_BUDGET_EXHAUSTED': 16} | 2465 | 0.4 | 0.0 |
| 128 | SELECTION | 64 | 7 | 71 | 84 | <= 336 | 141 | {'SEARCH_BUDGET_EXHAUSTED': 13} | 2391 | 0.4 | 0.01 |
| 128 | FINAL | 64 | 7 | 71 | 91 | <= 364 | 148 | {'SEARCH_BUDGET_EXHAUSTED': 20} | 2398 | 0.4 | 0.0 |
| 128 | WARMUP | 8 | 5 | 13 | 14 | <= 56 | 26 | {'SEARCH_BUDGET_EXHAUSTED': 1} | 489 | 0.1 | 0.01 |
| 256 | TRAIN | 64 | 7 | 71 | 107 | <= 428 | 158 | {'SEARCH_BUDGET_EXHAUSTED': 36} | 2695 | 0.8 | 0.01 |
| 256 | SELECTION | 64 | 7 | 71 | 110 | <= 440 | 145 | {'SEARCH_BUDGET_EXHAUSTED': 39} | 3355 | 0.9 | 0.01 |
| 256 | FINAL | 64 | 7 | 71 | 119 | <= 476 | 162 | {'SEARCH_BUDGET_EXHAUSTED': 48} | 2563 | 0.6 | 0.01 |
| 256 | WARMUP | 8 | 5 | 13 | 21 | <= 84 | 42 | {'SEARCH_BUDGET_EXHAUSTED': 8} | 719 | 0.2 | 0.01 |
| 1024 | TRAIN | 64 | 7 | 71 | 277 | <= 1108 | 167 | {'SEARCH_BUDGET_EXHAUSTED': 206} | 5787 | 3.7 | 0.01 |
| 1024 | SELECTION | 64 | 7 | 71 | 235 | <= 940 | 174 | {'SEARCH_BUDGET_EXHAUSTED': 164} | 4694 | 2.9 | 0.01 |
| 1024 | FINAL | 64 | 7 | 71 | 286 | <= 1144 | 179 | {'SEARCH_BUDGET_EXHAUSTED': 215} | 6104 | 3.8 | 0.01 |
| 1024 | WARMUP | 8 | 5 | 13 | 66 | <= 264 | 28 | {'SEARCH_BUDGET_EXHAUSTED': 53} | 1389 | 1.0 | 0.01 |
| 2048 | TRAIN | 64 | 7 | 71 | 605 | <= 2420 | 171 | {'SEARCH_BUDGET_EXHAUSTED': 534} | 10448 | 10.1 | 0.02 |
| 2048 | SELECTION | 64 | 7 | 71 | 450 | <= 1800 | 182 | {'SEARCH_BUDGET_EXHAUSTED': 379} | 6882 | 5.9 | 0.01 |
| 2048 | FINAL | 64 | 7 | 71 | 577 | <= 2308 | 177 | {'SEARCH_BUDGET_EXHAUSTED': 506} | 8588 | 6.8 | 0.01 |
| 2048 | WARMUP | 8 | 5 | 13 | 66 | <= 264 | 34 | {'SEARCH_BUDGET_EXHAUSTED': 53} | 1306 | 1.4 | 0.02 |
| 4096 | TRAIN | 64 | 7 | 71 | 1839 | <= 7356 | 170 | {'SEARCH_BUDGET_EXHAUSTED': 1768} | 23312 | 21.4 | 0.01 |
| 4096 | SELECTION | 64 | 7 | 71 | 1587 | <= 6348 | 176 | {'SEARCH_BUDGET_EXHAUSTED': 1516} | 20132 | 19.4 | 0.01 |
| 4096 | FINAL | 64 | 7 | 71 | 1823 | <= 7292 | 202 | {'SEARCH_BUDGET_EXHAUSTED': 1752} | 21914 | 17.0 | 0.01 |
| 4096 | WARMUP | 8 | 5 | 13 | 378 | <= 1512 | 38 | {'SEARCH_BUDGET_EXHAUSTED': 365} | 5182 | 5.7 | 0.02 |

## Findings
- L = 4096: TRAIN 71 found after 1,839 windows (about 7.4k of 27.6k sources, 27%); SELECTION 71 after 1,587 windows (about 6.3k of 27.6k, 23%); FINAL 71 after 1,823 windows (about 7.3k of 27.7k, 26%); WARMUP 13 after 378 windows (about 1.5k of 9.3k, 16%). Hit rate about 3.9-4.5% of windows (about 170-200 EXACT_FIT in about 1.6-1.8k windows).
- All failures are status SEARCH_BUDGET_EXHAUSTED. They are not caused by the 20,000 call budget: a failing 4096 window uses on average about 12 count_tokens calls (total calls / windows is 12.7 for 4096-TRAIN), far below 20,000. exact_fit returns that status when no start reaches the target, i.e. the four-prompt window has fewer than 4096 tokens in total (most prompts are short). Neither DEFAULT_MAX_CANDIDATES nor the source supply binds; the binding factor is text length per 4-prompt window, which only affects how many sources are walked.
- Source supply headroom at L = 4096: the walk stops after at most about 27% of a split, so supply margin is about 3.7x or more. If the researcher later raises needed, it scales linearly: roughly 26 sources per EXACT_FIT at 4096.
- Windows are disjoint, so no source repeats within a block; the same prompts are reused across different L (separate blocks), which the runner already does by design.
- Cost for planning: about 10-12 ms per 4096 window, about 12-13 count_tokens calls per window (23,312 calls for 1,839 TRAIN windows); the whole grid is about 105 s on this Mac (L = 4096 blocks about 64 s of it).

## Not verified
- Only candidate generation was run (build_candidates); run_fixed_length / write_fixed_length_v2 (source-split check, file writing) was not run and no slice manifest was built. Counts of EXACT_FIT only; no prompt text or ids were printed or stored in this report.
- Windows that fail are counted as sources walked by assumption (4 per window); the final window is the only one that can be shorter, and no block reached the end.

## Commands
Scratch script: /private/tmp/claude-502/-Users-quangtuan--claude-spares-spare-3pHNSx/1bc23b24-616d-438b-b363-20975f3db52f/scratchpad/exactfit/run.py (builds P1A id set via load_partition_ids, unit_map from clusters.parquet, split_of_unit via balanced_assign(unit sizes of P1A prompts present in the pool, SPLIT_SHARES, SPLIT_SEED) as in slice_p1a.draw_slice, then _p1a_split_map, seeded_sources, load_texts, build_candidates per (L, split) with a call-counting qwen_count_tokens).
Raw per-block output: /private/tmp/claude-502/-Users-quangtuan--claude-spares-spare-3pHNSx/1bc23b24-616d-438b-b363-20975f3db52f/scratchpad/exactfit/out.jsonl
p1a ids 92060 in pool 92060 Counter({'FINAL': 27667, 'TRAIN': 27566, 'SELECTION': 27565, 'WARMUP': 9262})
{"L": 32, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 71, "src_in_exact": 71, "fails": {}, "count_calls": 716, "sec": 0.1, "sec_per_window": 0.0}
{"L": 32, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 71, "src_in_exact": 71, "fails": {}, "count_calls": 768, "sec": 0.1, "sec_per_window": 0.0}
{"L": 32, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 71, "src_in_exact": 71, "fails": {}, "count_calls": 838, "sec": 0.1, "sec_per_window": 0.0}
{"L": 32, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 13, "src_in_exact": 13, "fails": {}, "count_calls": 131, "sec": 0.0, "sec_per_window": 0.0}
{"L": 64, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 77, "src_in_exact": 107, "fails": {"SEARCH_BUDGET_EXHAUSTED": 6}, "count_calls": 2509, "sec": 0.3, "sec_per_window": 0.0}
{"L": 64, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 72, "src_in_exact": 112, "fails": {"SEARCH_BUDGET_EXHAUSTED": 1}, "count_calls": 1585, "sec": 0.2, "sec_per_window": 0.0}
{"L": 64, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 76, "src_in_exact": 126, "fails": {"SEARCH_BUDGET_EXHAUSTED": 5}, "count_calls": 1736, "sec": 0.2, "sec_per_window": 0.0}
{"L": 64, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 15, "src_in_exact": 20, "fails": {"SEARCH_BUDGET_EXHAUSTED": 2}, "count_calls": 624, "sec": 0.1, "sec_per_window": 0.01}
{"L": 128, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 87, "src_in_exact": 149, "fails": {"SEARCH_BUDGET_EXHAUSTED": 16}, "count_calls": 2465, "sec": 0.4, "sec_per_window": 0.0}
{"L": 128, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 84, "src_in_exact": 141, "fails": {"SEARCH_BUDGET_EXHAUSTED": 13}, "count_calls": 2391, "sec": 0.4, "sec_per_window": 0.01}
{"L": 128, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 91, "src_in_exact": 148, "fails": {"SEARCH_BUDGET_EXHAUSTED": 20}, "count_calls": 2398, "sec": 0.4, "sec_per_window": 0.0}
{"L": 128, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 14, "src_in_exact": 26, "fails": {"SEARCH_BUDGET_EXHAUSTED": 1}, "count_calls": 489, "sec": 0.1, "sec_per_window": 0.01}
{"L": 256, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 107, "src_in_exact": 158, "fails": {"SEARCH_BUDGET_EXHAUSTED": 36}, "count_calls": 2695, "sec": 0.7, "sec_per_window": 0.01}
{"L": 256, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 110, "src_in_exact": 145, "fails": {"SEARCH_BUDGET_EXHAUSTED": 39}, "count_calls": 3355, "sec": 0.9, "sec_per_window": 0.01}
{"L": 256, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 119, "src_in_exact": 162, "fails": {"SEARCH_BUDGET_EXHAUSTED": 48}, "count_calls": 2563, "sec": 0.6, "sec_per_window": 0.01}
{"L": 256, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 21, "src_in_exact": 42, "fails": {"SEARCH_BUDGET_EXHAUSTED": 8}, "count_calls": 719, "sec": 0.2, "sec_per_window": 0.01}
{"L": 1024, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 277, "src_in_exact": 167, "fails": {"SEARCH_BUDGET_EXHAUSTED": 206}, "count_calls": 5787, "sec": 3.6, "sec_per_window": 0.01}
{"L": 1024, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 235, "src_in_exact": 174, "fails": {"SEARCH_BUDGET_EXHAUSTED": 164}, "count_calls": 4694, "sec": 2.9, "sec_per_window": 0.01}
{"L": 1024, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 286, "src_in_exact": 179, "fails": {"SEARCH_BUDGET_EXHAUSTED": 215}, "count_calls": 6104, "sec": 3.7, "sec_per_window": 0.01}
{"L": 1024, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 66, "src_in_exact": 28, "fails": {"SEARCH_BUDGET_EXHAUSTED": 53}, "count_calls": 1389, "sec": 1.0, "sec_per_window": 0.01}
{"L": 2048, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 605, "src_in_exact": 171, "fails": {"SEARCH_BUDGET_EXHAUSTED": 534}, "count_calls": 10448, "sec": 10.1, "sec_per_window": 0.02}
{"L": 2048, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 450, "src_in_exact": 182, "fails": {"SEARCH_BUDGET_EXHAUSTED": 379}, "count_calls": 6882, "sec": 5.8, "sec_per_window": 0.01}
{"L": 2048, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 577, "src_in_exact": 177, "fails": {"SEARCH_BUDGET_EXHAUSTED": 506}, "count_calls": 8588, "sec": 6.9, "sec_per_window": 0.01}
{"L": 2048, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 66, "src_in_exact": 34, "fails": {"SEARCH_BUDGET_EXHAUSTED": 53}, "count_calls": 1306, "sec": 1.4, "sec_per_window": 0.02}
{"L": 4096, "split": "TRAIN", "needed": 64, "reserve": 7, "found": 71, "supply": 27566, "windows": 1839, "src_in_exact": 170, "fails": {"SEARCH_BUDGET_EXHAUSTED": 1768}, "count_calls": 23312, "sec": 21.2, "sec_per_window": 0.01}
{"L": 4096, "split": "SELECTION", "needed": 64, "reserve": 7, "found": 71, "supply": 27565, "windows": 1587, "src_in_exact": 176, "fails": {"SEARCH_BUDGET_EXHAUSTED": 1516}, "count_calls": 20132, "sec": 19.1, "sec_per_window": 0.01}
{"L": 4096, "split": "FINAL", "needed": 64, "reserve": 7, "found": 71, "supply": 27667, "windows": 1823, "src_in_exact": 202, "fails": {"SEARCH_BUDGET_EXHAUSTED": 1752}, "count_calls": 21914, "sec": 16.7, "sec_per_window": 0.01}
{"L": 4096, "split": "WARMUP", "needed": 8, "reserve": 5, "found": 13, "supply": 9262, "windows": 378, "src_in_exact": 38, "fails": {"SEARCH_BUDGET_EXHAUSTED": 365}, "count_calls": 5182, "sec": 5.7, "sec_per_window": 0.02}

