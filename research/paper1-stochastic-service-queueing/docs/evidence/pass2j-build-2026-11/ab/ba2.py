import json
from pathlib import Path
from paper1.nvidia_qualification import qualification_report_from_dict, overhead_bounds_diagnostics
out=[]
for im, d in (("2i","/Users/quangtuan/paper1-builds/pass2i-2026-11-27/ab-ws"),("2j","/Users/quangtuan/paper1-builds/pass2j-2026-11-27/chain-ws")):
    for r in (1,2,3):
        p=Path(d)/f"ab-{im}-r{r}/test_production_qualify_on_the0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/qualification-report.json"
        rep=qualification_report_from_dict(json.loads(p.read_text()))
        for e in overhead_bounds_diagnostics(rep.measurements):
            if e["model_id"]=="external3b" and e["regime_id"]=="burst4":
                ba=e["ba_latency"]; bm=e["ba_makespan"]; cb=e["cb_latency"]
                out.append((im,r,round(ba["lower"],4),round(ba["upper"],4),round(bm["lower"],4),round(bm["upper"],4),round(cb["upper"],4)))
        worst=max((max(abs(1-e["ba_latency"]["lower"]),abs(e["ba_latency"]["upper"]-1)),e["model_id"]+"/"+e["regime_id"]) for e in overhead_bounds_diagnostics(rep.measurements) if e.get("complete"))
        out.append((im,r,"widest B/A latency deviation",round(worst[0],4),worst[1]))
for x in out: print(x)
