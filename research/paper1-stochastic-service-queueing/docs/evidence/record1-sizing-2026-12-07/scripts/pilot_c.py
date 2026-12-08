import json,collections,sys
rows=json.load(open(sys.argv[1]))
runs=collections.defaultdict(list)
for x in rows: runs[x["run_id"]].append(x)
for rid,rs in sorted(runs.items()):
    st=collections.Counter((x["status"],x["gm"]) for x in rs)
    nat=[x for x in rs if x["status"]=="COMPLETED" and x["gm"]=="NATURAL_EOS"]
    c=collections.Counter(x["c"] for x in nat)
    first=min(rs,key=lambda x:x["att"] if x["att"] is not None else 0)
    print(rid, len(rs), dict(st))
    print("   c:",dict(sorted(c.items(), key=lambda kv:(kv[0] is None, kv[0] or 0))), " first att c:", first["c"], first["status"])
