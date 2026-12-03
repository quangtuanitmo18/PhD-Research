#!/bin/bash
# C8R1-C8R5 [Pod] the rehearsal on the frozen pilot (GUIDE C8R; ADD §9; cap 15 600 s / 10 USD fixed in code).
#   r1   hash the pilot directory before the rehearsal
#   r2   init-campaign --rehearsal --from-frozen (reads the pilot only)
#   r3   rehearsal collect, then stop-owned (tmux c8r3, started by p2-mac.sh c8r3)
#   r3b  only if the ledger shows an unconfirmed stop: resolve-unconfirmed-stop (else prints NOTHING_TO_DO)
#   r4   verify --measurement-only and export to /workspace/rehearsal/exports/rehearsal-001
#   r5   hash the pilot again: must print PILOT-UNCHANGED (else no-go)
# A rehearsal stopped by its cap is INCONCLUSIVE; never rerun the rehearsal collect (GUIDE C8R8 reading rule).
source "$(dirname "$0")/p2-lib.sh"
sub=${1:?r1|r2|r3|r3b|r4|r5}
p2_start "c8r-$sub"
p2_session
REH="/workspace/rehearsal/${PAPER1_CAMPAIGN_ID}"
case "$sub" in
r1)
  (cd "${PAPER1_CAMPAIGN_DIR}" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > /workspace/pilot-hash-before.txt
  n=$(wc -l < /workspace/pilot-hash-before.txt); echo "files hashed: $n"
  [ "$n" -gt 0 ] || p2_stop "no file hashed"; p2_ok "pilot hashed ($n files) to /workspace/pilot-hash-before.txt" ;;
r2)
  p2_fake_engine qualify
  p2_run python3 "${PAPER1_PREPARE_INPUTS_SCRIPT}" init-campaign --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --rehearsal --from-frozen "${PAPER1_CAMPAIGN_DIR}" > "$P2_LOGS/c8r2-init.json"; rc=$?
  grep -o '"rehearsal": true' "$P2_LOGS/c8r2-init.json" | head -1; ls "${REH}/REHEARSAL_NOT_EVIDENCE"
  [ "$rc" = 0 ] && grep -q '"rehearsal": true' "$P2_LOGS/c8r2-init.json" && [ -e "${REH}/REHEARSAL_NOT_EVIDENCE" ] \
    || p2_stop "init --rehearsal rc=$rc; paste c8r2-init.json"
  p2_ok "rehearsal campaign at ${REH}; REHEARSAL_NOT_EVIDENCE present" ;;
r3)
  p2_fake_engine estimate
  p2_run paper1ctl collect --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --manifest "${REH}/manifest/main-authorization.json" --release "${PAPER1_RELEASE_MANIFEST}"; rc=$?
  echo "rehearsal collect rc=$rc"
  p2_run paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal; src=$?
  echo "stop rc=$src"
  grep -q BUDGET_CEILING_EXCEEDED "$P2_LOGS/c8r-r3.log" && echo "rehearsal stopped by its cap: INCONCLUSIVE (do not rerun)"
  [ "$src" = 0 ] || p2_stop "stop-owned rc=$src; paste this log"
  [ "$rc" = 0 ] || p2_stop "rehearsal collect rc=$rc; read the ledger (O2): rc 2 CAMPAIGN_NOT_COMPLETE with a PARTIAL run is not a code error; then r3b/r4"
  p2_ok "rehearsal collect rc 0, stop-owned rc 0" ;;
r3b)
  unsafe=$(/usr/bin/python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d.get("unsafe_unconfirmed_stop"))' "${REH}/manifest/campaign-ledger.json")
  echo "ledger unsafe_unconfirmed_stop: $unsafe"
  [ "$unsafe" = True ] || p2_ok "NOTHING_TO_DO: no unconfirmed stop in the rehearsal ledger"
  p2_run paper1ctl resolve-unconfirmed-stop --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --operator "$(p2_signer)"; rc=$?
  echo "resolve rc=$rc"; ls "${REH}/manifest/unconfirmed-stop-resolutions/" 2>/dev/null
  [ "$rc" = 0 ] || p2_stop "resolve-unconfirmed-stop rc=$rc: LAUNCHER_LOCK_PRESENT -> stop-owned again; process/GPU/port codes -> paste, delete nothing"
  p2_ok "unconfirmed stop resolved" ;;
r4)
  p2_run paper1ctl verify --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --measurement-only; v=$?
  echo "verify rc=$v"
  p2_run paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root /workspace/rehearsal --destination /workspace/rehearsal/exports/rehearsal-001; e=$?
  echo "export rc=$e"; ls -l /workspace/rehearsal/exports/rehearsal-001/
  [ "$e" = 0 ] && [ -f "/workspace/rehearsal/exports/rehearsal-001/${PAPER1_CAMPAIGN_ID}-REHEARSAL.tar" ] \
    || p2_stop "export rc=$e (verify rc=$v); 'unconfirmed stop' -> r3b first; paste this log"
  p2_ok "verify rc $v, export rc 0: ${PAPER1_CAMPAIGN_ID}-REHEARSAL.tar and .SHA256SUMS" ;;
r5)
  (cd "${PAPER1_CAMPAIGN_DIR}" && find . -type f -print0 | sort -z | xargs -0 sha256sum) | diff /workspace/pilot-hash-before.txt - && echo PILOT-UNCHANGED
  grep -q '^PILOT-UNCHANGED$' "$P2_LOGS/c8r-r5.log" || p2_stop "the pilot directory changed during the rehearsal: NO-GO"
  p2_ok "PILOT-UNCHANGED" ;;
*) p2_stop "unknown sub-step $sub" ;;
esac
