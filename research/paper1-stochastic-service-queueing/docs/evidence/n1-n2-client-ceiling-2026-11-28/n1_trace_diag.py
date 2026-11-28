import json, sys, collections, statistics
from pathlib import Path
base=Path("/Users/quangtuan/paper1-builds/t9-2j/x/t3-tmp")
cases={"chain 7B rep1":"test_full_rental_day_chain_on_0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b/rep1",
 "scen UNRESOLVED rep1":"estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b.superseded-1/rep1",
 "scen DISAGREE rep1":"estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b.superseded-2/rep1",
 "scen PROBE rep1":"estimate-scenarios0/t3/campaigns/nvidia-campaign-v4-pilot/qualification/capacity-cl/main7b/rep1",
 "inproc forced rep1":"test_forced_error_rate_is_unre0/campaigns/nvidia-campaign-v4-dev/qualification/capacity-cl/main7b/rep1"}
for name,rel in cases.items():
    p=base/rel/"evidence/admission-trace.jsonl"
    ev=[json.loads(l) for l in p.read_text().splitlines()]
    kinds=collections.Counter(e["event_kind"] for e in ev)
    ev.sort(key=lambda e:e["monotonic_ns"])
    running=0; queued=0; maxr=0; t_at={}; last=None
    q_ts={}; s_ts={}; c_ts={}
    for e in ev:
        k=e["event_kind"]; rid=e["engine_request_id"]; t=e["monotonic_ns"]
        if last is not None:
            t_at[running]=t_at.get(running,0)+(t-last)
        last=t
        if k=="QUEUED": queued+=1; q_ts[rid]=t
        elif k=="FIRST_SCHEDULED": running+=1; queued-=1; s_ts[rid]=t
        elif k in ("COMPLETED","FINISHED","ABORTED","FAILED") or k.startswith("FINISH") or k.startswith("ABORT"):
            if rid in s_ts: running-=1
            else: queued-=1
            c_ts[rid]=t
        maxr=max(maxr,running)
    tot=sum(t_at.values()) or 1
    share16=sum(v for r,v in t_at.items() if r>=16)/tot
    qs=[ (s_ts[r]-q_ts[r])/1e6 for r in s_ts if r in q_ts]
    sc=[ (c_ts[r]-s_ts[r])/1e6 for r in c_ts if r in s_ts]
    print(f"{name}: events={dict(kinds)} max_running={maxr} share_time_running>=16={share16:.3f} queue->sched ms median={statistics.median(qs) if qs else None:.1f} sched->done ms median={statistics.median(sc) if sc else None:.1f}")
print("--- running-count time shares")
for name,rel in cases.items():
    ev=sorted((json.loads(l) for l in (base/rel/"evidence/admission-trace.jsonl").read_text().splitlines()), key=lambda e:e["monotonic_ns"])
    running=0; last=None; t_at=collections.Counter(); s=set()
    for e in ev:
        t=e["monotonic_ns"]
        if last is not None: t_at[running]+=t-last
        last=t
        if e["event_kind"]=="FIRST_SCHEDULED": running+=1; s.add(e["engine_request_id"])
        elif e["event_kind"]=="COMPLETED" and e["engine_request_id"] in s: running-=1
    tot=sum(t_at.values())
    print(name, {r: round(v/tot,3) for r,v in sorted(t_at.items()) if v/tot>0.005})
print("--- client turnaround: each COMPLETED to the next QUEUED (ms)")
for name,rel in cases.items():
    ev=sorted((json.loads(l) for l in (base/rel/"evidence/admission-trace.jsonl").read_text().splitlines()), key=lambda e:e["monotonic_ns"])
    comp=[e["monotonic_ns"] for e in ev if e["event_kind"]=="COMPLETED"]
    que=[e["monotonic_ns"] for e in ev if e["event_kind"]=="QUEUED"]
    import bisect
    gaps=[]
    for c in comp:
        i=bisect.bisect_right(que,c)
        if i<len(que): gaps.append((que[i]-c)/1e6)
    gaps.sort()
    q=lambda f: gaps[int(f*(len(gaps)-1))]
    print(f"{name}: n={len(gaps)} median={q(.5):.1f} p90={q(.9):.1f} p99={q(.99):.1f}")
