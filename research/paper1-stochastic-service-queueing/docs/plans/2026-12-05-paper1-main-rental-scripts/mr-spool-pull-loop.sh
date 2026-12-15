#!/bin/bash
# mr-spool-pull-loop.sh - P1 round 20, C.2 (1)(i); text of P1 02c6961 §10a (only this line changed). Not in the release.
# Start:  caffeinate -ims nohup ./mr-spool-pull-loop.sh >/dev/null 2>&1 &   (on mains power)
# Stop:   touch "$MR_DIR/spool-pull-loop.stop"   (or kill the PID in $MR_DIR/spool-pull-loop.lock/pid; never pkill -f)
set -u
: "${MR_DIR:?}" "${MR_HOST:?}" "${MR_PORT:?}"
export MR_DIR MR_HOST MR_PORT
HERE=$(cd "$(dirname "$0")" && pwd)
EVERY=${MR_PULL_EVERY_S:-7200}
LOG="$MR_DIR/spool-pull-loop.log"
LOCK="$MR_DIR/spool-pull-loop.lock"
mkdir "$LOCK" 2>/dev/null || { echo "STOP: a loop already holds $LOCK"; exit 3; }
echo $$ > "$LOCK/pid"
trap 'rm -f "$LOCK/pid"; rmdir "$LOCK"' EXIT
while [ ! -e "$MR_DIR/spool-pull-loop.stop" ]; do
  cid=$(cat "$MR_DIR/current-campaign" 2>/dev/null || true)
  if [ -n "$cid" ]; then
    out=$(MR_CAMPAIGN_ID="$cid" "$HERE/mr-mac.sh" spool-pull 2>&1); rc=$?
    printf '%s campaign=%s rc=%s\n%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$cid" "$rc" "$out" >> "$LOG"
    [ "$rc" = 0 ] || date -u +%Y-%m-%dT%H:%M:%SZ >> "$MR_DIR/ATTENTION-spool-pull-failed"
    case "$out" in *"FLOOR ACTION"*) date -u +%Y-%m-%dT%H:%M:%SZ >> "$MR_DIR/ATTENTION-floor-action" ;; esac
  fi
  sleep "$EVERY"
done
