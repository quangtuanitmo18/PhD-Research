#!/bin/bash
# Pilot-2 rental day: the Mac driver (sheet docs/plans/2026-12-03-paper1-pilot2-rental-day-sheet-plan.md).
# Every command of the rental day is in this file or in the pod-side stage scripts next to it, so the real pod and
# the dry-run in the image-2k container execute the same text (renting rule of 2026-11-30). Pod steps go over
# non-interactive SSH; each pod script opens its own operator session (GUIDE B1/C4) and logs to /workspace/p2-logs/.
#
# Usage: p2-mac.sh <step> [args]         (steps in day order; the sheet gives acceptance and stop rules)
#   c0 <rate listed now>    Mac release check; typed balance >= 19 h x rate; typed "supervisor e-mail sent" (needs P2_TIER)
#   c1 <rate> <created-utc> [<data center>] [<host id>]   records the C1 values (with P2_TIER) in $P2_DIR/c1.env;
#                           prints the MCP create request
#   bundle                  tests bundle (tests, analysis, configs, sign helper, N7 tool, lag_probe, these scripts)
#   c2                      SSH check; B6: receipt, sign helpers, bundle copied, SHA-checked, extracted to /workspace/t3
#   c3                      host checks                         c4 / wait c4      preparation (unattended)
#   c5 / c5-retry           init + preflight (tmux; no SSH during preflight)
#   l1                      L1 a-e with the rev. 2 §1 acceptance
#   c6-prepare | c6-sign | c6-run | kv        qualify (Sign 1), unattended run, KV line of the first vLLM log
#   c7-prepare | c7-sign | c7-run | c7-check  estimate (Sign 2), unattended run, ETA check
#   c8-prepare | c8-sign-cost | c8-sign | c8-freeze   Sign 3 (1.3 x plan check, cost approval, approvals, freeze)
#   c8r1 c8r2 c8r3 c8r3b c8r4 c8r5            rehearsal on the pod;   c8r6 c8r7 c8r8 c8r9   rehearsal on the Mac
#   sign4                   Sign 4, the go for C9: typed balance >= 19 h x rate, typed phrase
#   c8s-snapshot            pre-collect safety snapshot (A1): pod tar, copy to the Mac, SHA-256 on both sides
#   c9-check | c9-run       pre-C9 check; collect (unattended; refused without sign4 and c8s-snapshot)
#   status | spend          read-only: tmux + /workspace/p2-logs only | elapsed and spend since C1; both take a typed balance
#   c10 [name]              stop-owned + export;  c11-stop | c11-resolve | c11-incident | c11-incident-copy (error branch)
#   c12                     copy, verify-copy, backup;   c13   terminate (printed action);   post   D2 steps on the export
#   wait <session> [first-wait-s]             wait for an unattended stage's rc file
#   practice-save <state> | practice-restore <state>   typing session only (dry-run container, P2_PRACTICE=1)
# Balance (ruling A2): read on the RunPod billing page by the researcher and typed when asked (or given as
#      P2_BALANCE=<usd> on the command line in the dry-run only: outside it P2_BALANCE and P2_SUPERVISOR_CONFIRM
#      are refused, B2); never read by a tool. Any read <= 4.6 h x rate is the whole-rental stop (tier addendum).
# Tier (tier addendum): P2_TIER=COMMUNITY (pilot 2) or SECURE (fallback after 3 days without Community stock); it is
#      recorded at C1 with the data center and the host id as conditions of the measurement.
# Dry-run switches (refused by the pod scripts on a pod): P2_DRYRUN_ROOT (another campaign root), P2_PRACTICE=1
#      (typing session: the real prompts are asked, the pod still writes the test signer).
# Env: P2_HOST, P2_PORT (ssh), P2_DIR (local folder for this rental), P2_NAME (rehearsal results name under
#      ~/paper1-results/rehearsal/), P2_RESULTS (pilot results name under ~/paper1-results/, default
#      nvidia-campaign-v4-pilot-pilot2), P2_BACKUP (C12 second copy), P2_KNOWN_HOSTS, P2_COMMIT (bundle).
set -uo pipefail
STEP=${1:?step}; shift
HERE=$(cd "$(dirname "$0")" && pwd)
P1=$(cd "$HERE/../../.." && pwd)                    # research/paper1-stochastic-service-queueing
SUB=docs/plans/2026-12-03-paper1-pilot2-rental-day-scripts
S=/workspace/t3/$SUB                                # the same scripts on the pod (from the bundle)
: "${P2_DIR:?set P2_DIR (local folder of this rental)}"; mkdir -p "$P2_DIR/pod"
PY_MAC=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
C0_RELEASE=ea14a2cf18148ad6bd701077d59a1ad437800deab37de64dc7ce253bc3dc24ff
CAMPAIGN=nvidia-campaign-v4-pilot
need_tier() {  # tier addendum: the cloud tier is named explicitly, never defaulted
  case "${P2_TIER:-}" in COMMUNITY|SECURE) ;; *) echo "STOP: set P2_TIER=COMMUNITY or P2_TIER=SECURE (tier addendum)"; exit 3;; esac
}
SIGNER="Nguyen Quang Tuan (quangtuanitmo18)"

