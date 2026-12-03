#!/bin/bash
# p2-tmux.sh <session> <stage script> [sub-step]: start an unattended stage in tmux on the pod. The stage logs to
# /workspace/p2-logs/ itself; its exit code lands in /workspace/p2-logs/<session>.rc. P2_RATE and P2_C1_EPOCH are
# passed into the session explicitly (a running tmux server does not take the caller's environment).
name=${1:?session}; script=${2:?script}; sub=${3:-}
S=$(cd "$(dirname "$0")" && pwd)
mkdir -p /workspace/p2-logs
tmux has-session -t "$name" 2>/dev/null && { echo "STOP: tmux session $name exists already"; exit 3; }
rm -f "/workspace/p2-logs/$name.rc"
tmux new-session -d -s "$name" "P2_RATE='${P2_RATE:-}' P2_C1_EPOCH='${P2_C1_EPOCH:-}' P2_DRYRUN_CAMPAIGN_ROOT='${P2_DRYRUN_CAMPAIGN_ROOT:-}' P2_PRACTICE='${P2_PRACTICE:-}' bash $S/$script $sub; echo \$? > /workspace/p2-logs/$name.rc"
tmux ls
echo "OK tmux: $name started $(date -u +%FT%TZ) ($script $sub)"
