#!/bin/bash
# C8 [Pod] O09: operator cost approval, candidate-main, approvals, main authorization, freeze (GUIDE C8 with
# rev. 2 §7.2: collect 56 000 s / 35 USD; §7.3 rule 3: elapsed since C1 <= 32 053 s, else no approval).
#   c8-main.sh prepare     1.3 x plan check, ETA check again; prints the cost approval to be signed (writes nothing)
#   c8-main.sh sign-cost   Sign 3a: writes operator-cost-approval.json (typed confirmation), candidate-main, prints
#                          approvals.request.json and the candidate run count (26)
#   c8-main.sh sign        Sign 3b: p1_sign_approvals (two statements, real pod: /workspace/p2-logs/c8-statements.txt)
#                          and p1_sign_auth for the main authorization (typed confirmation)
#   c8-main.sh freeze      paper1ctl freeze; prints the feasibility report
# Needs P2_RATE and P2_C1_EPOCH (pod creation time recorded at C1).
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?prepare|sign-cost|sign|freeze}
p2_start "c8-main-$sub"
p2_session
p2_need_rate
COST="${PAPER1_CAMPAIGN_DIR}/manifest/operator-cost-approval.json"
OUT="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-main"
elapsed_check() {
  [ -n "${P2_C1_EPOCH:-}" ] || p2_stop "P2_C1_EPOCH (pod creation time from C1) is not set"
  /usr/bin/python3 "$P2_S/p2_checks.py" elapsed "$P2_C1_EPOCH" || p2_stop "elapsed since C1 is over 1.3 x plan (32 053 s): do not authorize collect; report (rev. 2 §7.3 rule 3)"
}
case "$sub" in
prepare)
  elapsed_check
  /usr/bin/python3 "$P2_S/p2_checks.py" spend "$P2_RATE" "$P2_C1_EPOCH" || p2_stop "whole-rental stop reached (27.4 h x rate spent)"
  /usr/bin/python3 "$P2_S/p2_checks.py" eta "${PAPER1_CAMPAIGN_DIR}/estimate.json" "$P2_RATE" || p2_stop "collect ETA over 0.7 x the authorization; stop and ask before freeze"
  [ ! -e "$COST" ] || p2_stop "$COST exists already (open(..., 'x') would refuse); paste its content"
  echo "cost approval to sign: max_seconds ${P2_COLLECT_S}.0, max_usd ${P2_COLLECT_USD}.0, hourly_rate_usd ${P2_RATE}, approved_by '$(p2_signer)'"
  p2_ok "Sign 3 may start: elapsed within 1.3 x plan, ETA within limits; sign with p2-mac.sh c8-sign-cost" ;;
sign-cost)
  elapsed_check
  p2_confirm "APPROVE collect ${P2_COLLECT_S} s ${P2_COLLECT_USD} USD rate ${P2_RATE}"
  P2_SIGNER_NOW="$(p2_signer)" python3 - <<P || p2_stop "writing the cost approval failed"
import json, os
path = os.path.join(os.environ["PAPER1_CAMPAIGN_DIR"], "manifest", "operator-cost-approval.json")
payload = {"schema_version": "paper1-nvidia-cost-approval-v1", "campaign_id": os.environ["PAPER1_CAMPAIGN_ID"],
           "max_seconds": float(${P2_COLLECT_S}), "max_usd": float(${P2_COLLECT_USD}), "hourly_rate_usd": float(${P2_RATE}), "operator_cost_approved": True, "approved_by": os.environ["P2_SIGNER_NOW"]}
with open(path, "x", encoding="utf-8") as fh:
    fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
print(path)
P
  p2_fake_engine qualify
  p2_run python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" candidate-main --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --cost-approval "$COST" --output-dir "$OUT" || p2_stop "candidate-main rc=$?; paste this log"
  cat "$OUT/approvals.request.json"
  # candidate-main.json carries no run list (found in the dry-run, D-7): print what it binds, and the run table of
  # the contract the release pins (26 runs, 17 300 completions)
  /usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("candidate-main.json:", {k: d.get(k) for k in ("schema_version","contract_mode","max_seconds","max_usd","hourly_rate_usd")}, "capacities_rps", d["scenario_freeze"].get("capacities_rps"), "open-loop schedules", len(d["scenario_freeze"].get("schedules") or {}))' "$OUT/candidate-main.json"
  /opt/paper1-harness-venv/bin/python -c 'from paper1.nvidia_contract import V4_PILOT_RUNS, V4_PILOT_COMPLETIONS; print("contract run table: runs", V4_PILOT_RUNS, "completions", V4_PILOT_COMPLETIONS)' 2>&1 | grep -v PyTorch
  p2_ok "cost approval written and candidate-main ready; read approvals.request.json and the lines above (26 runs), then p2-mac.sh c8-sign" ;;
sign)
  elapsed_check
  p2_helpers
  if [ "$P2_DRYRUN" = 1 ]; then
    R="T3 chain test (not a researcher signature)"; S="T3 chain test (no supervisor approval exists for this test campaign)"
    echo "dry-run substitution: test approval statements"
  else
    R=$(sed -n 1p "$P2_LOGS/c8-statements.txt" 2>/dev/null); S=$(sed -n 2p "$P2_LOGS/c8-statements.txt" 2>/dev/null)
    [ -n "$R" ] && [ -n "$S" ] || p2_stop "the two statements are missing (p2-mac.sh c8-sign writes them)"
  fi
  p2_confirm "SIGN main ${P2_COLLECT_S} s ${P2_COLLECT_USD} USD rate ${P2_RATE}"
  p1_sign_approvals "$OUT/approvals.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json" "$R" "$S" || p2_stop "p1_sign_approvals failed"
  p1_sign_auth "$OUT/main-authorization.request.json" "${PAPER1_CAMPAIGN_DIR}/manifest/main-authorization.json" "$(p2_signer)" || p2_stop "p1_sign_auth (main) failed"
  p2_ok "human-approvals.json and main-authorization.json signed; next p2-mac.sh c8-freeze" ;;
freeze)
  p2_fake_engine qualify
  p2_run paper1ctl freeze --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --approvals "${PAPER1_CAMPAIGN_DIR}/manifest/human-approvals.json"; rc=$?
  echo "freeze rc=$rc"
  /usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print({k: d.get(k) for k in ("timing","eta_upper_seconds","expected_total_seconds","expected_total_usd","share_of_max_seconds","share_of_max_usd","bound_sourced_runs","warnings")})' "${PAPER1_CAMPAIGN_DIR}/qualification/feasibility-report.json" 2>&1 | tail -1
  [ "$rc" = 0 ] || p2_stop "freeze refused rc=$rc; paste the 'freeze refused' line; no hand edit"
  p2_ok "freeze rc 0; read the feasibility report above (ADD §4); next the rehearsal C8R1" ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
