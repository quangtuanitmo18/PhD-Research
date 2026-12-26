#!/bin/bash
# C7 [Pod] O08 estimate (GUIDE C7 with rev. 2 §7.2 caps: 21 600 s / 14 USD).
#   c7-estimate.sh prepare   stage + install + print the request (read: estimate, 21600, 14, rate)
#   c7-estimate.sh sign      Sign 2: p1_sign_auth (real pod: typed confirmation P2_CONFIRM required)
#   c7-estimate.sh run       estimate (unattended, tmux c7); prints capacity status per model
#   c7-estimate.sh check     the C7 check before freeze: collect ETA <= min(39 200 s, 24.5 USD / rate x 3 600 s)
# Stop rules 4-6 (UNRESOLVED, CAPACITY_REPLICATES_DISAGREE, CHECK_PROBE_HARD_OVERLOAD): stop, copy the evidence, report.
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?prepare|sign|run|check}
p2_start "c7-estimate-$sub"
p2_session
p2_need_rate
AUTH_REQ="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate/authorization.request.json"
AUTH="${PAPER1_CAMPAIGN_DIR}/manifest/estimate-authorization.json"
case "$sub" in
prepare)
  p2_fake_engine qualify
  echo "estimate cap: ${P2_ESTIMATE_S} s / ${P2_ESTIMATE_USD} USD at ${P2_RATE} USD/h (rev. 2 §7.2)"
  p2_run python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope estimate --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${P2_ESTIMATE_S}" --max-usd "${P2_ESTIMATE_USD}" --hourly-rate-usd "${P2_RATE}" --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-estimate" || p2_stop "stage rc=$?; paste this log"
  python3 -c 'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="estimate", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]) / "manifest" / "prepared-estimate" / "stage-manifest.json")' || p2_stop "install_active_stage_manifest rc=$?"
  cat "$AUTH_REQ"
  /usr/bin/python3 - "$AUTH_REQ" "$P2_ESTIMATE_S" "$P2_ESTIMATE_USD" "$P2_RATE" <<'P' || p2_stop "the request differs from the caps above; do not sign"
import json, sys
r = json.load(open(sys.argv[1])); s, u, rate = float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
ok = r.get("stage_scope") == "estimate" and r.get("max_seconds") == s and r.get("max_usd") == u and r.get("hourly_rate_usd") == rate
print("read: stage_scope", r.get("stage_scope"), "max_seconds", r.get("max_seconds"), "max_usd", r.get("max_usd"), "hourly_rate_usd", r.get("hourly_rate_usd"), "->", "as above" if ok else "DIFFERENT")
sys.exit(0 if ok else 1)
P
  p2_ok "request ready for Sign 2: estimate ${P2_ESTIMATE_S} s / ${P2_ESTIMATE_USD} USD at ${P2_RATE} USD/h; sign with p2-mac.sh c7-sign" ;;
sign)
  p2_helpers
  p2_confirm "SIGN estimate ${P2_ESTIMATE_S} s ${P2_ESTIMATE_USD} USD rate ${P2_RATE}"
  p1_sign_auth "$AUTH_REQ" "$AUTH" "$(p2_signer)" || p2_stop "p1_sign_auth failed"
  p2_ok "estimate authorization signed: $AUTH" ;;
run)
  [ -f "$AUTH" ] || p2_stop "no signed $AUTH"
  p2_fake_engine estimate
  p2_run paper1ctl estimate --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "$AUTH" --release "${PAPER1_RELEASE_MANIFEST}"; rc=$?
  echo "estimate rc=$rc"
  for m in main7b external3b; do
    /usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(sys.argv[2], "status", d.get("status"), "lambda_cap_hat_rps", d.get("lambda_cap_hat_rps"), "replicate_relative_diff", d.get("replicate_relative_diff"), "share_time_at_k", [r.get("share_time_at_k") for r in d.get("replicates") or []], "probe reasons", [p.get("reasons") for p in d.get("probes") or []])' "${PAPER1_CAMPAIGN_DIR}/qualification/capacity-$m.json" "$m" 2>&1 | tail -1
  done
  if [ "$rc" != 0 ]; then
    cp "${PAPER1_CAMPAIGN_DIR}/qualification/estimate-failure.json" "${PAPER1_CAMPAIGN_DIR}"/qualification/capacity-*.json "$P2_LOGS/" 2>/dev/null
    { cat /sys/fs/cgroup/cpu.stat 2>/dev/null || cat /sys/fs/cgroup/cpu/cpu.stat; } > "$P2_LOGS/c7-cpu.stat"
    p2_stop "estimate rc=$rc (stop rules 4-6: UNRESOLVED / CAPACITY_REPLICATES_DISAGREE / CHECK_PROBE_HARD_OVERLOAD: no rerun); paste /workspace/p2-logs/estimate-failure.json, capacity-*.json, c7-cpu.stat; then C11"
  fi
  p2_ok "estimate rc 0, estimate.json written; next p2-mac.sh c7-check" ;;
check)
  /usr/bin/python3 "$P2_S/p2_checks.py" eta "${PAPER1_CAMPAIGN_DIR}/estimate.json" "$P2_RATE"; exit $? ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
