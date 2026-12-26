#!/bin/bash
# C6 [Pod] O07 qualify (GUIDE C6 with rev. 2 §7.2 caps: 19 800 s and ceil(19 800 / 3 600 x rate, 0.1) USD).
#   c6-qualify.sh prepare   stage + install + print the request (read: stage_scope qualify, 19800, USD, rate)
#   c6-qualify.sh sign      Sign 1: p1_sign_auth (real pod: typed confirmation P2_CONFIRM required)
#   c6-qualify.sh run       qualify (unattended, tmux c6, started by p2-mac.sh c6-run); the KV-cache watcher
#                           writes /workspace/p2-logs/c6-kv.txt from the first vLLM log (read-only)
# Needs P2_RATE (C1). Stop rule 3: any failure record -> paste qualification-failure.json, C11.
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?prepare|sign|run|kv-watch}
p2_start "c6-qualify-$sub"
p2_session
p2_need_rate
AUTH_REQ="${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify/authorization.request.json"
AUTH="${PAPER1_CAMPAIGN_DIR}/manifest/qualify-authorization.json"
case "$sub" in
prepare)
  p2_fake_engine qualify
  echo "qualify cap: ${P2_QUALIFY_S} s / ${P2_QUALIFY_USD} USD at ${P2_RATE} USD/h (rev. 2 §7.2: USD = ceil(19 800 / 3 600 x rate, 0.1))"
  p2_run python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" stage --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --scope qualify --release "${PAPER1_RELEASE_MANIFEST}" --max-seconds "${P2_QUALIFY_S}" --max-usd "${P2_QUALIFY_USD}" --hourly-rate-usd "${P2_RATE}" --output-dir "${PAPER1_CAMPAIGN_DIR}/manifest/prepared-qualify" || p2_stop "stage rc=$?; paste this log"
  python3 -c 'import importlib.util, os, pathlib; spec = importlib.util.spec_from_file_location("prep", os.environ["PAPER1_PREPARE_INPUTS_SCRIPT"]); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); mod.install_active_stage_manifest(pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]), campaign_id=os.environ["PAPER1_CAMPAIGN_ID"], stage_scope="qualify", candidate_stage_manifest=pathlib.Path(os.environ["PAPER1_CAMPAIGN_DIR"]) / "manifest" / "prepared-qualify" / "stage-manifest.json")' || p2_stop "install_active_stage_manifest rc=$?"
  cat "$AUTH_REQ"
  /usr/bin/python3 - "$AUTH_REQ" "$P2_QUALIFY_S" "$P2_QUALIFY_USD" "$P2_RATE" <<'P' || p2_stop "the request differs from the caps above; do not sign"
import json, sys
r = json.load(open(sys.argv[1])); s, u, rate = float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
ok = r.get("stage_scope") == "qualify" and r.get("max_seconds") == s and r.get("max_usd") == u and r.get("hourly_rate_usd") == rate
print("read: stage_scope", r.get("stage_scope"), "max_seconds", r.get("max_seconds"), "max_usd", r.get("max_usd"), "hourly_rate_usd", r.get("hourly_rate_usd"), "->", "as above" if ok else "DIFFERENT")
sys.exit(0 if ok else 1)
P
  p2_ok "request ready for Sign 1: qualify ${P2_QUALIFY_S} s / ${P2_QUALIFY_USD} USD at ${P2_RATE} USD/h; sign with p2-mac.sh c6-sign" ;;
sign)
  p2_helpers
  p2_confirm "SIGN qualify ${P2_QUALIFY_S} s ${P2_QUALIFY_USD} USD rate ${P2_RATE}"
  p1_sign_auth "$AUTH_REQ" "$AUTH" "$(p2_signer)" || p2_stop "p1_sign_auth failed"
  p2_ok "qualify authorization signed: $AUTH" ;;
run)
  [ -f "$AUTH" ] || p2_stop "no signed $AUTH"
  p2_fake_engine qualify
  setsid nohup bash "$P2_S/c6-qualify.sh" kv-watch > /dev/null 2>&1 < /dev/null &  # survives the end of the tmux session
  p2_run paper1ctl qualify --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --authorization "$AUTH"; rc=$?
  echo "qualify rc=$rc"
  F="${PAPER1_CAMPAIGN_DIR}/qualification/qualification-failure.json"
  [ "$rc" = 0 ] || p2_stop "qualify rc=$rc (stop rule 3); paste ${F} (cp to /workspace/p2-logs/), then C11"
  /usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print("status", d.get("status"), "main_allowed", d.get("main_allowed"))' "${PAPER1_CAMPAIGN_DIR}/qualification/qualification-report.json"
  p2_ok "qualify rc 0; read qualification-report.json; then Sign 2 (estimate)" ;;
kv-watch)  # read-only: the first vLLM logs of qualify, for the KV cache line (ruling 2026-12-03: read at the first vLLM
           # start of qualify, researcher present; below 104 000 tokens -> stop qualify and ask). Never a silent pass:
           # WAITING while it looks, OK or STOP when a line is read, STOP-AND-READ when the window ends without a line.
  out="$P2_LOGS/c6-kv.txt"; rcf="$P2_LOGS/c6-kv.rc"; rm -f "$rcf"
  window=1800
  if [ "$P2_DRYRUN" = 1 ] && [ -n "${P2_DRYRUN_KV_WINDOW_S:-}" ]; then
    window=$P2_DRYRUN_KV_WINDOW_S; echo "dry-run substitution: KV watch window ${window} s"
  fi
  echo "$(date -u +%FT%TZ) WAITING: KV: watching ${PAPER1_CAMPAIGN_DIR}/logs/vllm for ${window} s" > "$out"
  t_end=$(( $(date +%s) + window ))
  while [ "$(date +%s)" -lt "$t_end" ]; do
    sleep 30
    logs=$(ls "${PAPER1_CAMPAIGN_DIR}"/logs/vllm/*.log 2>/dev/null)
    [ -n "$logs" ] || continue
    # shellcheck disable=SC2086
    /usr/bin/python3 "$P2_S/p2_checks.py" kv $logs > "$out.tmp" 2>&1; rc=$?
    if [ "$rc" = 0 ]; then { date -u +%FT%TZ; cat "$out.tmp"; } > "$out"; rm -f "$out.tmp"; echo 0 > "$rcf"; exit 0; fi
    if grep -q "^STOP: KV: below" "$out.tmp"; then
      { date -u +%FT%TZ; cat "$out.tmp"; echo "STOP: KV: stop qualify now (Ctrl-C in tmux c6, or kill <qualify pid>) and ask"; } > "$out"
      rm -f "$out.tmp"; echo 3 > "$rcf"; exit 3
    fi
    { date -u +%FT%TZ; echo "WAITING: KV: $(tail -1 "$out.tmp" | sed 's/^STOP: KV: //')"; } > "$out"; rm -f "$out.tmp"
  done
  echo "$(date -u +%FT%TZ) STOP-AND-READ: KV: no 'GPU KV cache size' line in the vLLM logs within ${window} s of qualify start; read the first vLLM log of qualify by hand: below 104 000 tokens, or no line -> stop qualify and ask" >> "$out"
  echo 3 > "$rcf"; exit 3 ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
