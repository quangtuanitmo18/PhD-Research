#!/bin/bash
# Main-rental error branch (pod), as c11-error.sh of the pilot-2 rental with one change in `stop`:
#   mr-error.sh stop       stop-owned, the port-8000 check, then (a) for a FINAL or main campaign NO vLLM log line,
#                          (b) otherwise the filtered error tail of the newest vLLM log (mr_checks.py error-tail);
#                          in both cases the failure keys (run_id, status, reason, post_failure_checks only).
#   mr-error.sh resolve    resolve-unconfirmed-stop (only after the reviewer has read the evidence)
#   mr-error.sh incident   verify, sizes, the incident tar and its SHA-256
# Sample-size record 6D.12 item 5 governs over the filtered tail of 6D.2 b: a sealed campaign prints no vLLM line,
# no drain evidence and no bundle content.
# Operator note: `stop-owned` seals leftover sessions. A leftover SEAL_FAILED session blocks qualify for the life of
# that campaign; export never refuses and carries admission_evidence_defects (see the export result and stderr).
MR_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MR_CHECKS=${MR_CHECKS:-$MR_HERE/mr_checks.py}
MR_PY=${MR_PY:-/opt/paper1-harness-venv/bin/python}
[ -x "$MR_PY" ] || MR_PY=python3

mr_is_sealed() {  # true for a FINAL or main campaign (same rule as mr_checks.is_sealed_campaign)
  case "${MR_CAMPAIGN_ID:-}" in nvidia-campaign-v4-final*|nvidia-campaign-v4-main*) return 0 ;; *) return 1 ;; esac
}
mr_error_tail_or_nothing() {  # mr_error_tail_or_nothing <log>: nothing at all for a sealed campaign
  mr_is_sealed && return 0
  [ -n "${1:-}" ] && [ -f "$1" ] || return 0
  "$MR_PY" "$MR_CHECKS" error-tail "$1"
}
[ "${1:-}" = "--functions-only" ] && return 0 2>/dev/null

source "$MR_HERE/mr-lib.sh"
sub=${1:?stop|resolve|incident}
mr_start "error-$sub"
mr_session
case "$sub" in
stop)
  mr_run paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; rc=$?
  echo "stop-owned rc=$rc"
  free=$(/opt/paper1-harness-venv/bin/python -c 'from paper1.nvidia_runtime import port_is_free; print(port_is_free(8000))' 2>&1 | grep -v PyTorch | tail -1)
  echo "port 8000 free: $free"
  if mr_is_sealed; then
    echo "== sealed campaign: no vLLM log line is printed (6D.12 item 5)"
  else
    last=$(ls -t "${PAPER1_CAMPAIGN_DIR}"/logs/vllm/*.log 2>/dev/null | head -1)
    echo "== filtered error tail of ${last:-<no vLLM log>}"
    mr_error_tail_or_nothing "$last"
  fi
  echo "== failure keys"
  "$MR_PY" "$MR_CHECKS" failure-keys "${PAPER1_CAMPAIGN_DIR}" || echo "failure-keys failed (no ledger?)"
  echo "note: a leftover SEAL_FAILED session blocks qualify for the life of this campaign"
  [ "$rc" = 0 ] && [ "$free" = True ] || mr_stop "stop-owned rc=$rc, port free $free; paste this log; go to incident or the copy"
  mr_ok "stop-owned rc 0 and port 8000 free" ;;
resolve)
  mr_run paper1ctl resolve-unconfirmed-stop --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --operator "${MR_OPERATOR:?set MR_OPERATOR (the signer string)}"; rc=$?
  echo "resolve rc=$rc"
  grep -q NOTHING_TO_RESOLVE "$MR_LOGS/error-resolve.log" && mr_ok "NOTHING_TO_RESOLVE: nothing to do"
  [ "$rc" = 0 ] || mr_stop "resolve rc=$rc: STOP_ID_MISSING -> stop and report; LAUNCHER_LOCK_PRESENT -> mr-error.sh stop first"
  mr_ok "resolved; export again (next number)" ;;
incident)
  if mr_is_sealed; then
    mr_run paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only >/dev/null 2>&1; echo "verify rc=$? (output not shown for a sealed campaign)"
  else
    mr_run paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only; echo "verify rc=$?"
  fi
  du -sh "${PAPER1_CAMPAIGN_DIR}"; df -h /workspace | tail -1
  D=$(date -u +%Y%m%d); T="/workspace/exports/incident-${D}.tar"
  [ ! -e "$T" ] || mr_stop "$T exists"
  tar -cf "$T" -C "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_CAMPAIGN_ID}" && sha256sum "$T" | tee "$MR_LOGS/error-incident.sha256" || mr_stop "incident tar failed"
  mr_ok "incident copy $T; copy it (SHA must match), then backup" ;;
*) mr_stop "unknown sub-step $sub" ;;
esac
