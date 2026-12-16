#!/bin/bash
EV=/workspace/t3-evidence; S=/workspace/t3/docs/evidence/t9-v4-dryrun-2026-12-15-r20/scripts; H=/opt/paper1-harness-venv/bin/python
cd /workspace/t3 || exit 2
export T3_PROJECT_ROOT=/opt/paper1 PYTHONPATH=/workspace/t3 PYTHONDONTWRITEBYTECODE=1
stamp() { date -u +%FT%TZ > "$EV/$1_utc"; }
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
