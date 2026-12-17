#!/bin/bash
# REDUCED T9 driver on the Mac (reviewer round 35 A; sheet docs/plans/2026-12-15-paper1-t9-v4-sheet-plan.md §3.2).
# A reduced mode beside the full driver (docs/plans/2026-12-16-paper1-t9-v4-r26-scripts/t9-mac.sh, unchanged): the
# preparation and environment checks are the full driver's steps (A.1), the pod runs run-t9-reduced.sh (S3, S4, the
# DEV chain to rehearsal-check) and the full set's after-t9.sh (pack, 60-min copy wait, kill 1), and the Mac checks
# the DEV rehearsal export, which holds the DEV qualify report (B.2). Nothing here creates or deletes a pod.
#
# Usage: t9-mac-reduced.sh <step>
#   go-check <usd/h> <balance usd>  just before "go": expected time and cost, hard cap, price and balance of the day
#   bundle      S0: git archive of tests, analysis, configs, the sign helper, the N7 tool, the round-26 set and this set
#               at T9_COMMIT (default HEAD); its SHA-256; the image's build receipt (T9_BUILD_RECEIPT)
#   p2b         S1: the full driver's p2b (C3, hardware, release SHA vs the bundle's)
#   p3          S2: the full driver's p3 (copy the bundle and the receipt, SHA check, t3-venv)
#   p4          S2: the full driver's p4 (weights, prepare-assets --require-full-weights)
#   p5          S2: the full driver's p5 (cgroup counters, lag probe)
#   p6          start run-t9-reduced.sh and the round-26 after-t9.sh in tmux (T9_HARD_CAP_UTC required)
#   status      read-only progress (never during a preflight: F1)
#   copy        S11: wait for PACKED; copy the evidence archives and the DEV rehearsal export; SHA match against the
#               pod's sums; print the copied-file list; touch COPIED
#   mac-steps   RELEASE-OK, descriptor; verify-copy of the rehearsal export; report and diagnostics (--rehearsal, and
#               the report without the flag must refuse); host-screen (real mr-mac.sh) on the qualify report of the
#               export and of the pod evidence; the B.2 export check; the pod-side check results
#   delete-check  the three deletion conditions from the files of copy and mac-steps
# Env: T9_HOST, T9_PORT (ssh), T9_DIR (local folder of this T9), T9_KNOWN_HOSTS, T9_COMMIT, T9_BUILD_RECEIPT,
#      T9_HARD_CAP_UTC; T9_ASSET_ROOT only for the local container dry run (p6 refuses it anywhere else).
set -uo pipefail
STEP=${1:?step}
HERE=$(cd "$(dirname "$0")" && pwd)
P1=$(cd "$HERE/../../.." && pwd)                          # research/paper1-stochastic-service-queueing
SUB=docs/plans/2026-12-17-paper1-t9-v4-reduced-scripts
R26SUB=docs/plans/2026-12-16-paper1-t9-v4-r26-scripts
R26="$P1/$R26SUB"
MR="$P1/docs/plans/2026-12-05-paper1-main-rental-scripts/mr-mac.sh"   # the real script, never a copy
PY_MAC=/Users/quangtuan/Workspace/University/PhD/research/paper1-stochastic-service-queueing/.venv/bin/python
SHEET_RATE_USD_H=1.28; STORAGE_USD_H=0.03
# Round 35 A (2026-12-17). Expected = the pod steps kept from the full sheet (S1 0.1 + S2 0.3 + S3 0.1 + S4 1.12 +
# S10 0.2 + S11 0.2 = 2.02 h) + the DEV chain init -> freeze (container dry run, docs/evidence/
# t9-v4-reduced-dryrun-2026-12-17/, x 1.12) + S5r (same run, x 1.12). Hard cap = 1.5 x expected, rounded up to the
# hour; the reviewer accepts at most 6 h.
BASE_H=2.02; DEV_H=0.98; S5R_H=0.34; EXPECTED_H=3.34; CAP_H=6
KNOWN=${T9_KNOWN_HOSTS:-$HOME/.ssh/known_hosts}
RX=/workspace/rehearsal/exports/dev-rehearsal-001

