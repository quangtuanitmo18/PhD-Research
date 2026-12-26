# C2: the action of stop rule 16, executed once after a host reboot (fourth ruling of 2026-12-03)

## Verdict

After a host reboot, export works.
- On the kept B1 campaign (`/workspace/campaigns-a4b`, post-collect, `CAPTURE_COMPLETE`), the Docker Desktop VM was restarted, so the container's kernel rebooted (host `btime` 1796311386 → 1796323764).
- Then the action of rule 16 ran in the ruled order, and each step returned rc 0: `c11-stop`, `c11-incident`, `c11-incident-copy` (SHA equal), `c10` (export rc 0) and `c12` (`COPY_VERIFIED`, backup equal).
- The clock-session refusal was shown with the production `BudgetWatchdog`, opened on a copy of the campaign: `ValueError: clock session changed across restart ('linux_btime:1796311386' -> 'linux_btime:1796323764'); failing closed …`.

So rule 16 keeps "export what exists". The incident tar and the pre-collect snapshot are extra copies; neither is the export path.

Engineering evidence only (guardrail 8): amd64 under emulation, the T3 fake vLLM, faked preflight hardware.

## Two kinds of restart

| Restart | Kernel | Clock session | Seen here |
|---|---|---|---|
| `docker restart p1-p2-dryrun` (container only) | same: boot id `a5fb3263…` before and after, `uptime` 3:16 | unchanged (`linux_btime` comes from `/proc/stat`, `_resolve_clock_session_id` in `src/paper1/nvidia_runtime.py`) | observed (boot id, uptime); no budgeted stage was run after it, so "no refusal" is inferred from the code |
| Docker Desktop quit and reopen (VM reboot, like O-1) | new: boot id `7efaf6d8…`, `btime` 1796323764, `uptime` 0 min | changed → every budgeted stage refuses | observed (probe) |

On RunPod, a pod restart that keeps its host is the first kind, and a host reboot is the second. Rule 16 applies the same action to both.

## Steps (in order; `c2-outcome.txt`, `steps/*.gz`, `pod-logs/p2-logs-c2.tgz`)

| # | Step | rc | Result |
|---|---|---|---|
| 0 | `docker restart` | — | boot id unchanged (container-only restart) |
| 0b | Docker Desktop quit, backend hung, stopped by PID, reopened; `docker start p1-p2-dryrun` | — | new boot id and `btime` |
| 1 | `c9-run` (C11 step 2, the one resume) then `wait c9` | 0 / **3** | collect refused with `AUTH_IS_NONE: condition: auth is None`. The B1 campaign is complete, so its main authorization is consumed. The refusal comes before the watchdog opens, so this step does not show the clock-session refusal. `verify` rc 0; ledger `CAPTURE_COMPLETE`, 3 COMPLETE |
| 1b | probe `clock_session_probe.py` on a copy | **4** | `BudgetWatchdog` refused: `clock session changed across restart …; failing closed`. Afterwards the copy was deleted. The real campaign directory was only read |
| 2 | `c11-stop` | 0 | stop-owned rc 0, port 8000 free |
| 3 | `c11-incident` | 0 | verify rc 0; `/workspace/exports/incident-20261203.tar` and its SHA-256 |
| 4 | `c11-incident-copy` | 0 | SHA equal on pod and Mac (`~/paper1-results/nvidia-campaign-v4-pilot-p2-dryrun-c2-2026-12-03/incident-20261203/`, marker `INCIDENT_COPY_NOT_EXPORT`) |
| 5 | `c10` | 0 | stop-owned rc 0; export rc 0; `archive_sha256` `782a0793…ceda5` |
| 6 | `c12` | 0 | `COPY_VERIFIED`; the backup and the pod's `archive_sha256` are equal |

## Setup and substitutions

- Container `p1-p2-dryrun` (image config `303d9905ce9f`), guard present, scripts of the B1 bundle (`161ab43`), Mac driver at HEAD.
- `P2_DRYRUN_ROOT=/workspace/campaigns-a4b`, `P2_DIR=~/paper1-builds/p2-dryrun-2026-12-03/mac-c2` (a copy of the B1 Mac folder, so `sign4.ok` and `snapshot.ok` are the B1 ones).
- `P2_BALANCE` and `P2_SUPERVISOR_CONFIRM` were unset. The balance prompts were not reached: `c9-run`, `c10`, `c11-*` and `c12` take no balance.
- The B1 pod logs were moved to `/workspace/p2-logs-b1` before this run, so the C2 logs are separate.
- The probe (step 1b) is a dry-run instrument, not a rental-day step. It opens the same class that `collect` and `estimate` open, with the B1 collect caps (56 000 s, 35 USD).

## Not verified

- A restart **during** a running stage. The campaign here was complete; the refusal of a mid-collect resume is inferred from the probe and from O-1 (estimate refused at its start).
- A container-only restart followed by a budgeted stage (see the table above).
- A RunPod host reboot, and whether RunPod's restart keeps the host.
