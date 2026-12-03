#!/bin/bash
# C11 [Pod] the error branch (GUIDE C11, decided 2026-11-24; CHK §3). Present; decide within about 15 min.
#   c11-error.sh stop       step 1, always first: stop-owned, the port-8000 check (O4), the last 80 lines of the
#                           newest vLLM log (no prompts: vLLM runs without --enable-log-requests)
#   c11-error.sh resolve    resolve-unconfirmed-stop on the pilot (only after the reviewer has read the evidence when
#                           the stop was CLIENT_TIMEOUT_UNCONFIRMED, stop rule 7); NOTHING_TO_RESOLVE = nothing to do
#   c11-error.sh incident   step 4: verify, sizes, the incident tar and its SHA-256 (then p2-mac.sh c11-incident-copy)
# A resume (step 2) is the exact C9 command (p2-mac.sh c9-run) under the signed main authorization, once.
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?stop|resolve|incident}
p2_start "c11-$sub"
p2_session
case "$sub" in
stop)
  p2_run paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; rc=$?
  echo "stop-owned rc=$rc"
  free=$(/opt/paper1-harness-venv/bin/python -c 'from paper1.nvidia_runtime import port_is_free; print(port_is_free(8000))' 2>&1 | grep -v PyTorch | tail -1)
  echo "port 8000 free: $free"
  last=$(ls -t "${PAPER1_CAMPAIGN_DIR}"/logs/vllm/*.log 2>/dev/null | head -1)
  echo "== last 80 lines of ${last:-<no vLLM log>}"; [ -n "$last" ] && tail -n 80 "$last"
  [ "$rc" = 0 ] && [ "$free" = True ] || p2_stop "stop-owned rc=$rc, port free $free; paste this log; go to C11 step 4 (incident) or C13 after C12"
  p2_ok "stop-owned rc 0 and port 8000 free; paste this log for the C11 decision (resume once, or incident copy)" ;;
resolve)
  p2_run paper1ctl resolve-unconfirmed-stop --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --operator "$(p2_signer)"; rc=$?
  echo "resolve rc=$rc"; ls "${PAPER1_CAMPAIGN_DIR}/manifest/unconfirmed-stop-resolutions/" 2>/dev/null
  grep -q NOTHING_TO_RESOLVE "$P2_LOGS/c11-resolve.log" && p2_ok "NOTHING_TO_RESOLVE: nothing to do"
  [ "$rc" = 0 ] || p2_stop "resolve rc=$rc: STOP_ID_MISSING -> stop and report; LAUNCHER_LOCK_PRESENT -> c11-error.sh stop first; others -> paste"
  p2_ok "resolved: a new <n>.json; export again (C10, next number)" ;;
incident)
  p2_run paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only; echo "verify rc=$?"
  du -sh "${PAPER1_CAMPAIGN_DIR}"; df -h /workspace | tail -1
  D=$(date -u +%Y%m%d); T="/workspace/exports/incident-${D}.tar"
  [ ! -e "$T" ] || p2_stop "$T exists"
  tar -cf "$T" -C "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_CAMPAIGN_ID}" && sha256sum "$T" | tee "$P2_LOGS/c11-incident.sha256" || p2_stop "incident tar failed"
  p2_ok "incident copy $T; copy it with p2-mac.sh c11-incident-copy (SHA must match), then C12 backup and C13" ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