if [ "$STEP" = go-check ]; then
  price=${2:?usd per hour of the day}; balance=${3:?balance usd}
  awk -v p="$price" -v b="$balance" -v s="$SHEET_RATE_USD_H" -v st="$STORAGE_USD_H" -v e="$EXPECTED_H" -v c="$CAP_H" \
      -v base="$BASE_H" -v dev="$DEV_H" -v s5r="$S5R_H" 'BEGIN {
    eff = p + st; exp_usd = e * eff; cap_usd = c * eff
    print "REDUCED T9 (round 35 A): S3, S4, DEV chain to rehearsal-check; no DEV collect, DEV-3B, top-up, FINAL, S9"
    if (p != s) printf "PRICE DIFFERS FROM THE SHEET (%.2f USD/h): restated at %.2f USD/h compute\n", s, p
    printf "price %.2f USD/h compute + %.2f storage = %.2f USD/h effective\n", p, st, eff
    printf "expected %.2f h (S1-S4, S10-S11 %.2f h + DEV init->freeze %.2f h + S5r DEV rehearsal %.2f h) x %.2f = %.2f USD; hard cap %d h x %.2f = %.2f USD\n", e, base, dev, s5r, eff, exp_usd, c, eff, cap_usd
    printf "balance needed: at least the hard cap, %.2f USD at %.2f USD/h; the go names the %d h cap\n", cap_usd, eff, c
    printf "balance %.2f USD; after the hard cap %.2f USD\n", b, b - cap_usd
    if (b < cap_usd) { print "STOP: balance below the hard cap"; exit 3 } }'
  exit $?
fi

: "${T9_DIR:?}"
case "$STEP" in
p2b|p3|p4|p5) exec bash "$R26/t9-mac.sh" "$STEP" ;;
esac

mkdir -p "$T9_DIR/pod"
ssh_pod() {
  ssh -x -a -o ClearAllForwardings=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="$KNOWN" \
    -o ConnectTimeout=20 -o ServerAliveInterval=30 -o BatchMode=yes -p "${T9_PORT:?}" -i "$HOME/.ssh/id_rsa" \
    "root@${T9_HOST:?}" "$@"
}
# the Mac copy of the rehearsal export: production verify-copy takes a REHEARSAL archive only under
# $HOME/paper1-results/rehearsal/ (guide C8R6), so the Mac steps run with a separate HOME inside T9_DIR
MH="$T9_DIR/mac-home"; RC="$MH/paper1-results/rehearsal/dev-rehearsal-001"; RR="$MH/paper1-results/rehearsal/receipts"

case "$STEP" in
bundle)
  C=${T9_COMMIT:-$(git -C "$P1" rev-parse HEAD)}
  : "${T9_BUILD_RECEIPT:?repo path of the image build receipt at T9_COMMIT (from the image build)}"
  TOP=$(git -C "$P1" rev-parse --show-toplevel)
  echo "$C" > "$T9_DIR/tests-commit.txt"
  git -C "$TOP" archive --prefix= "$C:research/paper1-stochastic-service-queueing" tests analysis configs \
    docs/plans/2026-11-17-paper1-pilot-v4-stage-c-sign-helpers.sh \
    docs/evidence/n7-persist-send-path-2026-11-28/n7_persist_on_send_path.py "$R26SUB" "$SUB" | gzip -n > "$T9_DIR/t3-tests.tgz" \
    || { echo "STOP: git archive failed"; exit 3; }
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/$T9_BUILD_RECEIPT" > "$T9_DIR/release-build-receipt.json" \
    || { echo "STOP: no build receipt at $T9_BUILD_RECEIPT"; exit 3; }
  git -C "$P1" show "$C:research/paper1-stochastic-service-queueing/environment/nvidia/release.json" | shasum -a 256 | cut -c1-64 > "$T9_DIR/release-sha256.txt"
  grep -q '^67d562f3' "$T9_DIR/release-sha256.txt" || echo "STOP: release.json at $C is not 67d562f3..."
  (cd "$T9_DIR" && shasum -a 256 t3-tests.tgz release-build-receipt.json | tee bundle.sha256)
  tar -tzf "$T9_DIR/t3-tests.tgz" | awk -F/ '{print $1}' | sort -u
  tar -tzf "$T9_DIR/t3-tests.tgz" "$SUB/" "$R26SUB/after-t9.sh"
  ;;