ssh_pod() {  # never reads the Mac's stdin (-n), so typed or piped answers are left for the prompts (D-14)
  ssh -n -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="${P2_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}" -o ConnectTimeout=20 \
    -o ServerAliveInterval=30 -o BatchMode=yes -p "${P2_PORT:?}" -i "$HOME/.ssh/id_rsa" "root@${P2_HOST:?}" "$@"
}
ssh_pod_in() {  # the same, for the copies that send a file on stdin (GUIDE B6 style: cat > file)
  ssh -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="${P2_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}" -o ConnectTimeout=20 \
    -o ServerAliveInterval=30 -o BatchMode=yes -p "${P2_PORT:?}" -i "$HOME/.ssh/id_rsa" "root@${P2_HOST:?}" "$@"
}
RSYNC_SSH() { echo "ssh -o UserKnownHostsFile=${P2_KNOWN_HOSTS:-$HOME/.ssh/known_hosts} -o BatchMode=yes -p ${P2_PORT} -i $HOME/.ssh/id_rsa"; }
c1_env() {  # the values recorded at C1 (rate, creation time)
  [ -f "$P2_DIR/c1.env" ] || { echo "STOP: no $P2_DIR/c1.env: run p2-mac.sh c1 first"; exit 3; }
  # shellcheck disable=SC1091
  source "$P2_DIR/c1.env"
  ENVS="P2_RATE=$P2_RATE P2_C1_EPOCH=$P2_C1_EPOCH${P2_DRYRUN_ROOT:+ P2_DRYRUN_CAMPAIGN_ROOT=$P2_DRYRUN_ROOT}${P2_PRACTICE:+ P2_PRACTICE=$P2_PRACTICE}"
  if [ "${P2_DELEGATED:-}" = 1 ]; then ENVS="$ENVS P2_SIGNER_DELEGATE=$(printf %q "$P2_SIGNER_DELEGATE")"; fi
}
pod() { c1_env; ssh_pod "$ENVS bash $S/$1 ${2:-}" 2>&1 | tee "$P2_DIR/pod/${1%.sh}${2:+-$2}.out"; return "${PIPESTATUS[0]}"; }
pod_tmux() { c1_env; ssh_pod "$ENVS bash $S/p2-tmux.sh $1 $2 ${3:-}" 2>&1 | tee -a "$P2_DIR/pod/tmux-$1.out"; }
dryrun_pod() { ssh_pod 'test -e /paper1-local-runner && test -e /workspace/P2_LOCAL_DRYRUN' 2>/dev/null; }
spend() { c1_env; "$PY_MAC" "$HERE/p2_checks.py" spend "$P2_RATE" "$P2_C1_EPOCH"; }
caps() { c1_env; eval "$("$PY_MAC" "$HERE/p2_checks.py" caps "$P2_RATE")"; }
balance_gate() {  # balance_gate <c0|sign4|any> [rate]: the balance the researcher read on RunPod, typed (ruling A2)
  local rule=$1 rate=${2:-} b=${P2_BALANCE:-}
  if [ -z "$rate" ]; then c1_env; rate=$P2_RATE; fi
  [ -n "$b" ] || read -r -p "RunPod balance now, in USD, as shown on the billing page> " b
  echo "$(date -u +%FT%TZ) step $STEP rule $rule balance '$b' rate $rate" >> "$P2_DIR/balance-reads.log"
  "$PY_MAC" "$HERE/p2_checks.py" balance "$rule" "$b" "$rate"
}
practice_mode() {  # the typing session: real prompts against the dry-run container only
  [ "${P2_PRACTICE:-}" = 1 ] || return 1
  dryrun_pod || { echo "STOP: P2_PRACTICE=1 is only for the local dry-run container"; exit 3; }
  return 0
}
delegated() {  # delegated signing (researcher in chat 2026-12-03): Claude Code answers the sign prompts, and the
  # signer written on the pod is P2_SIGNER_DELEGATE, never the researcher's bare name
  [ "${P2_DELEGATED:-}" = 1 ] || return 1
  case "${P2_SIGNER_DELEGATE:-}" in *delegated*) return 0;; *) echo "STOP: P2_DELEGATED=1 needs P2_SIGNER_DELEGATE naming the delegation"; exit 3;; esac
}
no_prefill() {  # ruling 2026-12-03 (third) B2: outside the dry-run container the balance and the supervisor
  # confirmation are always typed. A prefilled variable is a dry-run switch: accepted only when the target answers
  # the dry-run guard; on a pod, or before one exists (C0, no P2_HOST), it is refused with a STOP naming it.
  local v
  for v in P2_BALANCE P2_SUPERVISOR_CONFIRM; do
    [ -n "${!v:-}" ] || continue
    if [ "$v" = P2_BALANCE ] && delegated; then echo "delegated: balance $P2_BALANCE given by Claude Code (read on RunPod)"; continue; fi
    if [ -n "${P2_HOST:-}" ] && [ -n "${P2_PORT:-}" ] && dryrun_pod; then
      echo "dry-run substitution: $v prefilled"
    else
      echo "STOP: $v is set; on a pod the balance and the supervisor confirmation are typed when asked. Run: unset $v"
      exit 3
    fi
  done
}
ask_phrase() {  # ask_phrase <phrase>: sets TYPED; real pod or practice mode only
  if delegated; then echo "DELEGATED: entered by Claude Code for $P2_SIGNER_DELEGATE: $1"; TYPED=$1; return 0; fi
  echo "Sign as $SIGNER. Read the request above, then type exactly:"; echo "  $1"
  read -r -p "> " TYPED
  [ "$TYPED" = "$1" ] || { echo "STOP: typed text differs; nothing signed"; exit 3; }
}
confirm_and_sign() {  # confirm_and_sign <phrase> <script> <sub>: the researcher types the phrase (real pod; practice mode)
  local phrase=$1 typed=""
  spend || { echo "STOP: the whole-rental stop applies; do not sign"; exit 3; }
  balance_gate any || { echo "STOP: the balance rule applies; do not sign"; exit 3; }
  if practice_mode; then
    echo "PRACTICE (dry-run container): the prompt is real; the pod writes the test signer, never your name"
    ask_phrase "$phrase"; typed=$TYPED
  elif dryrun_pod; then
    echo "dry-run: no typed confirmation; the pod signs with the test signer"
  else
    ask_phrase "$phrase"; typed=$TYPED
  fi
  c1_env; ssh_pod "$ENVS P2_CONFIRM=$(printf %q "$typed") bash $S/$2 $3" 2>&1 | tee "$P2_DIR/pod/${2%.sh}-$3.out"
  return "${PIPESTATUS[0]}"
}
wait_rc() {  # wait_rc <session> [first wait s]: poll the rc file every 60 s (nothing else is read)
  sleep "${2:-0}"
  until ssh_pod "test -f /workspace/p2-logs/$1.rc" 2>/dev/null; do sleep 60; done
  local rc; rc=$(ssh_pod "cat /workspace/p2-logs/$1.rc"); echo "$1 rc=$rc"
  ssh_pod "f=\$(ls -t /workspace/p2-logs/$1*.log | head -1); echo \"== \$f\"; grep -E '^(OK|STOP)' \"\$f\" | tail -1"
  return "${rc:-2}"
}

