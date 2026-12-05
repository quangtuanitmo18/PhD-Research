# Main-rental, pod side: sourced by mr-error.sh and the stage scripts (plan A2 Task 17, sample-size record 6D.11 item 18).
# Same pattern as p2-lib.sh of the pilot-2 rental (mr_* names, logs to /workspace/mr-logs/), campaign id from
# MR_CAMPAIGN_ID (validated). Never opens anything under the sealed part of a campaign.
set -o pipefail
MR_LOGS=${MR_LOGS:-/workspace/mr-logs}
MR_SPOOL_ROOT=${MR_SPOOL_ROOT:-/workspace/spool}
mkdir -p "$MR_LOGS" 2>/dev/null || true
MR_CAMPAIGN_RE='^nvidia-campaign-v4-(dev|dev-3b|final|main)([-a-z0-9]*)?$'

mr_start() {  # mr_start <step>: log to /workspace/mr-logs/<step>.log (appended) and to the caller
  MR_STEP=$1
  exec > >(tee -a "$MR_LOGS/$MR_STEP.log") 2>&1
  exec 3>&1
  echo "== $MR_STEP start $(date -u +%FT%TZ) host $(hostname)"
}
mr_ok() { echo "OK $MR_STEP: $*"; exit 0; }
mr_stop() { echo "STOP: $MR_STEP: $*"; exit 3; }
mr_run() { echo "\$ $*" >&3; "$@"; }  # print to the log, then run

mr_campaign_check() {
  [[ "${MR_CAMPAIGN_ID:-}" =~ $MR_CAMPAIGN_RE ]] || mr_stop "MR_CAMPAIGN_ID '${MR_CAMPAIGN_ID:-}' does not match $MR_CAMPAIGN_RE"
}

mr_session() {  # every pod step opens its shell this way
  set +u
  mr_campaign_check
  # shellcheck disable=SC1091
  source /etc/profile.d/paper1-env.sh
  export PAPER1_CAMPAIGN_ID="$MR_CAMPAIGN_ID"
  cd /opt/paper1 && source environment/nvidia/session.env || mr_stop "session.env failed to source"
  export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
  [ -n "${PAPER1_RELEASE_MANIFEST:-}" ] || mr_stop "PAPER1_RELEASE_MANIFEST empty after session.env"
  export MR_SPOOL_DIR="$MR_SPOOL_ROOT/$MR_CAMPAIGN_ID"
}
