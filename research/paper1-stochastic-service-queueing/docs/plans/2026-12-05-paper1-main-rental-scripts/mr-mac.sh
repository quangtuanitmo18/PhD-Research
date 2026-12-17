#!/bin/bash
# Main-rental, Mac side (plan A2 Task 17; sample-size record 6D.7, 6D.9, 6D.11 item 18, 6D.12 items 1, 2, 5).
#   mr-mac.sh collect-start            record the collection start (UTC) in $MR_DIR
#   mr-mac.sh spool-pull               pull the spool about every 2 h (rsync --bwlimit under nice), ingest, log the pull
#   mr-mac.sh progress                 every 3 h, with the balance read: ONE line from the spool listing and the balance log
#                                      (spool_errors = line count of the pulled spool-errors.jsonl; above 0 means units are missing)
#   mr-mac.sh balance <usd>            log a balance read, print the verdict; exit 3 FLOOR, 4 ALERT
#   mr-mac.sh creation <usd>           pod-creation balance check (at least 79 USD)
#   mr-mac.sh free-space [bytes]       free Mac disk against 5 x the export size (default 10.3 GB, PB1 high figure)
#   mr-mac.sh stop-owned               paper1ctl stop-owned on the pod: run BEFORE export (seals leftover sessions)
#   mr-mac.sh error-stop               mr-error.sh stop on the pod
#   mr-mac.sh verify-spool [archive sums]   paper1ctl verify-spool from the repo; receipt in $MR_DIR/receipts/
#   mr-mac.sh stop-after-run [reason]  write STOP_AFTER_RUN (token line + reason) on the pod spool path
#   mr-mac.sh set-campaign             write MR_CAMPAIGN_ID to $MR_DIR/current-campaign (atomic): the campaign that
#                                      mr-spool-pull-loop.sh pulls (P1 §10a); run at each campaign change
#   mr-mac.sh push-scripts             copy the pod-side scripts (mr-lib.sh, mr-error.sh, mr_checks.py) to $S on the pod (read-only),
#                                      SHA-256 checked against the Mac files (operator sheet G.1; round 36 C.9): the pod has no repo copy
#   mr-mac.sh push-prior [file]        copy the pilot-2 timing prior to the pod ($MR_TIMING_PRIOR_POD, read-only); SHA-256
#                                      checked on the Mac before and on the pod after (operator sheet G.1; round-24 B.1)
#   mr-mac.sh handover key=value ...   rewrite $MR_DIR/HANDOVER.md (atomic; fields of P1 §10b, mr_checks.py
#                                      HANDOVER_FIELDS) after every step, so that a new session can continue
#   mr-mac.sh verify-copy-log <campaign> <rc>   append `verify-copy <campaign> rc=<rc>` to $MR_DIR/verify-copy.log (one line per
#                                      verify-copy run; call it with the rc of that run)
#   mr-mac.sh delete-check [root] [log]  P1 R21 pod delete check: mr_checks.py delete-check on the Mac copies root (default
#                                      $MR_COPIES (operator sheet, no default); ledgers at <root>/<id>/manifest/campaign-ledger.json)
#                                      and the verify-copy log (default $MR_DIR/verify-copy.log); exit 0 pass, 3 fail. R22 only on 0
#   mr-mac.sh host-screen <qualification-report.json>  round-30 B.2 host-noise screen (mr_host_screen.py): sd of the per-block
#                                      log(B/A) per cell, latency and makespan; JSON to $MR_DIR/host-screen/; DESCRIPTION ONLY (round 31 A): exit 0 for every verdict
#   mr-mac.sh requalify <BA_FIDELITY_OUT_OF_BOUNDS_...>  the ONE re-qualify of this campaign (signed 12-block addendum 2026-12-17 §1
#                                      item 2; P1 §3.3b "re-qualify" rows): only after that refusal reason; stages `--scope qualify` on the
#                                      pod with the campaign's qualify caps from mr-caps.env (MR_<CAMPAIGN>_QUALIFY_S / _USD, same as the
#                                      qualify row); a second call for the same campaign is refused, exit 3: stop and ask the researcher
# A FINAL spool's member names and sizes are never printed: counts and pass/fail only. A leftover SEAL_FAILED session
# blocks qualify for the life of that campaign. MR_DRYRUN=1 prints the remote commands instead of running them.
HERE=$(cd "$(dirname "$0")" && pwd)
P1=$(cd "$HERE/../../.." && pwd)
: "${MR_DIR:?set MR_DIR (local folder of this rental)}"
: "${MR_CAMPAIGN_ID:?set MR_CAMPAIGN_ID}"
mkdir -p "$MR_DIR/receipts"
MR_BWLIMIT_KBPS=${MR_BWLIMIT_KBPS:-4000}  # about 40 % of the 10 MB/s measured in pilot 2
MR_PY=${MR_PY:-/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python}
CHK="$MR_PY $HERE/mr_checks.py"
MR_SPOOL_REMOTE="/workspace/spool/$MR_CAMPAIGN_ID"
MR_SPOOL_LOCAL="$HOME/paper1-results/spool/$MR_CAMPAIGN_ID"  # outside every results folder that the C12 cp -R backs up
SUB=docs/plans/2026-12-05-paper1-main-rental-scripts
S=/workspace/mr-scripts  # pod copy of the pod-side scripts, made by push-scripts (round 36 C.9; was the T9 layout /workspace/t3/$SUB)
MR_POD_SCRIPTS=(mr-lib.sh mr-error.sh mr_checks.py)
# Reviewer round-24 ruling B.1: the pilot-2 timing prior (run-limits operator addendum 2026-11-25 §3), never edited
MR_TIMING_PRIOR_SHA256=e5a7d6b65e993cd1fbaa17cd4328def198ea6808a95f74b78d18c200cd616ad7
MR_TIMING_PRIOR_SRC=${MR_TIMING_PRIOR_SRC:-$HOME/paper1-results/nvidia-campaign-v4-pilot-pilot2/timing-prior-001.json}
MR_TIMING_PRIOR_POD=/workspace/timing-prior/pilot2-timing-prior.json
[[ "$MR_CAMPAIGN_ID" =~ ^nvidia-campaign-v4-(dev|dev-3b|final|main)([-a-z0-9]*)?$ ]] || { echo "STOP: bad MR_CAMPAIGN_ID"; exit 3; }

