<!-- Produced 2026-12-04 by a read-only subagent at 8512e86 (branch feature/paper1-v4-run-limits). Reviewer item 7. Design only: no code, test, ruff or graphify command was run. Pilot-2 data were read for sizes, file names, line shapes (digits masked) and file times only; no prompt or output text was printed; pilot 2 has no sealed-final/. -->
# Safety copies during collect: at most 12 h of collected data only on the pod (DEV and FINAL)

Paths are relative to `research/paper1-stochastic-service-queueing/` unless they start with `~`.
Tags: **[R]** read in code (path:line), **[M]** measured, **[I]** inferred.

## Verdict

- **Recommend M1: a per-run spool written by `collect` itself**, in-process, between runs, to `/workspace/spool/` outside the campaign directory. The Mac pulls it with `rsync` from that directory.
- M1 respects stop rule 13. No foreign process touches the campaign directory, and an rsync whose argv names only the spool path passes the `/proc` scan. M1 also respects R-D4.1: it runs after the run is committed and before the next run's warm-up, so it is never on the request path or in a measured window.
- M1 bounds the pod-only data to one run plus the pull interval: **≤ about 4 h** against the 12 h limit [I].
- **Cost [M-based]:**
  - pod about 4 s per run at most, about 3 min for the whole campaign;
  - transfer about 10 MB/s, so at most about 31 s per run and about 2.7 min per 12 h at the highest FINAL rate;
  - Mac disk about +8.4 GB central (+10.3 GB high).
- **Today's export cannot do this.** It refuses while collect runs, always packs the whole campaign, and has no run subset [R, §2].
- M1 changes a signed trade-off. ADD §7 says to rely on the final export and accept that there is no mid-way copy (`docs/plans/2026-11-25-paper1-v4-run-limits-operator-addendum-plan.md:115-123`). So it needs a ruling and a record. It is `src/paper1/` code (guardrail 4) and needs a new image, which can ride the C1–C5 rebuild.

## 1. Stop rule 13: wording and enforcement

**Wording.**
- Run table: "13. **During collect:** no `rsync`, `tail -f` or `paper1ctl status` on the campaign directory from another session. A process that refers to the directory at the moment a run fails makes the quiescence checks fail (ADD §7)." (`docs/decisions/2026-12-02-paper1-pilot2-run-table-draft.md:313`) [R]
- Checks during an unattended stage read only the elapsed time and spend, `tmux ls`, and `/workspace/p2-logs/` (`:332-335`) [R].
- ADD §7 (ruling R15, Vietnamese) says, in substance [R `…-operator-addendum-plan.md:115-123`]:
  - no rsync, read or status of the running campaign directory from any other session;
  - there is no exception in code, because relaxing the process pattern would weaken the check;
  - rely on the final export; the price is no mid-way copy and the risk of losing the pod before export.
- The rental-day sheet follows it (`docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md:82-84`; `p2-mac.sh:307`; `c9-collect.sh:5`) [R].

**Enforcement in code** [R]:
- After a local run failure, collect runs the L4 checks (`src/paper1/nvidia_campaign.py:1336-1398`).
- One of them is `scan_processes_referencing_campaign` (`:2379-2400`). It reads every `/proc/<pid>/cmdline` and flags a process when either holds:
  - the joined argv contains the campaign root path, plain or resolved;
  - the argv has the campaign id as one element **and** the campaign's parent root as another element (`_process_references_campaign`, `:2365-2376`).
- Excluded from the scan: only collect itself and its ancestor chain (`own_ancestor_pids`, `:2403-2423`). **Children of collect are scanned.**
- A hit means `POST_FAILURE_CHECKS_FAILED`, an unconfirmed stop, and the campaign ends PARTIAL (`:1382-1393`).
- Nothing reads file access (no `lsof`/inotify). A process that reads the directory without naming it in argv is not detected, but rule 13 still forbids it.
- Consequence for any design:
  - a spool writer must not be a child process whose argv names the campaign root (for example `tar -C <campaign root>`), at least not one alive when the L4 checks run;
  - in-process Python `tarfile` has no argv of its own, so the scan cannot see it.

## 2. What export and verify-copy can do today

