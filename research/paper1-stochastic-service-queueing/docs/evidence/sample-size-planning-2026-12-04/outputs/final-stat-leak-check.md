<!-- Produced 2026-12-04 by a read-only subagent at 8512e86 (branch feature/paper1-v4-run-limits). Reviewer item 2b. No file other than this one and safety-copy-design.md was written. No test, ruff or graphify command was run. No prompt or output text and no FINAL row was read; pilot 2 has no FINAL runs. -->
# FINAL outcome-statistic leak check: collect, status, verify, export, verify-copy, rental-day scripts, runtime logs

Paths are relative to `research/paper1-stochastic-service-queueing/` unless they start with `~`.
Tags: **[R]** read in code (path:line), **[M]** measured on pilot-2 data or logs, **[I]** inferred.
Classes: **(i)** allowed (counts, status, ids, timestamps, digests); **(ii)** prints or stores an outcome statistic of S, W, T or N, so it must be silenced or sealed for FINAL; **(iii)** borderline, with the reasoning given.

## Verdict

1. **`paper1ctl collect` prints no per-run line and no outcome statistic.** In pilot 2 the 26-run collect wrote **zero lines** between its command line and `collect rc=0` over 29 411 s [M: `day/pod/p2-logs-final.tgz` → `p2-logs/c9-collect-run.log`, 7 lines in all]. Every console write reachable from collect is a refusal code, an error text, a signal notice or the stage-level budget overrun line [R, §1].
2. **`status`, `verify`, `export`, `verify-copy` and `timing-prior` print only state, digests and counts** [R, §2]. `status` states `"final_outcomes_exposed": false` itself (`src/paper1/nvidia_commands.py:8913-8918`).
3. **One console site prints FINAL outcome statistics: the error branch `c11-error.sh stop`.** It prints the last 80 lines of the newest vLLM log (`docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts/c11-error.sh:19-20`; same command in the rental-1 guide `docs/plans/2026-11-18-paper1-pilot-v4-rental1-operator-guide-plan.md:626`). vLLM logs a stats line with generation throughput (tokens/s), running and waiting request counts and KV usage. Those lines are **4 339** of the pilot-2 vLLM log lines [M]. In a FINAL run's failure this is class (ii). The fix is a script-only filter (§4, S1).
4. **The stored FINAL data outside `sealed-final/` is the set already listed in §6A.9 of the draft**: the `runs/` mirror, `logs/kv-sampler/<FINAL run>.jsonl`, `logs/admission/` session traces and `logs/vllm/`. This check adds three things:
   - `drain-evidence.json` carries vLLM's cumulative `http_request_duration_seconds_sum/_count`, which is a server-side T aggregate. The copy under `runs/<run>/` is outside the seal.
   - `failure-artifact.json` carries warm-up window medians, rates and queue depths. It is sealed, but it must not be pasted during the C11 tree for a FINAL run.
   - The per-member sizes in `manifest/export-inventory.json` (borderline, §3).
5. **Nothing under `src/paper1/` needs to change to stop console leaks.** Two script changes (S1, S2) and one paste rule (S3) are enough. The storage sealing of §6A.9 stays code work after signature.

## 1. Console sites reachable from `paper1ctl collect`

| # | Site | What it prints | Split-aware | Class |
|---|---|---|---|---|
| C1 | `src/paper1/nvidia_commands.py:7760` `collect failed: {type}: {str(exc)[:2000]}` | exception class and text | no | (i) [R]. Per-run failures (warm-up, drain, budget, interrupt) are caught in the loop and written to the run's failure artifact with a reason code; they do not reach this line (`src/paper1/nvidia_campaign.py:1725-1800`) [R]. No `raise` in `nvidia_runtime.py` or `nvidia_campaign.py` puts a latency, rate or token value into its text. The only rate word is `"warmup window[{idx}] missing rps"` (`nvidia_runtime.py:4908`), with no value [R: grep]. Residual risk [I]: a future exception text that embeds a value. |
| C2 | `nvidia_commands.py:907` (`_refuse`, every `<cmd> refused: CODE: detail`) | code and condition text, ≤ 500 chars | no | (i) [R] |
| C3 | `nvidia_commands.py:1104-1107` | `SIGNAL_TERMINATED (<sig>)` | no | (i) [R] |
| C4 | `nvidia_commands.py:1148-1153` `BUDGET_OVERRUN_KEPT` | stage elapsed and cap seconds, USD | no | **(iii)** [R]. This is the wall time of the whole FINAL collect stage. With fixed schedules and fixed CL completion counts, it is a weak aggregate throughput signal over about 62 runs, warm-ups and restarts. Run-limits L8.3 needs it. Keep it. |
| C5 | `nvidia_commands.py:1168`, `:1189`, `:1194`, `:1213` | budget flush or server-stop errors | no | (i) [R] |
| C6 | `src/paper1/nvidia_campaign.py:1027` | "interrupted run: its worker did not stop…" | no | (i) [R] |
| C7 | `nvidia_commands.py:7524` `REHEARSAL_L7_NOT_APPLIED` | rehearsal note | no | (i) [R]. It is the one line the pilot-2 rehearsal collect printed [M: `p2-logs/c8r-r3.log`]. |
| C8 | KV sampler child process `paper1ctl kv-sample` (`nvidia_commands.py:8448-8458`, `subprocess.Popen(argv)` inherits stdout and stderr) | prints only its refusal on stderr (`:9152`); its samples go to the `--out` file | no | (i) on the console [R]. Its file is class (ii) storage (§3, F3). |
| C9 | vLLM server stdout and stderr | piped to `<campaign>/logs/vllm/<server>-<UTC>-<rand>.log`, capped at 20 MiB, never to the console (`src/paper1/nvidia_runtime.py:3994-4014`, `:2397-2398`) | no | not console [R]. As a file it is class (ii) (§3, F4). |
| C10 | `nvidia_runtime.py`, `budget_writer.py`, `nvidia_raw_evidence.py`, `vllm_admission.py` | no `print` and no `sys.stdout`/`sys.stderr` write; no logging module [R: grep] | — | — |