ssh_pod() {  # never reads the Mac's stdin (-n)
  if [ "${MR_DRYRUN:-0}" = 1 ]; then echo "DRYRUN ssh_pod $*"; return 0; fi
  ssh -n -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new \
    -o UserKnownHostsFile="${MR_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}" -o ConnectTimeout=20 \
    -o ServerAliveInterval=30 -o BatchMode=yes -p "${MR_PORT:?}" -i "$HOME/.ssh/id_rsa" "root@${MR_HOST:?}" "$@"
}
RSYNC_SSH() { echo "ssh -o UserKnownHostsFile=${MR_KNOWN_HOSTS:-$HOME/.ssh/known_hosts} -o BatchMode=yes -p ${MR_PORT:-0} -i $HOME/.ssh/id_rsa"; }
mr_is_sealed() { case "$MR_CAMPAIGN_ID" in nvidia-campaign-v4-final*|nvidia-campaign-v4-main*) return 0 ;; *) return 1 ;; esac; }
utc() { date -u +%Y-%m-%dT%H:%M:%SZ; }
collect_start() { cat "$MR_DIR/collect-start.utc" 2>/dev/null || { echo "STOP: run collect-start first" >&2; exit 3; }; }

floor_action() {
  cat <<'MSG'
FLOOR ACTION (sample-size record 6C): stop at the end of the current run, then export and copy.
  1. mr-mac.sh stop-after-run "<reason>"   (writes the token line and the reason; never a bare touch)
  2. wait for the run to end, then mr-mac.sh stop-owned, export, copy, verify.
MSG
}

