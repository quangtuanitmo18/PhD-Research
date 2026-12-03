# Disk answer to the controller (2026-12-03, after the ENOSPC pause)

Removed now (my throw-away, run-1 only, evidence already committed in db3baf3): ws/exports (run-1 export + incident tar, 517 MB), backup (157 MB).

Scratch now: ~/paper1-builds/p2-dryrun-2026-12-03 = models/qwen2.5-v1 20 GB (real, prepared assets; needed if c4/c5 rerun),
hf-cache 20 GB (APFS clone of ~/paper1-builds/hf-weights: du counts it, real extra space about 0),
campaigns (run 1) 365 MB, rehearsal (run 1) 405 MB, campaigns-a4 316 MB, practice tars 432 MB.

Remaining steps need at most about 1.5 GB:
- A4 estimate rerun: a few MB in campaigns-a4.
- practice tar pre-c8: about 0.4 GB.
- A1 snapshot: tar of campaigns-a4 on the pod side (~0.4 GB) + the Mac copy (~0.4 GB).
- Typing session: restores from the tars (moves the old root aside each time: up to ~0.4 GB per restore, 3 restores ~1.2 GB worst case).
So: about 1.5 GB now, up to about 3 GB when the researcher types the session. If needed I can also remove run-1's campaigns and rehearsal (0.77 GB) and the old assets are not removable while c4/c5 might rerun.

Void after the crash: the A4 estimate (tmux c7 in p1-p2-dryrun, started 13:43:42Z) is presumed dead; it will be rerun on a fresh campaign state once Docker is back. Steps finished before ~14:03Z (c4, c5 forced fail + retry, c6 qualify, KV watcher final line, KV fixture checks) completed with rc recorded before the disk filled; I will re-check their logs for ENOSPC before relying on them.
