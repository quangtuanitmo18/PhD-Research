#!/bin/bash
# REDUCED T9 for image 084c5cc5 (release 67d562f3, 12-block qualify), on the pod, from tmux (reviewer round 35 A;
# sheet docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md §3.2). A reduced mode beside the full run-t9.sh (round-26
# set, unchanged): S3 and S4 are run-t9.sh's lines verbatim (A.2: the full in-image suite of the pod, with
# test_t3_final_qualify_v4.py); then only the DEV chain of the R2 driver (A.3): init -> preflight -> qualify 12 blocks
# -> estimate -> candidate-main and freeze with the pilot-2 timing prior -> S5r (6-run set) -> rehearsal-check
# (t9_reduced_dev.py, the full S5's options). Not run: DEV collect, DEV-3B, top-up, FINAL, S6-S8 and the S7 spool
# hand-over (no collect, no spool), S9 (not rerun, round 35 B.5). The checks of the pass conditions (qualify
# QUALIFIED, 144 rows, 134 starts, per-model time; rehearsal-check all true) run here; host-screen and the B.2 export
# checks run on the Mac (t9-mac-reduced.sh mac-steps). Writes /workspace/t3-evidence/rc last; the round-26
# after-t9.sh (unchanged) waits for it, packs, and stops the container if the Mac does not copy within 60 min.
#
# Real hardware only (A4). Faked hardware is set only for the local dry-run in the image container on the Mac:
# it needs both the /paper1-local-runner mount and /workspace/T9_LOCAL_DRYRUN; neither exists on a pod, and the
# seam refuses the switch on a pod anyway (tests/test_local_fake_hardware_guard.py).
if [ -e /paper1-local-runner ] && [ -e /workspace/T9_LOCAL_DRYRUN ]; then
  export T3_LOCAL_FAKE_HARDWARE=1
else
  unset T3_LOCAL_FAKE_HARDWARE
fi
sleep 30  # F1: let the launching SSH session close before any preflight probes the listeners
EV=/workspace/t3-evidence; mkdir -p "$EV/r2"
S=/workspace/t3/docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts
H=/opt/paper1-harness-venv/bin/python
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
stamp() { date -u +%FT%TZ > "$EV/$1_utc"; }
echo "shell nofile soft $(ulimit -Sn) hard $(ulimit -Hn)" > "$EV/shell-ulimit.txt"
env | grep '^T3_' > "$EV/t3-env.txt"; echo "T3_LOCAL_FAKE_HARDWARE=${T3_LOCAL_FAKE_HARDWARE:-<unset>}" >> "$EV/t3-env.txt"
command -v nvidia-smi > "$EV/nvidia-smi-on-path.txt" 2>&1 || echo "no nvidia-smi on PATH" > "$EV/nvidia-smi-on-path.txt"
stamp started

# S3. Linux-only short tests: the pass2d probe set (it probes /workspace on purpose), the two in-image vLLM source
# tests with the image's upstream Python (gap G-b), and the after-T9 unit set (container disk).
PYTHONPATH=/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --junitxml="$EV/s3-probe-junit.xml" --basetemp=/workspace/t3-tmp-probe tests/test_nvidia_preflight_pass2d.py -k "cgroup_cpu_accounting or workspace_disk_probe or listening_sockets or default_mounts" > "$EV/s3-probe.log" 2>&1
echo "rc=$?" > "$EV/rc-s3-probe"; rm -rf /workspace/t3-tmp-probe
PAPER1_UPSTREAM_PYTHON=/usr/bin/python3 PYTHONPATH=/workspace/t3:/workspace/t3/tests /workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --junitxml="$EV/s3-vllm-junit.xml" --basetemp=/root/t3-tmp-s3 tests/test_nvidia_preflight_pass2d.py -k in_image_vllm > "$EV/s3-vllm.log" 2>&1
echo "rc=$?" > "$EV/rc-s3-vllm"
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rA --junitxml="$EV/s3-unit-junit.xml" --basetemp=/root/t3-tmp-s3u tests/test_signal_controlled_stop.py tests/test_lifecycle_server_stop.py -k "signal_mid_command or sigkill or holding_the_port or handler_raises" > "$EV/s3-unit.log" 2>&1
echo "rc=$?" > "$EV/rc-s3-unit"
stamp s3_ended

