#!/bin/bash
# Typing session only (reviewer ruling 2026-12-03, A4; dry-run container, never a pod): restore a throw-away
# campaign root to a saved state, so that one sign step can be practised on it.
#   practice-restore.sh save <state>      tar the current dry-run root to /workspace/practice/<state>.tar
#   practice-restore.sh restore <state>   move the dry-run root aside (kept) and extract <state>.tar in its place
# The root is the dry-run switch P2_DRYRUN_CAMPAIGN_ROOT; the real campaign root /workspace/campaigns is refused.
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?save|restore}; state=${2:?state name}
p2_start "practice-$sub-$state"
[ "$P2_DRYRUN" = 1 ] || p2_stop "practice-restore exists only in the dry-run container"
p2_session
ROOT="${PAPER1_REMOTE_CAMPAIGN_ROOT:?}"
case "$ROOT" in /workspace/campaigns|/workspace/campaigns/) p2_stop "refused on the main dry-run root $ROOT";; esac
mkdir -p /workspace/practice; TAR="/workspace/practice/${state}.tar"
case "$sub" in
save)
  [ ! -e "$TAR" ] || p2_stop "$TAR exists"
  tar -cf "$TAR" -C "$(dirname "$ROOT")" "$(basename "$ROOT")" && sha256sum "$TAR" | tee "$TAR.sha256"
  p2_ok "saved $ROOT as $TAR" ;;
restore)
  [ -f "$TAR" ] || p2_stop "no $TAR"
  procs=$(ps -eo pid,args | grep -E 'paper1ctl|prepare-operator-inputs|nvidia_commands|vllm\.entrypoints' | grep -vE 'grep -E')
  [ -z "$procs" ] || p2_stop "a paper1 process is running: $procs"
  if [ -e "$ROOT" ]; then aside="/workspace/practice/aside-$(basename "$ROOT")-$(date -u +%Y%m%dT%H%M%SZ)"; mv "$ROOT" "$aside"; echo "moved aside: $aside"; fi
  tar -xf "$TAR" -C "$(dirname "$ROOT")" || p2_stop "extract failed"
  ls "$ROOT/${PAPER1_CAMPAIGN_ID}/manifest" | head -30
  p2_ok "restored $ROOT to state $state" ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