p6)
  : "${T9_HARD_CAP_UTC:?set T9_HARD_CAP_UTC (pod RUNNING + the go-check cap)}"
  # T9_ASSET_ROOT (asset root mounted read-only at its own path) only in the local image container, never on a pod
  ssh_pod "if [ -n '${T9_ASSET_ROOT:-}' ]; then test -e /paper1-local-runner && test -e /workspace/T9_LOCAL_DRYRUN || { echo 'STOP: T9_ASSET_ROOT only in the local image container'; exit 3; }; fi; S=/workspace/t3/$SUB; R26DIR=/workspace/t3/$R26SUB; chmod +x \$S/*.sh \$R26DIR/*.sh; sha256sum \$S/run-t9-reduced.sh \$S/t9_reduced_dev.py \$S/t9_reduced_checks.py \$R26DIR/after-t9.sh /workspace/t3/tests/t9/fake_nvidia_smi/nvidia-smi; tmux new-session -d -s t3 \"${T9_ASSET_ROOT:+T3_ASSET_ROOT=$T9_ASSET_ROOT }\$S/run-t9-reduced.sh\"; tmux new-session -d -s wrap \"\$R26DIR/after-t9.sh $T9_HARD_CAP_UTC\"; tmux ls; date -u +%FT%TZ" > "$T9_DIR/pod/p6-start.txt" 2>&1
  rc=$?; cat "$T9_DIR/pod/p6-start.txt"; [ "$rc" = 0 ] || exit 3
  ;;
status)
  ssh_pod 'EV=/workspace/t3-evidence; ls $EV; for f in started_utc s3_ended_utc s4_ended_utc s5dev_ended_utc ended_utc; do [ -f $EV/$f ] && echo "$f: $(cat $EV/$f)"; done; cat $EV/rc-* 2>/dev/null | tr "\n" " "; echo; tail -3 /workspace/r2-out/outcomes.jsonl 2>/dev/null | cut -c1-300; tail -3 $EV/after-t9.log 2>/dev/null; ls /workspace/PACKED 2>/dev/null'
  ;;