# S4. D4 and D3 tests on the container disk (five tests carry basetemp_disk("local")), then the three files added
# after the 2026-11-30 scripts under --gate on /workspace (they run init, preflight and qualify like S5).
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --junitxml="$EV/d4-junit.xml" --basetemp=/root/t3-tmp-d4 tests/test_d4_r3_sweep.py tests/test_d4_budget_writer.py tests/test_d4_watchdog_persist.py tests/test_d4_crash_resume.py tests/test_d4_send_path.py tests/test_d4_o4_confirmed_timeout.py tests/test_d4_signals.py tests/test_d4_readers.py tests/test_d4_interrupt_race.py tests/test_d4_closed_loop_stop.py tests/test_d3_capacity_reason_order.py > "$EV/d4-pytest.log" 2>&1
echo "rc=$?" > "$EV/rc-d4"
# ruling B.4: the log names the basetemp of the three files and the disk it is on (confirm /workspace in the dry-run)
{ echo "basetemp /workspace/t3-tmp-s4 (tests/test_t3_final_qualify_v4.py tests/test_q44_replacement_installed_layout.py tests/test_v4_final_collect_model_freeze.py)"
  findmnt -T /workspace -o TARGET,SOURCE,FSTYPE 2>&1; df -h /workspace 2>&1 | tail -1; } > "$EV/s4-new.log"
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml="$EV/s4-new-junit.xml" --basetemp=/workspace/t3-tmp-s4 tests/test_t3_final_qualify_v4.py tests/test_q44_replacement_installed_layout.py tests/test_v4_final_collect_model_freeze.py >> "$EV/s4-new.log" 2>&1
echo "rc=$?" > "$EV/rc-s4-new"
stamp s4_ended

# S5-DEV (round 35 A.3). The DEV chain to rehearsal-check, with the full S5's options (pinned in t9_reduced_dev.py).
mkdir -p /workspace/r2-out
/workspace/t3-venv/bin/python "$S/t9_reduced_dev.py" /workspace/r2 /workspace/r2-out --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev > "$EV/s5-dev-driver.log" 2>&1
echo "rc=$?" > "$EV/rc-s5-dev"
stamp s5dev_ended

# Pass conditions on the pod (round 35 A): the DEV qualify report (copied into the evidence; the rehearsal export
# holds the same file, B.2) and the names (not contents) of its launch logs; qualify and rehearsal-check checks.
DEVC=/workspace/r2/campaigns/nvidia-campaign-v4-dev
cp -p "$DEVC/qualification/qualification-report.json" "$EV/r2/dev-qualification-report.json"
cp -p "$DEVC/qualification/feasibility-report.json" "$EV/r2/dev-feasibility-report.json" 2>/dev/null
ls -l --time-style=+%FT%TZ "$DEVC/logs/vllm" > "$EV/r2/dev-vllm-log-names.txt" 2>&1
$H "$S/t9_reduced_checks.py" qualify "$DEVC" /workspace/r2/record /workspace/r2-out/outcomes.jsonl --out "$EV/r2/qualify-check.json" > "$EV/r2/qualify-check.log" 2>&1
echo "rc=$?" > "$EV/rc-qualify-check"
$H "$S/t9_reduced_checks.py" rehearsal /workspace/r2-out/outcomes.jsonl --out "$EV/r2/rehearsal-check.json" > "$EV/r2/rehearsal-check.log" 2>&1
echo "rc=$?" > "$EV/rc-rehearsal-check"
sha256sum /workspace/rehearsal/exports/dev-rehearsal-001/* > "$EV/r2/rehearsal-export.sha256" 2>&1
stamp ended
{ for f in rc-s3-probe rc-s3-vllm rc-s3-unit rc-d4 rc-s4-new rc-s5-dev rc-qualify-check rc-rehearsal-check; do
    printf '%s %s\n' "$f" "$(cat "$EV/$f" 2>/dev/null || echo missing)"; done; } > "$EV/rc"
