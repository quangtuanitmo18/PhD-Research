# WP2-A pilot: wp2a-fd36e5f31e2b400aa83dfd656088da8a

Status: SMOKE_VERIFIED

Scope: SMOKE; PILOT_DEBUG; sequential closed-loop Mac pilot; 12 planned attempts in 12 input/output-cap cells.
CLIENT_ONLY. One outstanding client request; no server concurrency inference.
Server metrics: unavailable (queue, service, total, decode, scheduling, admitted concurrency and queue state).

Attempted: 12; Completed: 12; Failed: 0; Undispatched: 0.
Timeouts: 0; Rejections: 0; Cancellations: 0; Censored: 0.
EOS/stop: 7; Cap: 5; Other/unknown completed finish reasons: 0.
Stop counts follow reported finish reasons. Output caps are not fixed output lengths.
Token mismatches: 0 (required by independent validation).
Warm-up excluded: 0 retained attempts.

Durations below are client-observed milliseconds for finite, uncensored completions only; n is the available count for each metric.
client-observed completion: n=12; mean 6841.039; median 4881.567; min 1218.838; max 16774.319.
client-observed TTFT: n=12; mean 4653.274; median 1954.431; min 348.781; max 14727.970.

| Input tokens | Output cap | Attempted | Completed | Failed | Undispatched | EOS/stop | Cap | Timeouts | Rejections | Censored |
|---|---|---|---|---|---|---|---|---|---|---|
| 64 | 32 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 64 | 128 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 64 | 512 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 256 | 32 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 256 | 128 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 256 | 512 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 1024 | 32 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 1024 | 128 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 1024 | 512 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 4096 | 32 | 1 | 1 | 0 | 0 | 0 | 1 | 0 | 0 | 0 |
| 4096 | 128 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |
| 4096 | 512 | 1 | 1 | 0 | 0 | 1 | 0 | 0 | 0 | 0 |

Per-cell client-observed durations (milliseconds):

| Input tokens | Output cap | Completion | TTFT |
|---|---|---|---|
| 64 | 32 | n=1; mean 1218.838; median 1218.838; min 1218.838; max 1218.838 | n=1; mean 348.781; median 348.781; min 348.781; max 348.781 |
| 64 | 128 | n=1; mean 4592.583; median 4592.583; min 4592.583; max 4592.583 | n=1; mean 430.923; median 430.923; min 430.923; max 430.923 |
| 64 | 512 | n=1; mean 5170.552; median 5170.552; min 5170.552; max 5170.552 | n=1; mean 1032.904; median 1032.904; min 1032.904; max 1032.904 |
| 256 | 32 | n=1; mean 1981.016; median 1981.016; min 1981.016; max 1981.016 | n=1; mean 1014.145; median 1014.145; min 1014.145; max 1014.145 |
| 256 | 128 | n=1; mean 4557.228; median 4557.228; min 4557.228; max 4557.228 | n=1; mean 826.282; median 826.282; min 826.282; max 826.282 |
| 256 | 512 | n=1; mean 3742.856; median 3742.856; min 3742.856; max 3742.856 | n=1; mean 853.666; median 853.666; min 853.666; max 853.666 |
| 1024 | 32 | n=1; mean 3694.704; median 3694.704; min 3694.704; max 3694.704 | n=1; mean 2875.958; median 2875.958; min 2875.958; max 2875.958 |
| 1024 | 128 | n=1; mean 5484.728; median 5484.728; min 5484.728; max 5484.728 | n=1; mean 3488.874; median 3488.874; min 3488.874; max 3488.874 |
| 1024 | 512 | n=1; mean 5532.655; median 5532.655; min 5532.655; max 5532.655 | n=1; mean 3575.823; median 3575.823; min 3575.823; max 3575.823 |
| 4096 | 32 | n=1; mean 15843.789; median 15843.789; min 15843.789; max 15843.789 | n=1; mean 14616.372; median 14616.372; min 14616.372; max 14616.372 |
| 4096 | 128 | n=1; mean 13499.205; median 13499.205; min 13499.205; max 13499.205 | n=1; mean 12047.592; median 12047.592; min 12047.592; max 12047.592 |
| 4096 | 512 | n=1; mean 16774.319; median 16774.319; min 16774.319; max 16774.319 | n=1; mean 14727.970; median 14727.970; min 14727.970; max 14727.970 |

Engineering evidence only. These 12 observations do not estimate a distribution, tail latency, service time, waiting time, deadline reliability, or model adequacy. They do not support inferential cell comparisons or main-study qualification. Synthetic prompts do not establish traffic representativeness.