cmd=${1:?usage: see header}; shift
case "$cmd" in
collect-start) utc > "$MR_DIR/collect-start.utc"; echo "collect start $(cat "$MR_DIR/collect-start.utc")" ;;
spool-pull)
  start=$(utc)
  mkdir -p "$MR_SPOOL_LOCAL"
  # --no-perms: rsync keeps the read-only mode that ingest set on received units (A2 final review m5)
  if mr_is_sealed; then : > "$MR_SPOOL_LOCAL/SEALED_DO_NOT_EXTRACT"; fi
  if [ "${MR_DRYRUN:-0}" = 1 ]; then
    echo "DRYRUN nice -n 19 rsync -a --no-perms --partial --exclude '*.part' --exclude 'STOP_AFTER_RUN*' --bwlimit=$MR_BWLIMIT_KBPS root@HOST:$MR_SPOOL_REMOTE/ $MR_SPOOL_LOCAL/"
    rc=0
  else
    nice -n 19 rsync -a --no-perms --partial --exclude '*.part' --exclude 'STOP_AFTER_RUN*' --bwlimit="$MR_BWLIMIT_KBPS" \
      --rsync-path="nice -n 19 rsync" -e "$(RSYNC_SSH)" \
      "root@${MR_HOST:?}:/workspace/spool/$MR_CAMPAIGN_ID/" "$MR_SPOOL_LOCAL/"
    rc=$?
  fi
  end=$(utc)
  ing=$($CHK ingest "$MR_SPOOL_LOCAL" "$MR_DIR/spool-receipts.jsonl"); irc=$?
  new=$(printf '%s' "$ing" | "$MR_PY" -c 'import json,sys; print(json.load(sys.stdin)["new_units"])')
  $CHK pull-log "$MR_DIR/spool-pulls.jsonl" "$start" "$end" "$rc" "$new"
  echo "pull rc=$rc start=$start end=$end new_units=$new"
  [ "$irc" = 0 ] || echo "WARNING: a unit failed its SHA check (names: $(printf '%s' "$ing" | "$MR_PY" -c 'import json,sys; print(",".join(json.load(sys.stdin)["bad_units"]))')); pull again"
  $CHK pull-age "$MR_DIR/spool-pulls.jsonl" "$(collect_start)" || floor_action
  [ "$rc" = 0 ] || { echo "STOP: pull rc=$rc"; exit 3; } ;;
progress) $CHK progress "$MR_CAMPAIGN_ID" "$MR_DIR/spool-receipts.jsonl" "$MR_DIR/balance-reads.jsonl" "$(collect_start)" "$MR_SPOOL_LOCAL/spool-errors.jsonl" ;;
balance)
  $CHK balance "${1:?usd}" "$MR_DIR/balance-reads.jsonl"; rc=$?
  [ "$rc" = 3 ] && floor_action
  exit "$rc" ;;
creation) $CHK creation "${1:?usd}" ;;
free-space) $CHK free-space "$HOME" "${1:-10300000000}" ;;
stop-owned)
  ssh_pod "MR_CAMPAIGN_ID=$MR_CAMPAIGN_ID bash -c 'source $S/mr-lib.sh; mr_start stop-owned; mr_session; mr_run paper1ctl stop-owned --campaign \"\$PAPER1_CAMPAIGN_ID\" --root \"\$PAPER1_REMOTE_CAMPAIGN_ROOT\"'" ;;
error-stop) ssh_pod "MR_CAMPAIGN_ID=$MR_CAMPAIGN_ID bash $S/mr-error.sh stop" ;;
verify-spool)
  [ "$#" = 0 ] || [ "$#" = 2 ] || { echo "STOP: give an archive and its sums together, or neither"; exit 3; }
  rcpt="$MR_DIR/receipts/spool-verify-$(date -u +%Y%m%dT%H%M%SZ).json"
  extra=(); [ "$#" = 2 ] && extra=(--archive "$1" --sums "$2")
  (cd "$P1" && PYTHONPATH=src "$MR_PY" -m paper1.nvidia_commands verify-spool --spool-dir "$MR_SPOOL_LOCAL" --receipt-out "$rcpt" "${extra[@]}" > "$rcpt.stdout" 2>&1); rc=$?
  # pass/fail only: the receipt stays in its file
  if [ -f "$rcpt" ]; then "$MR_PY" -c 'import json,sys; print("verify-spool status:", json.load(open(sys.argv[1])).get("status"))' "$rcpt"; fi
  echo "verify-spool rc=$rc receipt=$rcpt"; exit "$rc" ;;
stop-after-run)
  reason=$(printf '%s' "${1:-operator stop}" | tr -d '\n' | cut -c1-500)
  ssh_pod "umask 077; d=$MR_SPOOL_REMOTE; printf 'P1-STOP-AFTER-RUN-V1\\n%s\\n' $(printf %q "$reason") > \$d/STOP_AFTER_RUN.tmp.\$\$ && mv \$d/STOP_AFTER_RUN.tmp.\$\$ \$d/STOP_AFTER_RUN && echo stop-after-run written" ;;
