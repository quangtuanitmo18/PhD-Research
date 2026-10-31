# WP2-A pilot: wp2a-9a5ecdbad00c43c39b3b07958d1fce81

Status: PILOT_PIPELINE_VERIFIED

Scope: MEASUREMENT; PILOT_DEBUG; sequential closed-loop Mac pilot; 240 planned attempts in 12 input/output-cap cells.
CLIENT_ONLY. One outstanding client request; no server concurrency inference.
Server metrics: unavailable (queue, service, total, decode, scheduling, admitted concurrency and queue state).

Attempted: 240; Completed: 240; Failed: 0; Undispatched: 0.
Timeouts: 0; Rejections: 0; Cancellations: 0; Censored: 0.
EOS/stop: 113; Cap: 127; Other/unknown completed finish reasons: 0.
Stop counts follow reported finish reasons. Output caps are not fixed output lengths.
Token mismatches: 0 (required by independent validation).
Warm-up excluded: 240 retained attempts.

Durations below are client-observed milliseconds for finite, uncensored completions only; n is the available count for each metric.
client-observed completion: n=240; mean 5588.146; median 3714.158; min 833.382; max 26057.876.
client-observed TTFT: n=240; mean 3242.822; median 1481.506; min 227.117; max 11396.916.

| Input tokens | Output cap | Attempted | Completed | Failed | Undispatched | EOS/stop | Cap | Timeouts | Rejections | Censored |
|---|---|---|---|---|---|---|---|---|---|---|
| 64 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 64 | 128 | 20 | 20 | 0 | 0 | 6 | 14 | 0 | 0 | 0 |
| 64 | 512 | 20 | 20 | 0 | 0 | 20 | 0 | 0 | 0 | 0 |
| 256 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 256 | 128 | 20 | 20 | 0 | 0 | 7 | 13 | 0 | 0 | 0 |
| 256 | 512 | 20 | 20 | 0 | 0 | 19 | 1 | 0 | 0 | 0 |
| 1024 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 1024 | 128 | 20 | 20 | 0 | 0 | 17 | 3 | 0 | 0 | 0 |
| 1024 | 512 | 20 | 20 | 0 | 0 | 20 | 0 | 0 | 0 | 0 |
| 4096 | 32 | 20 | 20 | 0 | 0 | 0 | 20 | 0 | 0 | 0 |
| 4096 | 128 | 20 | 20 | 0 | 0 | 8 | 12 | 0 | 0 | 0 |
| 4096 | 512 | 20 | 20 | 0 | 0 | 16 | 4 | 0 | 0 | 0 |

Per-cell client-observed durations (milliseconds):

| Input tokens | Output cap | Completion | TTFT |
|---|---|---|---|
| 64 | 32 | n=20; mean 911.476; median 868.394; min 833.382; max 1037.094 | n=20; mean 249.148; median 239.400; min 230.830; max 291.000 |
| 64 | 128 | n=20; mean 2756.172; median 2801.106; min 1256.356; max 3586.899 | n=20; mean 247.410; median 243.930; min 229.611; max 272.158 |
| 64 | 512 | n=20; mean 4511.753; median 4588.856; min 1273.916; max 8694.610 | n=20; mean 247.020; median 238.474; min 227.117; max 310.797 |
| 256 | 32 | n=20; mean 1333.693; median 1372.180; min 1170.743; max 1517.861 | n=20; mean 663.599; median 649.242; min 565.108; max 788.020 |
| 256 | 128 | n=20; mean 3198.913; median 3232.981; min 2371.480; max 3800.016 | n=20; mean 657.971; median 644.649; min 571.817; max 913.942 |
| 256 | 512 | n=20; mean 4699.832; median 3915.366; min 2382.737; max 13286.479 | n=20; mean 677.920; median 649.828; min 572.228; max 929.759 |
| 1024 | 32 | n=20; mean 3061.064; median 2986.163; min 2730.996; max 3879.305 | n=20; mean 2373.291; median 2304.655; min 2105.828; max 3058.817 |
| 1024 | 128 | n=20; mean 4505.334; median 4364.234; min 3154.837; max 5635.173 | n=20; mean 2502.529; median 2394.346; min 2109.793; max 3177.891 |
| 1024 | 512 | n=20; mean 4663.031; median 4402.134; min 2912.533; max 7232.118 | n=20; mean 2477.443; median 2414.439; min 2033.252; max 3118.374 |
| 4096 | 32 | n=20; mean 10410.910; median 10238.656; min 9279.894; max 12338.409 | n=20; mean 9627.762; median 9493.970; min 8577.450; max 11396.916 |
| 4096 | 128 | n=20; mean 12252.292; median 11871.152; min 11239.164; max 14625.688 | n=20; mean 9601.118; median 9469.211; min 8692.696; max 11085.305 |
| 4096 | 512 | n=20; mean 14753.289; median 12511.801; min 11462.850; max 26057.876 | n=20; mean 9588.650; median 9498.276; min 8617.712; max 11140.647 |

Engineering evidence only; no distribution fitting, inferential cell comparisons, or main-study qualification. Synthetic prompts do not establish traffic representativeness.