copy)
  until ssh_pod 'test -f /workspace/PACKED' 2>/dev/null; do sleep 30; done
  ssh_pod "cat /workspace/t9.sha256; cat /workspace/t3-evidence/after-t9.log; cat /workspace/t3-evidence/prompt-scan.txt; cat /workspace/t3-evidence/rc; sha256sum $RX/*" > "$T9_DIR/pod/packed.txt" 2>&1
  for f in t9-evidence.tgz t9-traces.tgz; do ssh_pod "cat /workspace/$f" > "$T9_DIR/$f" || echo "COPY FAILED $f"; done
  mkdir -p "$RC" "$RR"
  for f in nvidia-campaign-v4-dev-REHEARSAL.tar nvidia-campaign-v4-dev-REHEARSAL.SHA256SUMS; do
    ssh_pod "cat $RX/$f" > "$RC/$f" || echo "COPY FAILED $f"; done
  { (cd "$T9_DIR" && shasum -a 256 t9-evidence.tgz t9-traces.tgz | sed 's#  #  /workspace/#')
    (cd "$RC" && shasum -a 256 nvidia-campaign-v4-dev-REHEARSAL.tar nvidia-campaign-v4-dev-REHEARSAL.SHA256SUMS | sed "s#  #  $RX/#"); } \
    | tee "$T9_DIR/sha256-mac.txt"
  ok=1; while read -r line; do grep -qxF "$line" "$T9_DIR/pod/packed.txt" || ok=0; done < "$T9_DIR/sha256-mac.txt"
  [ "$(awk 'END {print NR}' "$T9_DIR/sha256-mac.txt")" = 4 ] || ok=0  # awk: macOS wc pads the count (dry run 2026-12-17)
  { echo "== copied files"; ls -l "$T9_DIR"/t9-evidence.tgz "$T9_DIR"/t9-traces.tgz "$RC"/*; } | tee "$T9_DIR/copied-files.txt"
  if [ "$ok" = 1 ]; then ssh_pod 'touch /workspace/COPIED' && echo "SHA MATCH; COPIED touched" | tee "$T9_DIR/copy-sha-match.txt"
  else echo "STOP: SHA mismatch, COPIED not touched"; fi
  ;;
mac-steps)
  O=$T9_DIR/mac-steps.txt
  cd "$P1" || exit 2
  # report and diagnostics refuse rehearsal output outside ~/paper1-results/rehearsal/ (REHEARSAL_OUTPUT_OUTSIDE_RESULTS):
  # extract and outputs under the T9 Mac HOME, as guide C8R7 ($R/extract, $R/report.json)
  R="$MH/paper1-results/rehearsal"; X="$R/extract"; E="$T9_DIR/evidence"
  C0_RELEASE=$(cat "$T9_DIR/release-sha256.txt"); N=$(PYTHONPATH=src "$PY_MAC" -c 'from paper1.nvidia_release import REQUIRED_RELEASE_SOURCE_FILES as r; print(len(r))' 2>/dev/null)
  {
  shasum -a 256 environment/nvidia/release.json | grep -q "^${C0_RELEASE} " && echo RELEASE-OK || echo "STOP: the Mac's release.json is not the rented release"
  PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands release-check --release environment/nvidia/release.json --descriptor-only --offline 2>/dev/null | grep -E "\"descriptor_verified\": true|\"verified_file_count\": $N"
  HOME="$MH" PYTHONPATH=src "$PY_MAC" -m paper1.nvidia_commands verify-copy --archive "$RC/nvidia-campaign-v4-dev-REHEARSAL.tar" --sums "$RC/nvidia-campaign-v4-dev-REHEARSAL.SHA256SUMS" --receipt-out "$RR/copy-receipt-dev-rehearsal-001.json" > "$T9_DIR/verify-copy.log" 2>&1
  echo "verify-copy dev-rehearsal-001 rc=$?"
  grep -E '^REHEARSAL archive|"state": "COPY_VERIFIED"|"rehearsal": true' "$T9_DIR/verify-copy.log"
  rm -rf "$X" "$E"; mkdir -p "$X" "$E" && tar -xf "$RC/nvidia-campaign-v4-dev-REHEARSAL.tar" -C "$X" && tar -xzf "$T9_DIR/t9-evidence.tgz" -C "$E" t3-evidence
  HOME="$MH" PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$X" --asset-root "$X/workload" --out "$R/report-noflag.json" > "$T9_DIR/report-noflag.log" 2>&1; echo "report no-flag rc=$? (must be 2)"
  HOME="$MH" PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.measurement_report_v4 --campaign-dir "$X" --asset-root "$X/workload" --out "$R/report.json" --rehearsal > "$T9_DIR/report.log" 2>&1; echo "report --rehearsal rc=$?"
  HOME="$MH" PYTHONPATH=src:. "$PY_MAC" -m analysis.preregistered.diagnostics_v4 --campaign-dir "$X" --asset-root "$X/workload" --out "$R/diagnostics.json" --rehearsal > "$T9_DIR/diagnostics.log" 2>&1; echo "diagnostics --rehearsal rc=$?"
  for src in export:"$X/qualification/qualification-report.json" pod:"$E/t3-evidence/r2/dev-qualification-report.json"; do
    HOME="$T9_DIR/hs-home" MR_DIR="$T9_DIR/hs-${src%%:*}" MR_CAMPAIGN_ID=nvidia-campaign-v4-dev bash "$MR" host-screen "${src#*:}"
    echo "host-screen ${src%%:*} rc=$?"
    "$PY_MAC" -c 'import glob,json,sys; d=json.load(open(sorted(glob.glob(sys.argv[1]+"/host-screen/*.json"))[-1])); print("host-screen", sys.argv[2], d["verdict"], "n_blocks", sorted({c["n_blocks"] for c in d["cells"]}), "report", d["report_sha256"][:12])' "$T9_DIR/hs-${src%%:*}" "${src%%:*}"
  done
  PYTHONPATH=src:. "$PY_MAC" "$HERE/t9_reduced_checks.py" export "$X" "$E/t3-evidence/r2/dev-qualification-report.json" --out "$T9_DIR/export-check.json" | tail -1
  echo "pod rc: $(tr '\n' ' ' < "$E/t3-evidence/rc")"
  tail -1 "$E/t3-evidence/r2/qualify-check.log"; tail -1 "$E/t3-evidence/r2/rehearsal-check.log"
  } 2>&1 | tee "$O"
  ;;
delete-check)
  c1=0; c2=0; c3=0
  grep -q "SHA MATCH; COPIED touched" "$T9_DIR/copy-sha-match.txt" 2>/dev/null && c1=1
  n=$(grep -c "^verify-copy " "$T9_DIR/mac-steps.txt" 2>/dev/null); ok=$(grep -c "^verify-copy .* rc=0$" "$T9_DIR/mac-steps.txt" 2>/dev/null)
  [ "${n:-0}" = 1 ] && [ "$ok" = "$n" ] && c2=1  # the one export of the reduced T9: the DEV rehearsal's
  [ -s "$T9_DIR/copied-files.txt" ] && cat "$T9_DIR/copied-files.txt" && c3=1
  echo "1 evidence bundle copied and SHA-256 matched: $c1"
  echo "2 the DEV rehearsal export passed verify-copy: $c2 ($ok of $n)"
  echo "3 list of copied files printed: $c3"
  if [ "$c1$c2$c3" = 111 ]; then echo "DELETE CONDITIONS MET"; else echo "DELETE CONDITIONS NOT MET: keep the pod (hard cap rule still applies)"; exit 3; fi
  ;;
*) echo "unknown step $STEP" >&2; exit 2 ;;
esac
