# Pilot-2 rental day, pod side: sourced by every stage script (sheet docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md).
#
# - Opens the operator session exactly as GUIDE B1/C4 (profile, PAPER1_CAMPAIGN_ID, session.env, PAPER1_CAMPAIGN_DIR).
# - Logs each step to /workspace/p2-logs/<step>.log (outside the campaign directory) and ends with one verdict
#   line: "OK <step>: ..." or "STOP: <step>: <reason>; paste: <what>".
# - Dry-run guard (as run-t9.sh of T9): the substitutions of section "Dry-run substitutions" of the sheet are
#   switched on only when BOTH /paper1-local-runner (a read-only mount of the local runner) and
#   /workspace/P2_LOCAL_DRYRUN exist. Neither exists on a pod. Everything else is the same text.
set -o pipefail
P2_LOGS=/workspace/p2-logs
P2_T3=/workspace/t3
P2_S=$P2_T3/docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts
# Delegated signing (researcher in chat 2026-12-03, reviewer approval reported by the researcher): when the Mac passes
# P2_SIGNER_DELEGATE, that string is the signer, so the record names who actually signed.
P2_SIGNER_REAL="${P2_SIGNER_DELEGATE:-Nguyen Quang Tuan (quangtuanitmo18)}"
P2_HELPERS_SHA=ab8eeefa4c9778018063f40a74386cdc7f8adc35b4231688847472bc949aa4f8
P2_RELEASE_SHA=ea14a2cf18148ad6bd701077d59a1ad437800deab37de64dc7ce253bc3dc24ff
REV7B=a09a35458c702b33eeacc393d103063234e8bc28
REV3B=aa8e72537993ba99e69dfaafa59ed015b17504d1
mkdir -p "$P2_LOGS"

if [ -e /paper1-local-runner ] && [ -e /workspace/P2_LOCAL_DRYRUN ]; then P2_DRYRUN=1; else P2_DRYRUN=0; fi

p2_start() {  # p2_start <step>: log to /workspace/p2-logs/<step>.log (appended) and to the caller
  P2_STEP=$1
  exec > >(tee -a "$P2_LOGS/$P2_STEP.log") 2>&1
  exec 3>&1
  echo "== $P2_STEP start $(date -u +%FT%TZ) host $(hostname) dryrun=$P2_DRYRUN"
}
p2_ok() { echo "OK $P2_STEP: $*"; exit 0; }
p2_stop() { echo "STOP: $P2_STEP: $*"; exit 3; }
p2_run() { echo "\$ $*" >&3; "$@"; }  # print to the log, then run (the log shows every command with its flags)

p2_session() {  # GUIDE B1 + C4: every pod step opens its shell this way
  set +u
  # shellcheck disable=SC1091
  source /etc/profile.d/paper1-env.sh
  export PAPER1_CAMPAIGN_ID=nvidia-campaign-v4-pilot
  if [ -n "${P2_DRYRUN_CAMPAIGN_ROOT:-}" ] || [ "${P2_PRACTICE:-}" = 1 ]; then  # dry-run switches only
    [ "$P2_DRYRUN" = 1 ] || p2_stop "P2_DRYRUN_CAMPAIGN_ROOT / P2_PRACTICE are dry-run switches; refused here"
  fi
  if [ -n "${P2_DRYRUN_CAMPAIGN_ROOT:-}" ]; then
    export PAPER1_REMOTE_CAMPAIGN_ROOT="$P2_DRYRUN_CAMPAIGN_ROOT"
    echo "dry-run substitution: campaign root ${PAPER1_REMOTE_CAMPAIGN_ROOT}"
  fi
  cd /opt/paper1 && source environment/nvidia/session.env || p2_stop "session.env failed to source"
  export PAPER1_CAMPAIGN_DIR="${PAPER1_REMOTE_CAMPAIGN_ROOT}/${PAPER1_CAMPAIGN_ID}"
  [ -n "${PAPER1_RELEASE_MANIFEST:-}" ] || p2_stop "PAPER1_RELEASE_MANIFEST empty after session.env"
  if [ "$P2_DRYRUN" = 0 ]; then  # a pod never carries a dry-run switch
    unset T3_LOCAL_FAKE_HARDWARE FAKE_VLLM_SERVER_PKG FAKE_VLLM_REAL_PYTHON FAKE_VLLM_RECORD_DIR FAKE_VLLM_WRAPPER_LOG
  fi
}