no_prefill

case "$STEP" in
c0)
  RATE0=${1:?the hourly rate listed now for the A100 SXM pod (USD/h)}
  need_tier
  cd "$P1" || exit 2
  { git rev-parse HEAD; shasum -a 256 environment/nvidia/release.json; } | tee "$P2_DIR/c0.txt"
  grep -q "^${C0_RELEASE} " "$P2_DIR/c0.txt" && echo "RELEASE-OK (pass 2k)" || { echo "STOP: c0: the Mac's release.json is not ${C0_RELEASE:0:8}"; exit 3; }
  balance_gate c0 "$RATE0" || { echo "STOP: c0: no rental (balance rule A2)"; exit 3; }
  SV=${P2_SUPERVISOR_CONFIRM:-}
  [ -n "$SV" ] || read -r -p 'Supervisor e-mail: type exactly "supervisor e-mail sent" if it has been sent> ' SV
  [ "$SV" = "supervisor e-mail sent" ] || { echo "STOP: c0: the supervisor e-mail is not confirmed as sent; no rental"; exit 3; }
  echo "$(date -u +%FT%TZ) supervisor e-mail confirmed sent by the researcher (typed)" >> "$P2_DIR/c0.txt"
  cat <<EOT
Researcher actions before Sign 0 (record them in the rental note):
  1. Auto-pay off; low-balance e-mail on if wanted.
  2. A100 SXM stock (${P2_TIER}) read through the RunPod MCP (get-gpu-type with cloud ${P2_TIER}) or the console.
  3. Mac free space for ~/paper1-results (df -h ~): $(df -h ~ | tail -1 | awk '{print $4}') free.
OK c0: release ${C0_RELEASE:0:8} on the Mac, balance rule met, supervisor e-mail confirmed; Sign 0 is the researcher's "tạo" in chat
EOT
  ;;
c1)
  RATE=${1:?rate in USD/h as listed at creation}; CREATED=${2:?pod creation time UTC, e.g. 2026-12-05T12:03:00Z}; DC=${3:-unknown}
  HOSTID=${4:-unknown}; need_tier
  EPOCH=$(date -j -u -f '%Y-%m-%dT%H:%M:%SZ' "$CREATED" +%s) || { echo "STOP: bad time $CREATED"; exit 2; }
  printf 'P2_RATE=%q\nP2_C1_EPOCH=%q\nP2_C1_UTC=%q\nP2_DC=%q\nP2_TIER=%q\nP2_HOST_ID=%q\n' "$RATE" "$EPOCH" "$CREATED" "$DC" "$P2_TIER" "$HOSTID" > "$P2_DIR/c1.env"
  cat "$P2_DIR/c1.env"
  cat <<EOT
