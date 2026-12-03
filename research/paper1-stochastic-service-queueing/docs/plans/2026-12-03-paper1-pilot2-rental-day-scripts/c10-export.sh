#!/bin/bash
# C10 [Pod] O11 stop-owned and export (GUIDE C10). Present. Records archive_sha256 and the export size.
#   c10-export.sh [<destination name>]   default ${PAPER1_CAMPAIGN_ID}-export-001; the no-go branch of C8R9 uses
#                                        ${PAPER1_CAMPAIGN_ID}-frozen-001 (GUIDE C11)
# Export refuses while a run is STARTED: follow the C11 tree (c11-error.sh). Never edit the ledger.
source "$(dirname "$0")/p2-lib.sh"
p2_start c10-export
p2_session
NAME=${1:-${PAPER1_CAMPAIGN_ID}-export-001}
DEST="/workspace/exports/${NAME}"
[ ! -e "$DEST" ] || p2_stop "$DEST exists: use the next number (-002)"
p2_run paper1ctl stop-owned --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}"; echo "stop-owned rc=$?"
p2_run paper1ctl export --campaign "${PAPER1_CAMPAIGN_ID}" --root "${PAPER1_REMOTE_CAMPAIGN_ROOT}" --destination "$DEST" > "$P2_LOGS/c10-export.json"; rc=$?
cat "$P2_LOGS/c10-export.json"; echo "export rc=$rc"
[ "$rc" = 0 ] || p2_stop "export rc=$rc: 'still marked STARTED' or 'COLLECTING' -> C11 tree; 'unconfirmed stop' -> c11-error.sh resolve; paste this log"
grep -o '"archive_sha256": "[0-9a-f]*"' "$P2_LOGS/c10-export.json"
du -sh "$DEST"; ls -l "$DEST"
p2_ok "export rc 0 at $DEST; on the Mac check df -h (> 3 x the export size) before C12"
