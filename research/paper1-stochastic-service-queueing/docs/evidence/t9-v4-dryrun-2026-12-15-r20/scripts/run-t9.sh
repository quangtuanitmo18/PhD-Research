#!/bin/bash
# T9 on the v4 image (sheet docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md §3), on the pod, from tmux.
# Round-20 version (reviewer round-20 ruling B.3, B.4, C.0 (a) 4): a copy of docs/evidence/t9-v4-dryrun-2026-12-15/
# scripts/run-t9.sh (that set stays as the evidence of its Mac dry-run) with three changes: S4's log names the
# basetemp of the three below-marker files and its disk; S5 adds --rehearse-dev (the DEV rehearsal of the operator
# sheet, section D.1); S8's spool check compares the _close units with the sheet's expected count per campaign.
# Order (reviewer round-19 ruling B.4): S3 short Linux tests, S4 D4/D3 + the three files added after 2026-11-30,
# S5 the R2 three-campaign chain (S5a inside it), S6 runtime_sha256 per campaign, S8 session states, admission
# defects and spools, then a bounded wait for the Mac's S7 (spool pull), then S9 the 2k chain and the estimate
# scenarios. Writes /workspace/t3-evidence/rc last; after-t9.sh waits for it. No ulimit here (the harness raises
# its own soft limit). Steps run serially: every fake-engine step uses port 8000.
#
# Every line of tests/in_image_suite.txt is one pytest file of a pytest line below (no more, no less), and S5 is
# the sheet's S5 command (gap G-c): tests/test_in_image_suite.py and tests/test_t9_v4_scripts.py check both.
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
S=/workspace/t3/docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts
H=/opt/paper1-harness-venv/bin/python
S7_WAIT_S=${S7_WAIT_S:-1800}  # S7 (Mac) gets at most 30 min of pod time before S9 starts anyway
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

# S5 + S5a. The R2 three-campaign chain on the fake engine to FINAL export (sheet S5 command, gap G-c). At the
# forced DEV stall the driver runs stop-owned, the negative GPU probe WITHOUT the stub (must refuse
# GPU_COMPUTE_PROCESS_OR_PROBE_FAILED, no record), then resolve-unconfirmed-stop WITH tests/t9/fake_nvidia_smi on PATH
# (a FAKE GPU answer; gap G-e). Nothing else sees the stub. --rehearse-dev (round-20 ruling C.0 (a) 4): between DEV
# freeze and DEV collect, the DEV rehearsal of the operator sheet (section D.1) under /workspace/rehearsal, with the
# C8R check (PASS -> DEV goes on; INCONCLUSIVE or NO_GO -> DEV stops, as the operator would stop and ask).
mkdir -p /workspace/r2-out
/workspace/t3-venv/bin/python -m tests.t3_fake_vllm.rehearsal_three_campaigns run /workspace/r2 /workspace/r2-out --all-planned-runs --lose-open-dev-selection-run --loss-request-infix measurement --topup OPEN-DEV/RHO092 --service-profile scenario --nvidia-smi-stub --rehearse-dev > "$EV/s5-driver.log" 2>&1
echo "rc=$?" > "$EV/rc-s5"
cp -p /workspace/r2/campaigns/nvidia-campaign-v4-dev/manifest/unconfirmed-stop-resolutions/*.json "$EV/r2/" 2>/dev/null
stamp s5_ended

# S6. runtime_sha256 per campaign, stable fields equal (gap G-d; must-show item 3)
$H -m tests.t3_fake_vllm.t9_v4_post_checks runtime-sha /workspace/r2/campaigns --out "$EV/r2/s6-runtime-sha.json" > "$EV/r2/s6-runtime-sha.log" 2>&1
echo "rc=$?" > "$EV/rc-s6"

# S8. Session states (no UNSEALED session in a COMPLETE run), admission defects per export, spools of every
# campaign on the pod (gap G-f; the Mac pulls them in S7)
$H -m tests.t3_fake_vllm.t9_v4_post_checks session-states /workspace/r2-out/session-status.jsonl --out "$EV/r2/s8-session-states.json" > "$EV/r2/s8-session-states.log" 2>&1
echo "rc=$?" > "$EV/rc-s8-sessions"
"$S/admission_check.sh" /workspace/r2 "$H" "$EV/r2/admission-defects.jsonl" > "$EV/r2/admission-check.log" 2>&1
echo "rc=$?" > "$EV/rc-s8-admission"
$H -m tests.t3_fake_vllm.t9_v4_post_checks spool /workspace/r2 --outcomes /workspace/r2-out/outcomes.jsonl --out "$EV/r2/s8-spool.json" > "$EV/r2/s8-spool.log" 2>&1
echo "rc=$?" > "$EV/rc-s8-spool"
stamp s8_ended

# S7 hand-over: the Mac's mr-mac.sh pulls /workspace/spool/<campaign> (the rental's path), so it points at the
# driver's spools; the Mac touches /workspace/S7_DONE. S9 starts at S7_DONE or after S7_WAIT_S, whichever is first.
ln -sfn /workspace/r2/spool /workspace/spool
touch /workspace/R2_DONE
t0=$(date -u +%s)
while [ ! -f /workspace/S7_DONE ] && [ $(( $(date -u +%s) - t0 )) -lt "$S7_WAIT_S" ]; do sleep 15; done
[ -f /workspace/S7_DONE ] && echo "S7 done after $(( $(date -u +%s) - t0 )) s" > "$EV/s7-wait.txt" \
  || echo "S7 NOT DONE within $S7_WAIT_S s; S9 started anyway" > "$EV/s7-wait.txt"
stamp s7_wait_ended

# S9. The 2k chain and the three estimate scenarios under --gate, campaigns on /workspace (sheet §15.1 of 2k)
/workspace/t3-venv/bin/pytest -q --tb=long -p no:cacheprovider -rfEs --gate --junitxml="$EV/junit.xml" --basetemp=/workspace/t3-tmp tests/test_t3_rental_day_chain.py tests/t3_fake_vllm/test_estimate_v4_chain_scenarios.py > "$EV/pytest.log" 2>&1
echo "rc=$?" > "$EV/rc-main"
stamp ended
{ for f in rc-s3-probe rc-s3-vllm rc-s3-unit rc-d4 rc-s4-new rc-s5 rc-s6 rc-s8-sessions rc-s8-admission rc-s8-spool rc-main; do
    printf '%s %s\n' "$f" "$(cat "$EV/$f" 2>/dev/null || echo missing)"; done; } > "$EV/rc"
