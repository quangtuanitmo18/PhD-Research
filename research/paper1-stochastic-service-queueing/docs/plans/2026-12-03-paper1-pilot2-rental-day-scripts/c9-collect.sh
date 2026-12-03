#!/bin/bash
# C9 [Pod] O10 the pilot collect (GUIDE C9; rev. 2 §5, §7.2: 56 000 s / 35 USD; §8 row 11). Unattended, tmux c9.
#   c9-collect.sh check   the pre-C9 check (GUIDE "Kiểm trước C9"): ETA <= 0.7 x the remaining collect authorization
#   c9-collect.sh run     collect, then (after collect has exited) verify --measurement-only
# Stop rule 13: while collect runs nothing else touches the campaign directory; p2-mac.sh status reads only tmux
# and /workspace/p2-logs. rc 2 CAMPAIGN_NOT_COMPLETE with a PARTIAL run is O2, not a code error.
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?check|run}
p2_start "c9-collect-$sub"
p2_session
p2_need_rate
case "$sub" in
check)
  /usr/bin/python3 "$P2_S/p2_checks.py" pre-c9 "${PAPER1_CAMPAIGN_DIR}/estimate.json" "$P2_RATE" "${PAPER1_CAMPAIGN_DIR}"; exit $? ;;
run)
  p2_fake_engine estimate
  if [ "$P2_DRYRUN" = 1 ]; then  # dry-run substitution: the reduced pilot collect of T3 (target override hook only)
    IDS="${PAPER1_CAMPAIGN_ID}-main7b-OPEN-DEV-RHO040-NATURAL_EOS-seed11,${PAPER1_CAMPAIGN_ID}-main7b-CL-MIX1-K04-NATURAL_EOS-seed11,${PAPER1_CAMPAIGN_ID}-external3b-OPEN-DEV-3B-RHO075-NATURAL_EOS-seed11"
    p2_run env PYTHONPATH="$P2_T3:$PYTHONPATH" /opt/paper1-harness-venv/bin/python -m tests.t3_fake_vllm.reduced_collect "${PAPER1_REMOTE_CAMPAIGN_ROOT}" "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" "${PAPER1_RELEASE_MANIFEST}" "$IDS" 22 20; rc=$?
  else
    p2_run paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --manifest "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; rc=$?
  fi
  echo "collect rc=$rc $(date -u +%FT%TZ)"
  p2_run paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --measurement-only; v=$?
  echo "verify rc=$v"
  /usr/bin/python3 -c 'import json,sys,collections; d=json.load(open(sys.argv[1])); print("ledger state", d.get("state"), dict(collections.Counter(r.get("status") for r in d["runs"].values())), "stop_reason", d.get("stop_reason"))' "${PAPER1_CAMPAIGN_DIR}/manifest/campaign-ledger.json"
  [ "$rc" = 0 ] || p2_stop "collect rc=$rc: read the ledger (O2-O4); 'collect failed: ...' or a FAILED run -> C11 tree; paste c9-collect-run.log, campaign-ledger.json, budget-usage.json"
  p2_ok "collect rc 0, verify rc $v; next C10" ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