| Question | Answer |
|---|---|
| Export while collect runs? | **No.** Refused for ledger state `COLLECTING` (`nvidia_campaign.py:2657-2658`), for a launcher lock, legacy lock or stop fence (`:2680-2688`), for an active unconfirmed worker (`:2690-2693`), for an owned-process registry `ACTIVE`/`STOPPING` or a live owned pid (`:2695-2725`), and for any run still `STARTED` (`:2789`) [R]. |
| Export mid-campaign, with later runs pending? | **Yes, but only after collect has exited.** Any ledger state except `COLLECTING`/`COPY_VERIFIED` is accepted (`:2758-2759`). Pending runs count as `missing_runs` (`:2810-2811`). `CAPTURE_COMPLETE` must have all runs COMPLETE (`:2813-2818`) [R]. |
| Can collect be stopped cleanly at a run boundary? | **No switch exists** (grep: no stop-after-run flag) [R]. SIGTERM or Ctrl-C ends the current run PARTIAL with `SIGNAL_TERMINATED`/`INTERRUPTED_DURING_COLLECTION` (`:1814`, `:1865`). A run with measurement output is never rerun (L5, `:1176-1196`; `MAX_ATTEMPTS = 2`, `:283`). For FINAL that loses the run. |
| Resume after an export? | A new `collect` runs only `PLANNED_NOT_STARTED` runs (`:1487-1490`, `:1594`) [R]. It restarts the server at the next macroblock (`:1620-1639`). |
| Restrict an export to some runs? | **No.** The CLI has `--campaign`, `--destination`, `--root` only (`src/paper1/nvidia_commands.py:195-198`). It packs every file of `raw`, `logs`, `manifest`, `qualification`, `sealed-final`, `runs` plus five root files and three workload files (`nvidia_campaign.py:2063-2077`, `:2871-2925`) [R]. |
| FINAL / `sealed-final/`? | Packed in the **same tar** as `raw/` when the campaign holds both. There is no separate sealed archive. Under (e), with FINAL as its own campaign id, the FINAL archive holds only FINAL runs plus that campaign's manifest, qualification and logs [I from C1–C5 in `sealed-final-conflicts.md`]. |
| Receipt and inventory | Export writes `manifest/export-inventory.json` into the tar: `sha256` and `size_bytes` of every member, `source_ledger_sha256`, `source_campaign_state` (`:3050-3062`, `:3076-3082`). It re-snapshots the sources and re-checks quiescence before publishing (`:3084-3089`), and writes `<id>.SHA256SUMS` (`:3093-3094`). `verify-copy` (`:3153-3367`): tar SHA against the sums; member set equal to the inventory; each member's SHA and size; ledger↔inventory link; every COMPLETE run has its four files and a bundle digest equal to the ledger (`:2795-2805`). The receipt holds counts by status and `COPY_VERIFIED`, must sit outside the export directory, and **extracts nothing** (`:3236-3244`, `:3346-3366`) [R]. |
| Timing in pilot 2 | `c10` started 10:17:12Z. `stop-owned` plus export of the 640 890 880-byte tar (two full SHA passes over the sources, the tar, the tar's SHA) plus `du`/`ls` ended by 10:17:27Z: **≤ 15 s** [M: `day/pod/c10-export.out` header; `day/mac-c10.out` mtime 13:17:27 local]. |

## 3. Mechanisms

### M1 (recommended): per-run spool written by collect

**What.** After each run reaches a terminal ledger status (COMPLETE, PARTIAL or FAILED), and after the L4 checks if the run failed, collect writes one spool unit in-process with `tarfile`:
- **Target.** `/workspace/spool/<seq>-<run_id>.tar`, plus `<same>.sha256` and `<same>.inventory.json`, in a directory outside the campaign root. The directory name should not contain the campaign root path.
- **Tar members:**
  - `<raw|sealed-final>/<run_id>/**`;
  - `runs/<run_id>/**`, as long as the mirror exists;
  - `logs/kv-sampler/<run_id>*.jsonl`;
  - the run's `failure-artifact.json` if any;
  - a snapshot of `manifest/campaign-ledger.json` and `manifest/budget-usage.json`;
  - a byte-range segment of each **open session file**: the admission session trace `logs/admission/<session>.jsonl` and the current `logs/vllm/<server>.log`. Each segment runs from the last spooled offset to the last newline, with its offset and SHA in the inventory. Sessions span a whole macroblock (server restart only at a (model, seed) change, `nvidia_campaign.py:1620-1639`) [R], which can be far longer than 12 h [I]. The segments keep that data inside the 12 h bound.
- **Inventory.** Name, SHA-256 and size per member, `run_id`, `split`, `status`, `bundle_sha256` from the ledger, `seq`, `sealed: true` when `split == FINAL`.
- **Write.** Write `.part`, fsync, rename (no-replace), fsync the directory, the same pattern as the export (`:3094-3104`).
- **Idempotence.** A small `spool-index.json` in the spool directory lists the spooled runs. The hook runs at the top of each loop iteration for every terminal, unspooled run, and once in `_finalize_campaign_state`. That covers every `continue`/`break` branch (`:1725-1800`, `:1940-1970`). It runs before the macroblock restart (`:1620`) and under `check_and_advance("stage_boundary")`, so the budget watchdog counts it.

**Mac side.**
- **Pull.** A new `p2-mac.sh spool-pull`, run every 30–60 min from the operator's loop or by hand, does `rsync -a --partial` of `root@pod:/workspace/spool/` to `~/paper1-results/<campaign>/spool/`. It then checks `shasum -a 256` of each new tar against its `.sha256`, runs `chmod a-w`, and appends name, size, SHA and the receive time to a local `spool-receipts.jsonl`.
- **DEV units** may be extracted for the pre-FINAL gate. The DEV export stays the evidence of record.
- **FINAL units are stored, never extracted**, under `spool-sealed/`. Only the SHA check runs; no `tar -x`. The sidecar inventory is read only for SHA checks and is never tabulated by size (see `final-stat-leak-check.md`, F9).
- **`status`** gains one line: the age of the newest spool unit and the number of runs not yet pulled. It reads `/workspace/spool/`, not the campaign directory.

**Stop rule 13.**
- The writer is collect itself, so there is no foreign process and no child argv. The scan cannot see it [R `:2379-2400`].
- The Mac's rsync runs on the pod as `rsync --server --sender … /workspace/spool/…`, which does not name the campaign root or the parent-root/id pair, so it passes `_process_references_campaign` [R `:2365-2376`] [I: the argv shape of rsync's server side].
- Rule 13's wording (no process on the campaign directory) is kept. ADD §7's "no mid-way copy" trade-off is reversed and must be re-ruled.

