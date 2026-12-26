import json, sys, re
from pathlib import Path
rows=[]
for im, d in (("2i","/Users/quangtuan/paper1-builds/pass2i-2026-11-27/ab-ws"),("2j","/Users/quangtuan/paper1-builds/pass2j-2026-11-27/chain-ws")):
    for r in (1,2,3):
        t=Path(d)/f"ab-{im}-r{r}/test_production_qualify_on_the0/t3"
        rec=t/"record"
        launched={int(p.stem.split("-")[1]) for p in rec.glob("launch-*.json")}
        ev=[json.loads(l) for l in (rec/"server-events.jsonl").read_text().splitlines()] if (rec/"server-events.jsonl").exists() else []
        sig={e["pid"] for e in ev if e["event"].startswith("signal_")}
        fin={e["pid"] for e in ev if e["event"]=="finally_end"}
        stale=sorted(p.name for p in rec.glob("server-*.pid"))
        log=(Path(d)/f"ab-{im}-r{r}.log").read_text()
        q=(t/"logs"/"qualify.log").read_text() if (t/"logs"/"qualify.log").exists() else ""
        b4=re.findall(r"external3b/burst4: C/B upper latency ([0-9.]+) makespan ([0-9.]+); B/A latency \[([0-9.]+), ([0-9.]+)\]",q)
        rows.append((im,r,"passed" if "1 passed" in log else "failed",len(launched),len(sig),len(fin),len(launched-fin),stale,re.findall(r"qualify failed: \S+",q),b4))
for x in rows: print(x)