C1 action (Claude Code through the RunPod MCP, only after the researcher's "tạo"): create-pod with
  templateId w2dkxotzfs (paper1-harness-2k, image ...@sha256:ff1e9ef0...9528), cloud ${P2_TIER},
  gpu {"id": "NVIDIA A100-SXM4-80GB", "count": 1, "minVcpuCountPerGpu": 20}, a data center with stock, no network volume.
  Record the creation time, the data center, the host id (machineId from get-pod) and the listed price per hour,
  then run this step with them; they are conditions of the measurement (tier addendum).
EOT
  "$PY_MAC" "$HERE/p2_checks.py" caps "$RATE" | tee "$P2_DIR/caps.txt"
  echo "OK c1: rate $RATE USD/h, C1 $CREATED ($DC); qualify USD = $(grep QUALIFY_USD "$P2_DIR/caps.txt" | cut -d= -f2) (read before Sign 1)"
  ;;
bundle)
  C=${P2_COMMIT:-$(git -C "$P1" rev-parse HEAD)}
  TOP=$(git -C "$P1" rev-parse --show-toplevel)
  echo "$C" > "$P2_DIR/tests-commit.txt"
  git -C "$TOP" archive --prefix= "$C:research/paper1-stochastic-service-queueing" tests analysis configs \
    docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh \
    docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py \
    docs/evidence/t9-2k-dryrun-2026-11-30/scripts/lag_probe.py "$SUB" | gzip -n > "$P2_DIR/p2-tests.tgz" \
    || { echo "STOP: bundle: git archive failed"; exit 3; }
  git -C "$TOP" show "$C:research/paper1-stochastic-service-queueing/docs/evidence/pass2k-build-2026-11/release-build-receipt.json" > "$P2_DIR/release-build-receipt.json"
  git -C "$TOP" show "$C:research/paper1-stochastic-service-queueing/docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh" > "$P2_DIR/p1-sign-helpers.sh"
  (cd "$P2_DIR" && shasum -a 256 p2-tests.tgz release-build-receipt.json p1-sign-helpers.sh | tee bundle.sha256)
  tar -tzf "$P2_DIR/p2-tests.tgz" | awk -F/ '{print $1}' | sort -u | tr '\n' ' '; echo
  echo "OK bundle: commit $C"
  ;;
c2)
  ssh_pod 'echo "ssh ok $(hostname) $(date -u +%FT%TZ)"' || { echo "STOP: c2: no SSH (GUIDE B0'); check the Connect tab"; exit 3; }
  ssh_pod_in 'cat > /workspace/release-build-receipt.json' < "$P2_DIR/release-build-receipt.json" || exit 3
  ssh_pod_in 'cat > /workspace/p1-sign-helpers.sh' < "$P2_DIR/p1-sign-helpers.sh" || exit 3
  ssh_pod_in 'cat > /workspace/p2-tests.tgz' < "$P2_DIR/p2-tests.tgz" || exit 3
  ssh_pod 'cd /workspace && sha256sum p2-tests.tgz release-build-receipt.json p1-sign-helpers.sh && mkdir -p t3 p2-logs && tar -xzf p2-tests.tgz -C t3 && ls t3' > "$P2_DIR/pod/c2-copy.txt" 2>&1
  cat "$P2_DIR/pod/c2-copy.txt"; ok=1
  for f in p2-tests.tgz release-build-receipt.json p1-sign-helpers.sh; do
    grep -q "^$(shasum -a 256 "$P2_DIR/$f" | cut -c1-64)  $f" "$P2_DIR/pod/c2-copy.txt" && echo "SHA OK $f" || { echo "SHA MISMATCH $f"; ok=0; }
  done
  [ "$ok" = 1 ] && echo "OK c2: SSH, receipt, sign helpers and tests bundle on the pod" || { echo "STOP: c2: copy again"; exit 3; }
  ;;
