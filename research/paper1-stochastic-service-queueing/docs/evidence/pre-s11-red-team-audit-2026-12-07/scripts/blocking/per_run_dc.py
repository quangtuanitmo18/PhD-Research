"""Read-only: per-run D_c, tau_c and wall times of pilot-2 runs via the existing v4 readers.
PILOT_ONLY numbers; TRAIN and SELECTION runs only (pilot 2 has no FINAL)."""
import json, sys
from pathlib import Path
from analysis.preregistered.raw_bundle_fields_v4 import read_run
from analysis.preregistered.diagnostics_v4 import run_window
from analysis.main.service_rate import occupancy_counts
P = Path('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001')
ledger = json.loads((P/'manifest/campaign-ledger.json').read_text())['runs']
out = []
for rid, meta in sorted(ledger.items()):
    if meta.get('split') not in ('TRAIN', 'SELECTION'):
        continue
    raw = read_run(P, rid, expected_bundle_sha256=meta['bundle_sha256'])
    b = json.loads((P/'raw'/rid/'bundle.json').read_text())
    we = b.get('warmup_evidence') or {}
    row = dict(run=rid.replace('nvidia-campaign-v4-pilot-', ''), split=meta['split'], completed=raw.completed,
               requests=raw.requests, run_s=raw.run_seconds, warm_s=we.get('elapsed_s'),
               max_in_flight=b['outcome'].get('max_in_flight_observed'))
    if raw.trace_events:
        cnt = occupancy_counts(raw.trace_events, run_window(raw), 16, initial_running_ids=raw.initial_running_ids)
        D = {c: cnt[c][0] for c in range(1, 17)}; T = {c: cnt[c][1] for c in range(1, 17)}
        tot = sum(D.values())
        row.update(D16=D[16], D15=D[15], D14=D[14], tau16=round(T[16], 1), Dtot=tot,
                   share16=round(D[16]/tot, 4) if tot else None,
                   tshare16=round(T[16]/sum(T.values()), 4) if sum(T.values()) else None,
                   mu16=round(D[16]/T[16], 4) if T[16] > 0 else None)
    out.append(row)
json.dump(out, open(sys.argv[1], 'w'), indent=1)
for r in out:
    print({k: (round(v, 1) if isinstance(v, float) else v) for k, v in r.items()})
