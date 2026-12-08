import json,sys,collections,glob,os
P=sys.argv[1]
led=json.load(open(P+"/manifest/campaign-ledger.json"))
r0=next(iter(led["runs"].values())); print("ledger run keys:", list(r0)[:20])
tot=collections.Counter(); nat_att=0; nat_comp=0; cap=0; nat_rows=0
for rid in sorted(os.listdir(P+"/runs")):
    obs=json.load(open(f"{P}/runs/{rid}/observations.json"))
    o=obs if isinstance(obs,list) else obs.get("observations",obs)
    if isinstance(o,dict): o=o.get("rows") or list(o.values())
    c=collections.Counter(); capn=0; n=0
    for x in o:
        n+=1
        c[(x.get("completed"),x.get("timed_out"),x.get("http_error"),x.get("request_status"))]+=1
        if x.get("output_tokens_actual") is not None and x.get("output_tokens_max") is not None and x.get("output_tokens_actual")>=x.get("output_tokens_max"): capn+=1
    st=led["runs"][rid]
    print(rid.replace("nvidia-campaign-v4-pilot-",""), st.get("status"), st.get("reason"), "n_obs",n, dict(c), "cap_hits",capn)
    if "NATURAL" in rid: nat_att+=n; nat_comp+=sum(v for k,v in c.items() if k[0]); cap+=capn
print("NATURAL_EOS attempts",nat_att,"completed",nat_comp,"cap hits",cap, "cap share", cap/nat_att)