c3) pod c3-host.sh ;;
c4) pod_tmux c4 c4-prepare.sh ;;
c5) pod_tmux c5 c5-preflight.sh first; echo "no SSH for ${P2_PREFLIGHT_WAIT:-420} s (preflight scans listeners; GUIDE C5, F1)"; wait_rc c5 "${P2_PREFLIGHT_WAIT:-420}" ;;
c5-retry) ssh_pod 'mv /workspace/p2-logs/c5.rc /workspace/p2-logs/c5.rc.first'; pod_tmux c5 c5-preflight.sh retry; wait_rc c5 "${P2_PREFLIGHT_WAIT:-420}" ;;
l1) pod l1-check.sh ;;
c6-prepare) spend; pod c6-qualify.sh prepare ;;
c6-sign) caps; confirm_and_sign "SIGN qualify ${P2_QUALIFY_S} s ${P2_QUALIFY_USD} USD rate ${P2_RATE}" c6-qualify.sh sign ;;
c6-run) pod_tmux c6 c6-qualify.sh run ;;
kv)  # rc 0 only on an OK reading; WAITING or no file -> rc 4; STOP / STOP-AND-READ -> rc 3
  ssh_pod 'if [ -s /workspace/p2-logs/c6-kv.txt ]; then cat /workspace/p2-logs/c6-kv.txt; else echo "WAITING: KV: no reading yet (the watcher starts with c6-run)"; fi; echo "kv.rc $(cat /workspace/p2-logs/c6-kv.rc 2>/dev/null || echo none)"' | tee "$P2_DIR/pod/kv.out"
  if grep -q "^kv.rc 0" "$P2_DIR/pod/kv.out"; then exit 0; elif grep -q "^kv.rc 3" "$P2_DIR/pod/kv.out"; then exit 3; else exit 4; fi ;;
c7-prepare) spend; pod c7-estimate.sh prepare ;;
c7-sign) caps; confirm_and_sign "SIGN estimate ${P2_ESTIMATE_S} s ${P2_ESTIMATE_USD} USD rate ${P2_RATE}" c7-estimate.sh sign ;;
c7-run) pod_tmux c7 c7-estimate.sh run ;;
c7-check) pod c7-estimate.sh check ;;
c8-prepare) spend; pod c8-main.sh prepare ;;
c8-sign-cost) caps; confirm_and_sign "APPROVE collect ${P2_COLLECT_S} s ${P2_COLLECT_USD} USD rate ${P2_RATE}" c8-main.sh sign-cost ;;
c8-sign)
  caps
  if practice_mode || ! dryrun_pod; then
    if delegated; then R=${P2_STATEMENT_RESEARCHER:-}; SV=${P2_STATEMENT_SUPERVISOR:-}; echo "DELEGATED statements (${#R} and ${#SV} characters)"
    else
    echo "Two statements for human-approvals.json, in your own words. The supervisor statement must be true as typed."
    read -r -p "researcher approval> " R; read -r -p "supervisor statement> " SV
    fi
    [ -n "$R" ] && [ -n "$SV" ] || { echo "STOP: both statements are required"; exit 3; }
    if practice_mode; then
      echo "PRACTICE: both statements typed (${#R} and ${#SV} characters); not sent to the container (it writes the test statements)"
    else
      printf '%s\n%s\n' "$R" "$SV" | ssh_pod_in 'cat > /workspace/p2-logs/c8-statements.txt'
    fi
  fi
  confirm_and_sign "SIGN main ${P2_COLLECT_S} s ${P2_COLLECT_USD} USD rate ${P2_RATE}" c8-main.sh sign ;;
c8-freeze) pod c8-main.sh freeze ;;
c8r1|c8r2|c8r3b|c8r4|c8r5) pod c8r-rehearsal.sh "r${STEP#c8r}" ;;
c8r3) pod_tmux c8r-r3 c8r-rehearsal.sh r3; wait_rc c8r-r3 60 ;;
c8r6)
  R=$HOME/paper1-results/rehearsal/${P2_NAME:?set P2_NAME}; mkdir -p "$R/rehearsal-001" "$R/receipts"
  rsync -a -e "$(RSYNC_SSH)" "root@$P2_HOST:/workspace/rehearsal/exports/rehearsal-001/" "$R/rehearsal-001/" || { echo "STOP: c8r6: rsync failed"; exit 3; }
  cd "$P1" || exit 2
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands verify-copy --archive "$R/rehearsal-001/$CAMPAIGN-REHEARSAL.tar" --sums "$R/rehearsal-001/$CAMPAIGN-REHEARSAL.SHA256SUMS" --receipt-out "$R/receipts/copy-receipt-rehearsal-001.json" > "$R/verify-copy.log" 2>&1
  rc=$?; cat "$R/verify-copy.log"; echo "verify-copy rc=$rc"
  [ "$rc" = 0 ] && grep -q REHEARSAL "$R/verify-copy.log" && grep -q COPY_VERIFIED "$R/verify-copy.log" && echo "OK c8r6: COPY_VERIFIED, rehearsal" || { echo "STOP: c8r6: verify-copy rc=$rc; no-go path"; exit 3; }
  ;;