set-campaign)
  printf '%s\n' "$MR_CAMPAIGN_ID" > "$MR_DIR/.current-campaign.tmp.$$" && mv "$MR_DIR/.current-campaign.tmp.$$" "$MR_DIR/current-campaign" \
    && echo "current-campaign: $(cat "$MR_DIR/current-campaign")" ;;
push-scripts)
  sums=$(cd "$HERE" && shasum -a 256 "${MR_POD_SCRIPTS[@]}") || { echo "STOP: a pod-side script is missing in $HERE"; exit 3; }
  printf '%s\n' "$sums"
  if [ "${MR_DRYRUN:-0}" = 1 ]; then
    echo "DRYRUN rsync ${MR_POD_SCRIPTS[*]} root@HOST:$S/"
    echo "DRYRUN ssh_pod chmod 444 + sha256sum in $S"; exit 0
  fi
  ssh_pod "mkdir -p $S" || { echo "STOP: pod not ready"; exit 3; }
  (cd "$HERE" && rsync -a --no-perms -e "$(RSYNC_SSH)" "${MR_POD_SCRIPTS[@]}" "root@${MR_HOST:?}:$S/") || { echo "STOP: copy failed"; exit 3; }
  pod=$(ssh_pod "cd $S && chmod 444 ${MR_POD_SCRIPTS[*]} && sha256sum ${MR_POD_SCRIPTS[*]}")
  [ "$pod" = "$sums" ] || { echo "STOP: pod-side scripts on the pod differ: $pod"; exit 3; }
  echo "MR SCRIPTS ON POD: SHA MATCH ($S)" ;;
push-prior)
  src=${1:-$MR_TIMING_PRIOR_SRC}
  [ -f "$src" ] && [ ! -L "$src" ] || { echo "STOP: timing prior $src is not a regular file"; exit 3; }
  got=$(shasum -a 256 "$src" | cut -d' ' -f1)
  [ "$got" = "$MR_TIMING_PRIOR_SHA256" ] || { echo "STOP: timing prior SHA-256 $got is not the pilot-2 prior's $MR_TIMING_PRIOR_SHA256"; exit 3; }
  echo "timing prior on the Mac: SHA MATCH ($src)"
  if [ "${MR_DRYRUN:-0}" = 1 ]; then
    echo "DRYRUN rsync $src root@HOST:$MR_TIMING_PRIOR_POD"
    echo "DRYRUN ssh_pod chmod 444 + sha256sum $MR_TIMING_PRIOR_POD"; exit 0
  fi
  ssh_pod "mkdir -p $(dirname "$MR_TIMING_PRIOR_POD") && test ! -e $MR_TIMING_PRIOR_POD.part" || { echo "STOP: pod not ready"; exit 3; }
  rsync -a --no-perms -e "$(RSYNC_SSH)" "$src" "root@${MR_HOST:?}:$MR_TIMING_PRIOR_POD.part" || { echo "STOP: copy failed"; exit 3; }
  pod=$(ssh_pod "mv $MR_TIMING_PRIOR_POD.part $MR_TIMING_PRIOR_POD && chmod 444 $MR_TIMING_PRIOR_POD && sha256sum $MR_TIMING_PRIOR_POD" | cut -d' ' -f1)
  [ "$pod" = "$MR_TIMING_PRIOR_SHA256" ] || { echo "STOP: timing prior on the pod has SHA-256 '$pod'"; exit 3; }
  echo "TIMING PRIOR ON POD: SHA MATCH ($MR_TIMING_PRIOR_POD)" ;;
verify-copy-log)
  printf 'verify-copy %s rc=%s\n' "${1:?campaign}" "${2:?rc}" >> "$MR_DIR/verify-copy.log" && echo "verify-copy-log: $1 rc=$2" ;;
delete-check)
  [ -f "${2:-$MR_DIR/verify-copy.log}" ] || { echo "STOP: no verify-copy log ${2:-$MR_DIR/verify-copy.log}"; exit 3; }
  $CHK delete-check "${1:-${MR_COPIES:?MR_COPIES (operator sheet): the folder of verified campaign copies}}" "${2:-$MR_DIR/verify-copy.log}"; exit $? ;;