p2_helpers() {  # GUIDE C4: check the sign helpers' SHA, then source them
  sha256sum /workspace/p1-sign-helpers.sh
  [ "$(sha256sum < /workspace/p1-sign-helpers.sh | cut -c1-64)" = "$P2_HELPERS_SHA" ] \
    || p2_stop "sign helpers SHA differs from ${P2_HELPERS_SHA:0:8}...; do not source; paste the sha256sum line"
  # shellcheck disable=SC1091
  source /workspace/p1-sign-helpers.sh
}

p2_need_rate() {  # the hourly rate recorded at C1, given by the Mac driver (P2_RATE); prints the caps of §7.2
  [ -n "${P2_RATE:-}" ] || p2_stop "P2_RATE (the hourly rate recorded at C1) is not set"
  eval "$(/usr/bin/python3 "$P2_S/p2_checks.py" caps "$P2_RATE")" || p2_stop "bad P2_RATE '$P2_RATE'"
}

p2_signer() { if [ "$P2_DRYRUN" = 1 ]; then echo "T3 chain test (not a researcher signature)"; else echo "$P2_SIGNER_REAL"; fi; }

p2_confirm() {  # p2_confirm "<exact phrase>": the researcher's typed confirmation (real pod; practice mode in the dry-run)
  if [ "$P2_DRYRUN" = 1 ] && [ "${P2_PRACTICE:-}" != 1 ]; then echo "typed confirmation: not asked (dry-run substitution)"; return 0; fi
  [ "${P2_CONFIRM:-}" = "$1" ] || p2_stop "typed confirmation missing or different; the researcher types exactly: $1"
  if [ "$P2_DRYRUN" = 1 ]; then echo "typed confirmation: matched (practice mode: the test signer is written)"; else echo "typed confirmation: matched"; fi
}

# ---- dry-run substitutions (only under the guard) -------------------------------------------------------
p2_fake_engine() {  # p2_fake_engine <qualify|estimate|other>: the T3 fake vLLM as tests/t3_fake_vllm/chain.py on Linux
  [ "$P2_DRYRUN" = 1 ] || return 0
  mkdir -p /workspace/p2-dryrun/record
  export T3_LOCAL_FAKE_HARDWARE=1
  export FAKE_VLLM_REAL_PYTHON="$PAPER1_UPSTREAM_PYTHON" FAKE_VLLM_SERVER_PKG="$P2_T3/tests/t3_fake_vllm/server_pkg"
  export FAKE_VLLM_RECORD_DIR=/workspace/p2-dryrun/record FAKE_VLLM_WRAPPER_LOG=/workspace/p2-dryrun/record/wrapper-calls.jsonl
  export PYTHONPATH="$P2_T3/tests/t3_fake_vllm/site"
  case "$1" in  # chain.SERVICE_TIME_ENV for qualify (and init/preflight/freeze); SERVICE_TIME_ESTIMATE_ENV otherwise
    estimate) export FAKE_VLLM_BASE_MS=200 FAKE_VLLM_PER_TOKEN_MS=10 ;;
    *) export FAKE_VLLM_BASE_MS=20 FAKE_VLLM_PER_TOKEN_MS=1 ;;
  esac
  echo "dry-run substitution: fake vLLM (service ${FAKE_VLLM_BASE_MS} ms + ${FAKE_VLLM_PER_TOKEN_MS} ms/token), T3_LOCAL_FAKE_HARDWARE=1"
}