**What a collect actually printed in pilot 2 [M]** (line shapes, from `p2-logs/c9-collect-run.log`):

```
== c9-collect-run start <UTC> host <h> dryrun=0          (script header)
$ paper1ctl collect --campaign … --root … --manifest … --release …
collect rc=0 <UTC>                                       (script; nothing from collect in between)
$ paper1ctl verify --campaign … --root … --measurement-only
verify rc=0
ledger state CAPTURE_COMPLETE {'COMPLETE': 26} stop_reason None
OK c9-collect-run: collect rc 0, verify rc 0; next C10
```

There is no per-run progress line. Today the operator has no per-run progress at all during collect: stop rule 13 forbids reading the campaign directory, and collect prints nothing.

## 2. Other commands and the rental-day scripts

| # | Site | What it prints | Class |
|---|---|---|---|
| S-a | `paper1ctl status`, `nvidia_commands.py:8900-8920` | `campaign_id`, `campaign_dir`, `state`, `"final_outcomes_exposed": false`; reads only the ledger `state` | (i) [R]. Calling it during collect breaks stop rule 13 (ADD §7), but it does not leak. |
| S-b | `paper1ctl verify --measurement-only`, `:8922-8946` | nothing on success. It hashes `sealed-final/<run>/bundle.json` bytes against the ledger digest and parses nothing else | (i) [R] |
| S-c | `paper1ctl export`, `:8948-8992` | `archive_path`, `sums_path`, `archive_sha256` | (i) [R] |
| S-d | `paper1ctl verify-copy`, `:8994-9025`; `src/paper1/nvidia_campaign.py:3153-3367` | the receipt: digests, campaign state, run counts by status. It parses only the ledger and the inventory; every other member is hashed, never parsed (`nvidia_campaign.py:3205-3231`; only those two names are buffered, `:3210-3214`) | (i) [R] |
| S-e | `paper1ctl timing-prior` (`src/paper1/nvidia_timing_prior.py:6`, `:26-27`, `:39-40`) | reads `raw/<run>/warmup-evidence.json` and `raw/<run>/failure-artifact.json` only; never `sealed-final/` or `runs/` | (i) for FINAL [R] |
| S-f | `c9-collect.sh:23-28` | `collect rc`, `verify rc`, ledger `state`, a count of runs by status, `stop_reason` | (i) [R][M] |
| S-g | `c10-export.sh:14-17` | export JSON, `archive_sha256`, `du -sh` and `ls -l` of the export | **(iii)** [R]. The FINAL archive size grows with total output volume (output-text gz, traces). It is one number for the whole FINAL campaign, and §6A.2 allows sizes. Keep it. |
| S-h | `c11-error.sh:19-20` (`stop`): `tail -n 80` of the newest `logs/vllm/*.log` | access lines, and vLLM's stats lines: `Engine #: Avg prompt throughput: # tokens/s, Avg generation throughput: # tokens/s, Running: # reqs, Waiting: # reqs, GPU KV cache usage: #%, Prefix cache hit rate: #%` [M shape: 4 339 such lines across the 76 pilot-2 vLLM logs, digits masked] | **(ii)** for a FINAL run. Generation throughput is an N-rate. Running/Waiting is the queue state (W-relevant). KV usage is an outcome of the load. **Silence it (S1).** |
| S-i | `c11-error.sh:29-35` (`incident`) | `verify rc`, `du -sh` of the campaign dir, `df`, tar SHA-256 | (iii) like S-g [R]. The incident tar holds `sealed-final/` and must be stored on the Mac unextracted (see `safety-copy-design.md`). |
| S-j | `p2-mac.sh:307-310` `status` | `tmux ls`; the last 4 lines of the two newest `/workspace/p2-logs/*.log`; `c6-kv.txt` (qualify only); `.rc` files | (i) [R][M]. The c9 log carries only command lines. |
| S-k | `p2-mac.sh` `wait_rc` (`:131-133`) | rc and the last `OK/STOP` line | (i) [R] |
| S-l | `p2_checks.py` `l1` (`:129-175`), `gonogo` (`:313-410`), `kv` (`:197-203`) | rates, lags, KV size | (i) for FINAL: L1 runs before qualify, gonogo reads the rehearsal, and kv reads the qualify KV *size* [R] |
| S-m | `p2-mac.sh:357` `post` (`tar -xf` of the whole archive), then `measurement_report_v4` and `diagnostics_v4` | the reports read TRAIN and SELECTION only and list a FINAL run as `NOT_COMPUTED` (`analysis/preregistered/measurement_report_v4.py:27`) | (i) as printing [R]. As storage, extracting a FINAL archive unseals it: §6A.9 already says extract with `--exclude sealed-final`, and the `runs/` and `logs/` exclusions are listed in F1–F4 below. |

