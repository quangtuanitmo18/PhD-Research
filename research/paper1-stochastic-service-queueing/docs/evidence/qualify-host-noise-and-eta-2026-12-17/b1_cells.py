import json,math,statistics as st,sys
S=sys.argv[1]
for d in ("p2","r1"):
    r=json.load(open(f"{S}/{d}/qualification/qualification-report.json"))
    print("=====",d,r['status'],r['reasons'][:3])
    cells={}
    for m in r['measurements']:
        cells.setdefault((m['model_id'],m['regime_id']),{}).setdefault(m['condition'],{})[m['block_index']]=m
    for k,c in sorted(cells.items()):
        out=[]
        for met in ("measured_makespan_ms","mean_client_latency_ms"):
            row={}
            for cond in "ABC": row[cond]=[c[cond][i][met] for i in range(6)]
            lr=[math.log(row['B'][i]/row['A'][i]) for i in range(6)]
            lc=[math.log(row['C'][i]/row['B'][i]) for i in range(6)]
            print(k,met[:12],"sd log(B/A)=%.4f mean=%.4f | sd log(C/B)=%.4f"%(st.stdev(lr),st.mean(lr),st.stdev(lc)))
            if k==("external3b","burst4") or met.startswith("measured_m") and k[1]=="burst4":
                for cond in "ABC": print("   ",cond,[round(x/ (1000 if 'makespan' in met else 1),3) for x in row[cond]])