**R-D4.1.** The spool runs on the collect main thread after `_commit_run_bundle`, `verify_run_evidence` and the ledger write (`:1908-1940`). By then the run's D4 writer has drained, and the KV sampler of the run was terminated in `KvSampledBackend.execute_run`'s `finally` (`nvidia_commands.py:8460-8470`). No request is in flight and the next warm-up has not started, so nothing is on the request path [R][I]. It must stay **synchronous**. A background thread would overlap the next run's measured window on the same CPU and the same MooseFS volume as the persist writer. Reject that variant.

**FINAL.**
- The unit is sealed data: the Mac keeps the tar, the `.sha256` and the receipt line, and does not extract.
- If §6A.9 moves FINAL mirrors, KV files and FINAL session logs under `sealed-final/`, the members move with them; the mechanism is the same.

**Relation to the final export and COPY_VERIFIED.**
- Spool units are **safety copies, not evidence**, like the C8S snapshot (`c8s-snapshot.sh:2-6`; marker `SAFETY_COPY_NOT_EXPORT`).
- The final export plus `COPY_VERIFIED` stays the single record.
- After `COPY_VERIFIED`, a Mac cross-check compares each spool member's SHA with the same path in the final `export-inventory.json`. It needs to hash members, not extract them. Run files and closed logs must be equal. Session segments are checked by concatenating segments and comparing with the final file's SHA, or by prefix hashes.
- Only then may the researcher decide to drop the spool copies.
- **If the pod is lost before the export**, the spool becomes the evidence of the runs it holds. That needs a new offline `verify-spool` (the same checks as verify-copy, per unit, plus the ledger-chain check: the bundle digest of each run in the latest spooled ledger equals the unit's `bundle.json` SHA) and a rule in the record that names it.

**Failure modes.**
- Spool write fails (disk full, I/O error): fail-open for the run, plus a `spool-errors.jsonl` line and a non-zero count in `status`. The campaign does not stop, since stopping costs more than the risk. The 12 h rule is then at risk, and the operator decides; the record must say who.
- A pull is missed: the age shown by `status` grows, and an alarm fires at 8 h.
- A partial unit: never published, thanks to `.part` and rename.
- Pod disk: +2.6–3.3 GB per campaign, on a 200 GB pod disk [memory; not re-read].
- An rsync started with the campaign root in its argv (operator error) trips the L4 scan. The pull script hard-codes the spool path.
- A future run longer than 12 h: its own data stays pod-only for its whole duration. None is planned; the longest stage averages 2.37 h per run [M: `cost-main-by-stage.json`, E3 S4 136 671 s / 16 runs].

**Code touched** (after signature; guardrail 4):
- `src/paper1/nvidia_campaign.py`: the hook in `resume_collection` at the loop top and in `_finalize_campaign_state`;
- a new `src/paper1/nvidia_spool.py`, reusing `_stream_file_sha256_and_stat` and `_validate_relative_member_name`;
- `src/paper1/nvidia_commands.py`: `collect --spool-dir`, refused if it resolves inside the campaign root, plus a new `verify-spool` subcommand;
- rental scripts `p2-mac.sh` (`spool-pull`, `status`);
- tests: members, atomic publish, no subprocess, FINAL marker, outside-root refusal, L4 scan clean while a pull runs, cross-check against a final export;
- a new image.

### M2: export between collect invocations

**What.**
- Add a "stop after the current run" switch: a flag file outside the campaign dir that collect polls at the loop top, or a `--max-wall` option. Collect then exits at a run boundary with state PARTIAL.
- Then `stop-owned`, `export` to `/workspace/exports/<id>-inc-<k>`, `collect` again, and the Mac pulls and runs `verify-copy`.

**Code.** The switch in `resume_collection`, plus an operator loop. Export and verify-copy are unchanged.

**Rule 13.** Kept: export runs only while collect is not running.

**Cost.**
- Each export re-packs the **whole** campaign, so the bytes moved grow quadratically. With exports every 12 h over the 68.9 h FINAL collect (about 6 exports), the archives sum to about 3.5 × the final size: about 22–27 GB, at about 10 MB/s about 40–45 min of transfer [I].
- Each cycle also needs pod-idle export time, about 15 s per 640 MB [M], so up to about 3 min at 7.7 GB.
- Each cycle needs a server restart and warm-up, about 5–10 min of A100 time per cycle [I].
- In total about 1 h of pod time and about 2 USD more than M1.
- Each receipt is a `PARTIAL`-state COPY_VERIFIED, which the record must allow.

**FINAL.** The incremental archives are sealed and stored without extraction.

**Failure modes.**
- A forgotten flag or a crash mid-run loses that FINAL run (L5).
- Many PARTIAL→collect cycles exercise the resume and unconfirmed-stop paths far more often than designed.

### M3 (rejected): an external snapshot process during collect

- A `tar -C <campaign root>` or `rsync` of the live directory between runs breaks rule 13, both as worded and as the L4 scan enforces it (`:2365-2400`).
- A background in-process thread breaks the measured-window condition.
- Off-pod storage instead (a network volume, or object storage from the pod) is not available: the A100 SXM data centers have no network volumes [memory], and object storage would need credentials on the pod.

## 4. Size and time cost

**Per-run spool size** [M: pilot-2 export members, `~/paper1-results/nvidia-campaign-v4-pilot-pilot2/export-001`, 655 members]:
- `raw/<run>/` + `runs/<run>/` + `logs/kv-sampler/<run>` = 262.9 + 51.1 + 4.1 MB over 19 030 completions, so **16.7 KB per completion**.
- Range per run: 11.2 KB (E1 P02) to 19.5 KB (ρ 0.92).
- Adding the session admission traces (7.6–10.5 KB) and the vLLM log (0.24 KB) gives the PB1 figure of **24.5 KB central, 30.2 KB high** (`outputs/pb1-retention-audit.md:116-127`).
- Pilot-2 per-run units ranged 1.8 MB (E1 P05) to 105 MB (OPEN-DEV-LONG ρ 0.92, 5 500 completions) [M].

**Main campaign** (stage tuples [runs, s, completions] from `outputs/cost-main-by-stage.json`; 24 522 / 30 152 B per completion) [I, arithmetic]:

| Stage | Per-run unit MB (central/high) | Data per 12 h of that stage, GB (central/high) |
|---|---|---|
| E1-min | 10.7 / 13.2 | 0.24 / 0.29 |
| CL-MIX1 K01 | 22.9 / 28.1 | 0.12 / 0.14 |
| CL-MIX1 K02–K12 | 24.5 / 30.2 | 0.45 / 0.55 |
| CL-MIX1 K16 | 134.9 / 165.8 | 1.35 / 1.66 |
| OPEN-DEV | 49.0 / 60.3 | 0.85 / 1.04 |
| CL-MIX1-3B | 24.5 / 30.2 | 0.38 / 0.47 |
| OPEN-DEV-3B | 49.0 / 60.3 | 1.63 / 2.00 (stage lasts 0.72 h) |
| E3 0.20–0.60 | 24.5 / 30.2 | 0.43 / 0.53 |
| E3 0.75 | 122.6 / 150.8 | 1.07 / 1.32 |
| E3 0.85/0.92 | **253.4 / 311.6** | **1.28 / 1.58** (37.96 h, the longest stage) |
| E5 3B | 49.0 / 60.3 | 1.19 / 1.46 |
| E6 burst | 49.0 / 60.3 | 1.04 / 1.27 |
| S6 closing | 40.1 / 49.3 | 1.60 / 1.97 (1.2 h) |
| **DEV** (54 runs, 43.6 h, 86 550) | 39.3 avg | 0.59 / 0.72 avg; 2.12 / 2.61 GB total |
| **FINAL** (62 runs, 68.9 h, 255 872) | 101.2 avg | **1.09 / 1.34 avg**; 6.27 / 7.72 GB total |

**Transfer** [M: pilot-2 copies, Mac `rsync -a` over ssh from the pod, `p2-mac.sh:295`, `:336`]:
- The C12 copy of the 640 890 880-byte export started after the export directory was created at 13:17:34 local. `verify-copy-001.log` was created at 13:18:38, so rsync took **≤ 64 s, about 10.0 MB/s** (file birth and mtime, `stat`).
- The C8S snapshot of 386 703 360 bytes: directory created 05:05:35, `snapshot.ok` at 05:06:17, which includes the Mac `shasum`. **≤ 42 s, at least 9.2 MB/s**.
- At about 10 MB/s:
  - the largest FINAL unit (312 MB high) takes about 31 s;
  - 12 h of E3 S4 (1.58 GB high) takes about 2.7 min;
  - all of FINAL (7.7 GB high) takes about 13 min, spread over 69 h.
- The transfer does not touch pod compute beyond sshd and rsync reading `/workspace/spool/` [I]. It reads the same MooseFS volume (`mfs#us-wa-1.runpod.net`, `p2-logs/c8s-snapshot.log`) [M] as collect's persist writes, so a pull during a measured window adds network-FS read load.
  - Option: allow pulls only when the newest spool unit is younger than N minutes, which means between runs, but that is not a guarantee.
  - Or accept it: the L1 persist and lag checks of pilot 2 passed with storage on the same volume (N7 condition) [I]. **Open point for the ruling.**

**Pod CPU and disk time of tar-ing** [M]:
- The C8S `tar -cf` of 386.7 MB (280 files) **plus** `sha256sum` **plus** `tar -tf` **plus** `du`, on that MooseFS volume, ran from 02:05:25Z to 02:05:30Z (`p2-logs/c8s-snapshot.log` header; `day/pod/c8s-snapshot.out` mtime 05:05:30 local). That is **≤ 5 s, ≥ 77 MB/s**.
- So the largest unit (312 MB) takes about 4 s and a median unit (25–50 MB) under 1 s.
- Whole campaign: about (2.6 + 7.7) GB / 77 MB/s ≈ 135 s, plus about 0.5 s × 116 fsync/rename, so **≈ 3 min of pod time, ≈ 0.1 USD** at 2.19 USD/h [I].
- It runs at the stage boundary, outside every measured window, synchronous on the collect thread (§3, R-D4.1).
- Disk: +2.6 GB (DEV) and +7.7 GB (FINAL, high) on `/workspace`.

**Mac disk** [M: 56 GiB free at C12, `day/mac-c12.out`]:
- The campaign archive is 8.4 GB central, 10.3 GB high (PB1).
- With spool copies (+8.4/10.3), the final archive, the backup copy (`cp -R` of the results folder, `p2-mac.sh:340-341`) and a DEV extract, the need is about 4–5 × the archive: **about 42–52 GB at the high figure, close to the 56 GiB free**.
- Either keep the spool folder outside the folder that `cp -R` backs up, or free space before the rental. The ">3 × export size" check (`p2-mac.sh:317`) must become about 5 ×.

**12 h bound under M1** [I]:
- pod-only data ≤ the run in progress (≤ about 2.4 h typical; longest stage average 2.37 h);
- plus the time to the next pull (≤ 1 h);
- plus the transfer (≤ 1 min);
- so **≤ about 4 h**.
- Session-log data is bounded the same way through the per-run byte-range segments.

## Open points for the ruling

1. ADD §7 ("no mid-way copy; rely on the final export") must be re-ruled for M1. Rule 13's wording can stay.
2. Spool failure: fail-open with alarm (proposed) or fail-closed?
3. Pull during a measured window: allowed (MooseFS read load) or only between runs?
4. The spool as evidence after pod loss needs `verify-spool` and a sentence in the record.
5. Mac disk: the backup and space rule (about 5 × archive).

## Not verified

- No code was written or run. The spool hook placement, rsync's server-side argv and the L4-scan behaviour during a pull are reasoned, not tested.
- The transfer rates come from two pilot-2 copies on one pod, one data center and one evening. The Mac-side times come from file birth and modification times, not from a timer.
- The per-run data rates are pilot-2 rates scaled by the cost model's completions. The real ρ 0.92 rates may be nearer the high column.