## 3. Files the runtime writes, for a FINAL run

| # | File | Location for FINAL | Content (field names) | Class |
|---|---|---|---|---|
| F0 | `manifest/campaign-ledger.json` | outside the seal | per run: `run_id, split, stage, model_id, replicate_seed, status, reason, bundle_sha256, boot_id_start, boot_id_end` [M keys]. No per-run timestamps or durations. Reasons are codes (`RAW_EVIDENCE_INVALID:<codes>`, `INSUFFICIENT_COMPLETIONS`, warm-up codes) (`nvidia_campaign.py:1915-1940`) | (i) [R][M] |
| F0b | `manifest/budget-usage.json` | outside | cumulative `elapsed_seconds` and USD, `by_authorization`, `phase_checks` counts [M keys] | **(iii)**, like C4: stage-level wall time. An operator who differences it between runs could get per-run durations, but rule 13 forbids reading it during collect. Allowed. |
| F1 | `runs/<run>/observations.json`, `warmup-evidence.json`, `drain-evidence.json` (mirror) | **outside the seal** (`nvidia_campaign.py:568-582`, `:1984-1990`) [R]; 3 files per run in pilot 2 [M] | per-request rows (S, W, T, N) | **(ii)**, already in §6A.9 |
| F2 | `drain-evidence.json` | sealed, plus the F1 mirror | `active_after_drain`, `drained`, `running`, and vLLM Prometheus counters incl. `http_request_duration_seconds_sum`/`_count` and `_highr_` buckets [M keys] | **(ii)** (sum/count gives the mean server-side T since server start). New detail for §6A.9. Sealed copy OK; mirror copy is not. |
| F3 | `logs/kv-sampler/<run>.jsonl` (`nvidia_commands.py:8430-8436`) | **outside** | per sample `kv_cache_usage_perc, running, waiting, t_unix_ns` [M shape] | **(ii)**, already in §6A.9 |
| F4 | `logs/vllm/<server>-<UTC>-<rand>.log` and `logs/vllm/startup-events.jsonl` (`nvidia_runtime.py:3994-4014`, `:2437-2441`, `:4072-4080`) | **outside** | stats lines as in S-h; access lines (one per request, no prompt) [M]; startup events with `startup_s` | **(ii)** for the stats lines, already in §6A.9. The log file names carry server start times (iii, see below). |
| F5 | `logs/admission/admission-<model>-c-<n>.jsonl` (+ `.receipt.json`, `.confirmed.json`) | **outside**; one file per server session, not per split [M: 99 files] | engine events `QUEUED/…` with `monotonic_ns` per engine request [M shape] | **(ii)** (W from event times), already in §6A.9 |
| F6 | `failure-artifact.json` (`nvidia_campaign.py:1274-1318`) | sealed (`:1285-1287`) | `reason`, `budget_usage`, `post_failure_checks`; for warm-up failures `detail` from `warmup_failure_detail` with per-window `median_service_ms`, `rps`, `mean_queue_depth` and drift (`:3387-3424`) | sealed = OK; **(ii) if shown**. Warm-up requests are not FINAL rows, but they are S statistics of the same cell on the same server. See S3. |
| F7 | `run-timings.json` (`nvidia_runtime.py:9452-9475`, written by `_write_run_artifact` `:7979-7995`) | sealed | gate handover and persist timings (harness side), `request_count` | (iii), sealed [R]. Dispatch lag is a harness quantity, but it rises with load. Keep it sealed; at most PASS/FAIL against the L1 lag limit. |
| F8 | `partial-observations.json` (`nvidia_runtime.py:8566`) | sealed | partial rows | sealed, (ii) if shown |
| F9 | `manifest/export-inventory.json` (in the archive) | in the archive | `sha256` and `size_bytes` of every member, FINAL ones included (`nvidia_campaign.py:3050-3062`) | **(iii)**. The size of `sealed-final/<run>/evidence/output-text.jsonl.gz` is roughly proportional to the run's output tokens, so a per-run size is a coarse N-total. §6A.2 allows sizes, and integrity needs them. Rule: no tool prints or tabulates FINAL member sizes per run before opening. |

