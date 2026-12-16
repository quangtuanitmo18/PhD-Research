import json,sys,statistics as st,math
S=sys.argv[1]
for d in ("p2","r1"):
    r=json.load(open(f"{S}/{d}/qualification/qualification-report.json"))
    g={}
    for m in r['measurements']: g[(m['model_id'],m['regime_id'],m['block_index'],m['condition'])]=m
    print("==",d)
    for mod in ("main7b","external3b"):
        for reg in ("burst4","burst32"):
            a=g[(mod,reg,1,"B")]['measured_makespan_ms']/1000; b=g[(mod,reg,2,"B")]['measured_makespan_ms']/1000
            print(mod,reg,"same-server B(blk1)=%.3f B(blk2)=%.3f ratio=%.4f"%(a,b,b/a))