host-screen)
  # round 31 A: description only. Runs after every qualify; the JSON goes to $MR_DIR/host-screen/ for the campaign
  # report; the verdict (HOST_OK, HOST_NOISY, INCOMPLETE) blocks no step. Only a usage error stops.
  rep="${1:?qualification-report.json of this qualify}"
  mkdir -p "$MR_DIR/host-screen"
  out="$MR_DIR/host-screen/${MR_CAMPAIGN_ID:?}-$(date -u +%Y%m%dT%H%M%SZ)-$$.json"
  "$MR_PY" "$HERE/mr_host_screen.py" "$rep" > "$out"; rc=$?
  [ "$rc" = 0 ] || [ "$rc" = 3 ] || { echo "STOP: host screen usage error rc=$rc"; exit 2; }
  v=$("$MR_PY" -c 'import json,sys; print(json.load(open(sys.argv[1]))["verdict"])' "$out")
  echo "host-screen verdict $v (description only; blocks no step): $out"; exit 0 ;;
requalify)
  # addendum 2026-12-17 §1 item 2 + P1 §3.3b: at most one re-qualify per campaign, after BA_FIDELITY_OUT_OF_BOUNDS_*; cap = the
  # campaign's qualify cap (mr-caps.env). The operator signs the new authorization (P1 §6) and re-runs the plain qualify line.
  why="${1:?the refusal reason (BA_FIDELITY_OUT_OF_BOUNDS_<model>_<regime>)}"
  [[ "$why" =~ ^BA_FIDELITY_OUT_OF_BOUNDS_[A-Za-z0-9_]+$ ]] || { echo "STOP: a re-qualify follows only a BA_FIDELITY_OUT_OF_BOUNDS_* refusal (got '$why'): stop and ask the researcher"; exit 3; }
  case "$MR_CAMPAIGN_ID" in
    nvidia-campaign-v4-dev) pfx=MR_DEV_QUALIFY ;;
    nvidia-campaign-v4-dev-3b) pfx=MR_DEV3B_QUALIFY ;;
    nvidia-campaign-v4-final) pfx=MR_FINAL_QUALIFY ;;
    nvidia-campaign-v4-dev-replacement) pfx=MR_REPL_QUALIFY ;;
    nvidia-campaign-v4-dev-topup) pfx=MR_TOPUP_QUALIFY ;;
    *) echo "STOP: no re-qualify row for $MR_CAMPAIGN_ID"; exit 3 ;;
  esac
  caps=$(set -a; . "$HERE/mr-caps.env"; set +a; eval "echo \"\${${pfx}_S:?} \${${pfx}_USD:?} \${MR_RATE:?}\"") || { echo "STOP: mr-caps.env has no $pfx"; exit 3; }
  read -r cap_s cap_usd rate <<< "$caps"
  mkdir -p "$MR_DIR/requalify"
  mark="$MR_DIR/requalify/$MR_CAMPAIGN_ID"
  if [ -e "$mark" ]; then
    echo "STOP: $MR_CAMPAIGN_ID already used its one re-qualify ($(head -1 "$mark")); a second refusal means: stop and ask the researcher"; exit 3
  fi
  printf '%s %s\n' "$(utc)" "$why" > "$mark.tmp.$$" && mv "$mark.tmp.$$" "$mark"
  ssh_pod "MR_CAMPAIGN_ID=$MR_CAMPAIGN_ID bash -c 'source $S/mr-lib.sh; mr_start requalify-stage; mr_session; mr_run python3 \"\$PAPER1_PREPARE_INPUTS_SCRIPT\" stage --campaign \"\$PAPER1_CAMPAIGN_ID\" --root \"\$PAPER1_REMOTE_CAMPAIGN_ROOT\" --scope qualify --release \"\$PAPER1_RELEASE_MANIFEST\" --max-seconds $cap_s --max-usd $cap_usd --hourly-rate-usd $rate --output-dir \"\$PAPER1_CAMPAIGN_DIR/manifest/prepared-qualify-requalify\"'" \
    || { echo "STOP: re-qualify stage failed (the re-qualify is counted)"; exit 3; }
  echo "re-qualify of $MR_CAMPAIGN_ID staged: --max-seconds $cap_s --max-usd $cap_usd (the campaign's qualify cap). Next: sign the authorization (P1 §6), run the plain qualify line again, then mr-mac.sh host-screen." ;;
handover) $CHK handover "$MR_DIR" "$@" ;;
*) echo "unknown subcommand $cmd (see the header)"; exit 2 ;;
esac