c8r7)
  R=$HOME/paper1-results/rehearsal/${P2_NAME:?set P2_NAME}; cd "$P1" || exit 2
  bad=0
  mkdir -p "$R/extract" && tar -xf "$R/rehearsal-001/$CAMPAIGN-REHEARSAL.tar" -C "$R/extract"
  shasum -a 256 environment/nvidia/release.json | grep -q "^${C0_RELEASE} " && echo RELEASE-OK || { echo "release.json is not the C0 release"; bad=1; }
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline 2>/dev/null | grep -E '"descriptor_verified": true|"verified_file_count": 99' | tee "$R/release-check.txt"
  [ "$(wc -l < "$R/release-check.txt")" -eq 2 ] || bad=1
  [ "$bad" = 0 ] || { echo "STOP: c8r7: the Mac code is not the rented release; do not run the report"; exit 3; }
  ls "$R/extract/workload/manifest.json" "$R/extract/workload/workloads/measurement-closed-inventory.jsonl" "$R/extract/workload/workloads/measurement-open-skeleton.jsonl" || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report-noflag.json" > "$R/report-noflag.log" 2>&1; n=$?
  echo "no-flag rc=$n (must be 2)"; grep -o REHEARSAL_DATA_WITHOUT_FLAG "$R/report-noflag.log" | head -1; [ "$n" = 2 ] || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root environment/nvidia/release-assets-v2 --out "$R/report-repo-root.json" --rehearsal > "$R/report-repo-root.log" 2>&1; n=$?
  echo "repo-root rc=$n (must be 2, ASSET_ROOT_NOT_CAMPAIGN_INVENTORY)"; grep -o ASSET_ROOT_NOT_CAMPAIGN_INVENTORY "$R/report-repo-root.log" | head -1; [ "$n" = 2 ] || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/report.json" --rehearsal > "$R/report.log" 2>&1; n=$?
  echo "report rc=$n"; [ "$n" = 0 ] || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.diagnostics_v4 --campaign-dir "$R/extract" --asset-root "$R/extract/workload" --out "$R/diagnostics.json" --rehearsal > "$R/diagnostics.log" 2>&1; n=$?
  echo "diagnostics rc=$n"; [ "$n" = 0 ] || bad=1
  [ "$bad" = 0 ] && echo "OK c8r7: RELEASE-OK, release-check true/99, negatives rc 2, report and diagnostics rc 0" || { echo "STOP: c8r7: a row above is not as required (no-go: code path)"; exit 3; }
  ;;
c8r8)
  R=$HOME/paper1-results/rehearsal/${P2_NAME:?set P2_NAME}
  { echo "== pod facts (read after the rehearsal; collect has not started)"
    ssh_pod "grep -h '^PILOT-UNCHANGED' /workspace/p2-logs/c8r-r5.log; ls ${P2_DRYRUN_ROOT:-/workspace/campaigns}/$CAMPAIGN/qualification/preflight-failure.json 2>&1 | tail -1; grep -l NVIDIA_SMI_TIMEOUT /workspace/p2-logs/*.log 2>/dev/null | head -3; grep -h 'REHEARSAL_L7_NOT_APPLIED\|BUDGET_CEILING_EXCEEDED' /workspace/p2-logs/c8r-r3.log | head -2"
    echo "== the extract and the Mac files"
    "$PY_MAC" "$HERE/p2_checks.py" gonogo "$R/extract" "$R"; } 2>&1 | tee "$P2_DIR/c8r8-gonogo.txt"
  [ "${PIPESTATUS[0]}" = 0 ] || exit 3
  ;;
c8r9)
  N="$P2_DIR/c8r9-gonogo-note-draft.md"
  { echo "# Rehearsal go/no-go, pilot 2 ($(date -u +%F))"; echo
    echo "- Who decides: the researcher. Time (UTC): <fill>. Decision: GO / NO-GO / INCONCLUSIVE <fill>."
    echo "- Rehearsal cap: 15 600 s / 10 USD (code). Stopped by the cap -> INCONCLUSIVE; no rerun."; echo
    echo '## C8R8 table, values read'; echo; echo '```'; cat "$P2_DIR/c8r8-gonogo.txt"; echo '```'; } > "$N"
  echo "draft written: $N"
  echo "OK c8r9: copy the draft to docs/evidence/stage-c-rehearsal-<date>/README.md, fill the decision, commit (and push if the researcher says so) before c9-run"
  ;;
sign4)  # Sign 4: the go for C9 (after c8r9); ruling A2: balance >= 19 h x rate, else no C9
  caps
  spend || { echo "STOP: sign4: the whole-rental stop applies; no C9: run c10, c12, c13"; exit 3; }
  balance_gate sign4 || { echo "STOP: sign4: no C9: run c10 (export what exists), c12, c13"; exit 3; }
  if practice_mode || ! dryrun_pod; then ask_phrase "GO collect ${P2_COLLECT_S} s ${P2_COLLECT_USD} USD rate ${P2_RATE}"; else echo "dry-run: no typed go"; fi
  date -u +%FT%TZ > "$P2_DIR/sign4.ok"
  echo "OK sign4: go for C9 recorded ($P2_DIR/sign4.ok); next p2-mac.sh c8s-snapshot, then c9-check and c9-run" ;;
