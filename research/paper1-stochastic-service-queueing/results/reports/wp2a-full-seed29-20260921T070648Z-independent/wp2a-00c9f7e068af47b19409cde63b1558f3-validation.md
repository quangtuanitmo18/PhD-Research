# WP2-A pilot: wp2a-00c9f7e068af47b19409cde63b1558f3

Status: PILOT_PIPELINE_VERIFIED

Scope: MEASUREMENT; PILOT_DEBUG; sequential closed-loop Mac pilot; 240 planned attempts in 12 input/output-cap cells.
CLIENT_ONLY. One outstanding client request; no server concurrency inference.
Server metrics: unavailable (queue, service, total, decode, scheduling, admitted concurrency and queue state).

Attempted: 240; Completed: 240; Failed: 0; Undispatched: 0.
Timeouts: 0; Rejections: 0; Cancellations: 0; Censored: 0.
EOS/stop: 106; Cap: 134; Other/unknown completed finish reasons: 0.
Stop counts follow reported finish reasons. Output caps are not fixed output lengths.
Token mismatches: 0 (required by independent validation).
Warm-up excluded: 200 retained attempts.

Durations below are client-observed milliseconds for finite, uncensored completions only; n is the available count for each metric.
client-observed completion: n=240; mean 5084.407; median 3524.893; min 822.378; max 19640.760.
client-observed TTFT: n=240; mean 2804.682; median 1308.388; min 226.248; max 9285.777.

| Input tokens | Output cap | Attempted | Completed | Failed | Undispatched | EOS/stop | Cap | Timeouts | Rejections | Censored |
|---|---|---|---|---|---|---|---|---|---|---|
| 64 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 64 | 128 | 20 | 20 | 0 | 0 | 1 | 19 | 0 | 0 | 0 |
| 64 | 512 | 20 | 20 | 0 | 0 | 20 | 0 | 0 | 0 | 0 |
| 256 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 256 | 128 | 20 | 20 | 0 | 0 | 4 | 16 | 0 | 0 | 0 |
| 256 | 512 | 20 | 20 | 0 | 0 | 17 | 3 | 0 | 0 | 0 |
| 1024 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 1024 | 128 | 20 | 20 | 0 | 0 | 16 | 4 | 0 | 0 | 0 |
| 1024 | 512 | 20 | 20 | 0 | 0 | 20 | 0 | 0 | 0 | 0 |
| 4096 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 4096 | 128 | 20 | 20 | 0 | 0 | 9 | 11 | 0 | 0 | 0 |
| 4096 | 512 | 20 | 20 | 0 | 0 | 19 | 1 | 0 | 0 | 0 |

Per-cell client-observed durations (milliseconds):

| Input tokens | Output cap | Completion | TTFT |
|---|---|---|---|
| 64 | 32 | n=20; mean 851.957; median 832.589; min 822.378; max 1061.084 | n=20; mean 236.470; median 231.253; min 226.248; max 276.377 |
| 64 | 128 | n=20; mean 2729.571; median 2679.744; min 1257.360; max 3529.758 | n=20; mean 247.891; median 235.801; min 227.109; max 403.348 |
| 64 | 512 | n=20; mean 4471.292; median 4223.707; min 1251.567; max 7922.246 | n=20; mean 240.491; median 232.849; min 227.349; max 335.488 |
| 256 | 32 | n=20; mean 1215.092; median 1173.370; min 1160.039; max 1433.785 | n=20; mean 586.503; median 571.267; min 560.200; max 678.167 |
| 256 | 128 | n=20; mean 3052.212; median 3018.907; min 2538.641; max 3935.194 | n=20; mean 581.731; median 571.351; min 550.755; max 679.635 |
| 256 | 512 | n=20; mean 5985.560; median 4804.314; min 2543.939; max 12539.268 | n=20; mean 589.634; median 571.541; min 550.907; max 703.033 |
| 1024 | 32 | n=20; mean 2660.980; median 2576.228; min 2536.097; max 3110.167 | n=20; mean 2018.890; median 1953.065; min 1913.744; max 2467.820 |
| 1024 | 128 | n=20; mean 3909.149; median 3774.377; min 3147.481; max 4976.227 | n=20; mean 2035.663; median 1954.477; min 1925.681; max 2559.087 |
| 1024 | 512 | n=20; mean 4015.928; median 3831.271; min 3321.353; max 5360.446 | n=20; mean 2086.886; median 1968.115; min 1929.014; max 2638.562 |
| 4096 | 32 | n=20; mean 9077.867; median 8835.402; min 8722.736; max 9990.462 | n=20; mean 8359.072; median 8132.228; min 8021.830; max 9285.777 |
| 4096 | 128 | n=20; mean 10975.252; median 10987.694; min 9824.822; max 12020.165 | n=20; mean 8347.883; median 8149.041; min 8008.147; max 9189.230 |
| 4096 | 512 | n=20; mean 12068.018; median 11421.595; min 9862.922; max 19640.760 | n=20; mean 8325.075; median 8189.026; min 8000.511; max 9225.474 |

Engineering evidence only; no distribution fitting, inferential cell comparisons, or main-study qualification. Synthetic prompts do not establish traffic representativeness.