**Borderline quantities named in the task**:
- **Achieved arrival rate** (open loop). The schedule fixes it, so it is a design quantity, except for the dispatch-lag error. It is sealed in the bundle today. **(iii)**: allowed only as PASS/FAIL against the schedule tolerance, never as a number before opening.
- **Dispatch lag** (F7). It is harness-side but load-correlated. **(iii)**: PASS/FAIL only.
- **Drain time and drain state.** The time to drain in-flight requests after measurement is a residual-sojourn quantity, so it leans to (ii). Show only `drained` (bool) and `active_after_drain` (count). That is what §6A.2 means by "drain".
- **Per-run wall time.** The ledger has no per-run times. vLLM log names, startup events and bundle timestamps give run boundaries. For a CL run with a fixed completion count, duration gives throughput, and by Little's law the mean T. **(iii)**: timestamps may be stored. Computing per-run durations or rates of FINAL runs before opening is forbidden.
- **λ̂ from completion times.** (ii). Nothing on the pod computes it [R: no such code in the collect path].

## 4. Proposed minimal silencing

| # | Where | How | Code? |
|---|---|---|---|
| S1 | `c11-error.sh:19-20` and the main-campaign successor; the guide line `2026-11-18-…-operator-guide-plan.md:626` | Replace `tail -n 80 <vllm log>` with a filter that keeps only failure-relevant lines: `grep -E 'ERROR|CRITICAL|Traceback|Exception|Error|OOM|out of memory|CUDA|shutdown|Shutting down|killed' "$last" \| grep -vE 'throughput|KV cache usage|Prefix cache hit rate' \| tail -n 80`. Apply it in every stage, not only FINAL, so that there is one rule and no split test in a shell script. | script only |
| S2 | the new progress line, if one is ever added to collect (none exists) | Print only `run <k>/<n> <run_id> <STATUS> <reason-code>`. No elapsed time, rate or count other than the planned count for FINAL runs (split test on `run.split == "FINAL"`). | future code only |
| S3 | C11 paste list (`c9-collect.sh:27`: "paste c9-collect-run.log, campaign-ledger.json, budget-usage.json") and the operator guide | For a failed **FINAL** run, paste only `reason`, `status` and `post_failure_checks.*.passed` of `failure-artifact.json`. Never `detail`, `drain-evidence.json`, `run-timings.json`, KV files or `runs/<run>/`. One `python -c` that prints those keys is enough. | script and guide |
| S4 | F1–F5 storage | As §6A.9: no FINAL mirror under `runs/` (or the mirror under `sealed-final/`); KV files of FINAL runs to `sealed-final/<run>/`; server restart at the DEV/FINAL boundary, and FINAL-session vLLM and admission logs written under `sealed-final/_logs/` (`nvidia_runtime.py:3994` picks the directory; it would need the macroblock's split); Mac extraction `tar -xf … --exclude 'sealed-final' --exclude 'runs/<FINAL ids>' --exclude 'logs/kv-sampler/<FINAL ids>*'` until opening. Simpler: give FINAL its own campaign id and archive, and never extract that archive. | `src/paper1/` after signature (Category B with C1–C5) |
| S5 | vLLM stats logging | **Do not** pass `--disable-log-stats`. It is in `FORBIDDEN_SERVING_FLAGS` (`nvidia_runtime.py:3412-3426`), because the KV sampler and the drain read `/metrics` [I: why it is forbidden is not stated at that line]. Seal the file (S4) instead of silencing vLLM. | — |

## Not verified

- No test was run. S1's filter was not run against a real vLLM failure log.
- The main-campaign rental scripts do not exist yet. This check covers the pilot-2 script set, which is their template.
- The vLLM stats-line interval (vLLM default about 10 s) was not read in the image source [I].
- No collect with FINAL runs has ever run, so the absence of FINAL console lines rests on the code reading plus the pilot-2 DEV-type collect.