c8s-snapshot)  # A1: safety copy of the campaign directory before collect (not an export)
  [ -f "$P2_DIR/sign4.ok" ] || { echo "STOP: c8s-snapshot: Sign 4 first (p2-mac.sh sign4)"; exit 3; }
  pod c8s-snapshot.sh || exit 3
  T=$(ssh_pod 'cat /workspace/p2-logs/c8s-snapshot.path'); POD_SHA=$(ssh_pod 'cut -c1-64 /workspace/p2-logs/c8s-snapshot.sha256')
  UTC=$(basename "$T" .tar); UTC=${UTC#pre-collect-}
  X=$HOME/paper1-results/${P2_RESULTS:-$CAMPAIGN-pilot2}/pre-collect-snapshot-$UTC; mkdir -p "$X"
  rsync -a -e "$(RSYNC_SSH)" "root@$P2_HOST:$T" "$X/" || { echo "STOP: c8s-snapshot: rsync failed; copy again before C9"; exit 3; }
  printf 'Safety copy of the campaign directory before collect (ruling A1). NOT an export: C10-C12 are still required.\n' > "$X/SAFETY_COPY_NOT_EXPORT"
  MAC_SHA=$(shasum -a 256 "$X/$(basename "$T")" | cut -c1-64)
  echo "pod $POD_SHA"; echo "mac $MAC_SHA"; ls -lh "$X/$(basename "$T")" | awk '{print "tar size " $5}'; df -h ~ | tail -1
  [ "$POD_SHA" = "$MAC_SHA" ] || { echo "STOP: c8s-snapshot: SHA-256 differs; copy again before C9"; exit 3; }
  echo "$MAC_SHA $X" > "$P2_DIR/snapshot.ok"
  echo "OK c8s-snapshot: safety copy at $X (SHA-256 match); next c9-check, c9-run" ;;
c9-check) spend; pod c9-collect.sh check ;;
c9-run)
  [ -f "$P2_DIR/sign4.ok" ] || { echo "STOP: c9-run: no Sign 4 (p2-mac.sh sign4)"; exit 3; }
  [ -f "$P2_DIR/snapshot.ok" ] || { echo "STOP: c9-run: no pre-collect snapshot (p2-mac.sh c8s-snapshot)"; exit 3; }
  spend; pod_tmux c9 c9-collect.sh run ;;
status)  # read-only; never the campaign directory (stop rule 13)
  spend; balance_gate any; brc=$?
  ssh_pod 'tmux ls 2>&1; for f in $(ls -t /workspace/p2-logs/*.log | head -2); do echo "== $f"; tail -n 4 "$f"; done; [ -s /workspace/p2-logs/c6-kv.txt ] && echo "== KV: $(tail -n 1 /workspace/p2-logs/c6-kv.txt)"; ls /workspace/p2-logs/*.rc 2>/dev/null | while read -r r; do echo "$(basename "$r") $(cat "$r")"; done'
  [ "$brc" = 0 ] || { echo "STOP: status: the whole-rental stop applies (balance above): stop the running stage, then c10, c12, c13"; exit 3; }
  ;;
spend) spend; balance_gate any ;;
practice-save|practice-restore)  # typing session only
  [ "${P2_PRACTICE:-}" = 1 ] && practice_mode || { echo "STOP: $STEP needs P2_PRACTICE=1 and the dry-run container"; exit 3; }
  c1_env; ssh_pod "$ENVS bash $S/practice-restore.sh ${STEP#practice-} ${1:?state}" 2>&1 | tee "$P2_DIR/pod/$STEP-$1.out"; exit "${PIPESTATUS[0]}" ;;
wait) wait_rc "${1:?session}" "${2:-0}" ;;
c10) pod c10-export.sh "${1:-}"; echo "== Mac free space before C12 (needs > 3 x the export size)"; df -h ~ | tail -1 ;;
c11-stop) pod c11-error.sh stop ;;
c11-resolve) pod c11-error.sh resolve ;;
c11-incident) pod c11-error.sh incident ;;
c11-incident-copy)
  I=$HOME/paper1-results/${P2_RESULTS:-$CAMPAIGN-pilot2}/incident-$(date -u +%Y%m%d); mkdir -p "$I"
  T=$(ssh_pod "ls -t /workspace/exports/incident-*.tar | head -1"); POD_SHA=$(ssh_pod "cut -c1-64 /workspace/p2-logs/c11-incident.sha256")
  rsync -a -e "$(RSYNC_SSH)" "root@$P2_HOST:$T" "$I/" && touch "$I/INCIDENT_COPY_NOT_EXPORT"
  MAC_SHA=$(shasum -a 256 "$I/$(basename "$T")" | cut -c1-64); echo "pod $POD_SHA"; echo "mac $MAC_SHA"
  [ "$POD_SHA" = "$MAC_SHA" ] && echo "OK c11-incident-copy: SHA match at $I" || { echo "STOP: SHA differs: copy again, do not terminate"; exit 3; }
  ;;
c12)
  cd "$P1" || exit 2
  git rev-parse HEAD; shasum -a 256 environment/nvidia/release.json | tee "$P2_DIR/c12-release.txt"
  grep -q "^${C0_RELEASE} " "$P2_DIR/c12-release.txt" || { echo "STOP: c12: release.json is not the C0 release"; exit 3; }
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline 2>/dev/null | grep -E '"descriptor_verified": true|"verified_file_count": 99'
  NAME=${1:-$CAMPAIGN-export-001}; D=$HOME/paper1-results/${P2_RESULTS:-$CAMPAIGN-pilot2}
  X="$D/export-${NAME##*-}"; mkdir -p "$X" "$D/receipts"
  df -h ~ | tail -1
  rsync -a -e "$(RSYNC_SSH)" "root@$P2_HOST:/workspace/exports/$NAME/$CAMPAIGN.tar" "root@$P2_HOST:/workspace/exports/$NAME/$CAMPAIGN.SHA256SUMS" "$X/" || { echo "STOP: c12: rsync failed"; exit 3; }
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands verify-copy --archive "$X/$CAMPAIGN.tar" --sums "$X/$CAMPAIGN.SHA256SUMS" --receipt-out "$D/receipts/copy-receipt-${NAME##*-}.json" > "$D/verify-copy-${NAME##*-}.log" 2>&1
  rc=$?; tail -5 "$D/verify-copy-${NAME##*-}.log"; echo "verify-copy rc=$rc"
  grep -q COPY_VERIFIED "$D/verify-copy-${NAME##*-}.log" || { echo "STOP: c12: not COPY_VERIFIED; do not terminate"; exit 3; }
  : "${P2_BACKUP:?set P2_BACKUP (external disk or Time Machine folder; a cloud folder must be private)}"
  mkdir -p "$P2_BACKUP" && cp -R "$D" "$P2_BACKUP/" || { echo "STOP: c12: backup copy failed"; exit 3; }
  A=$(shasum -a 256 "$X/$CAMPAIGN.tar" | cut -c1-64); B=$(shasum -a 256 "$P2_BACKUP/$(basename "$D")/export-${NAME##*-}/$CAMPAIGN.tar" | cut -c1-64)
  P=$(ssh_pod "grep -o '\"archive_sha256\": \"[0-9a-f]*\"' /workspace/p2-logs/c10-export.json | tail -1 | grep -o '[0-9a-f]\{64\}'")
  echo "mac $A"; echo "backup $B"; echo "pod archive_sha256 $P"
  [ "$A" = "$B" ] && [ "$A" = "$P" ] && echo "OK c12: COPY_VERIFIED; the backup and the pod's archive_sha256 match; C13 may terminate" || { echo "STOP: c12: digests differ; do not terminate"; exit 3; }
  ;;
c13)
  spend | tee "$P2_DIR/c13-spend.txt"
  cat <<EOT
C13 action (only after "OK c12"): terminate the pod (RunPod console, or the MCP delete-pod on the pod created at C1).
Everything on the pod is lost. Record the end time and the total cost from the billing page in the rental note.
EOT
  ;;
post)  # D2: the Mac-side steps on the pilot export (report, diagnostics, timing prior for main)
  D=$HOME/paper1-results/${P2_RESULTS:-$CAMPAIGN-pilot2}; X="$D/export-001"; E="$D/analysis-extract-001"; cd "$P1" || exit 2
  [ ! -e "$E" ] || { echo "STOP: post: $E exists"; exit 3; }
  mkdir -p "$E" && tar -xf "$X/$CAMPAIGN.tar" -C "$E"; bad=0
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$E" --asset-root "$E/workload" --out "$D/report-001.json" > "$D/report-001.log" 2>&1; n=$?; echo "report rc=$n"; [ "$n" = 0 ] || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.diagnostics_v4 --campaign-dir "$E" --asset-root "$E/workload" --out "$D/diagnostics-001.json" > "$D/diagnostics-001.log" 2>&1; n=$?; echo "diagnostics rc=$n"; [ "$n" = 0 ] || bad=1
  PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$E" --asset-root "$E/workload" --out "$D/report-rehearsal-flag.json" --rehearsal > "$D/report-rehearsal-flag.log" 2>&1; n=$?; echo "report with --rehearsal on the pilot rc=$n (expected 2)"
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands timing-prior --archive "$X/$CAMPAIGN.tar" --sums "$X/$CAMPAIGN.SHA256SUMS" --out "$D/timing-prior-001.json" > "$D/timing-prior-001.log" 2>&1; n=$?
  echo "timing-prior rc=$n"; tail -3 "$D/timing-prior-001.log"; [ "$n" = 0 ] || bad=1
  [ "$bad" = 0 ] && echo "OK post: report, diagnostics and timing-prior rc 0" || { echo "STOP: post: see the logs in $D"; exit 3; }
  ;;
*) echo "unknown step $STEP" >&2; exit 2 ;;
esac
