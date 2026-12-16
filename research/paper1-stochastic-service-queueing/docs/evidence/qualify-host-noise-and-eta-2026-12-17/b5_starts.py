import os,sys,datetime
d=os.path.expanduser("~/paper1-results/nvidia-campaign-v4-pilot-pilot2/analysis-extract-001/logs/vllm")
rows=[]
for n in os.listdir(d):
    p=n[:-4].split('-')
    if len(p)<4: print("skip",n,file=sys.stderr); continue
    rows.append((p[2],p[0],p[1]))
rows.sort(); prev=None
for t,m,c in rows:
    dt=datetime.datetime.strptime(t,'%Y%m%dT%H%M%SZ')
    print(dt.strftime('%m-%d %H:%M:%S'),m,c,'gap_s',int((dt-prev).total_seconds()) if prev else 0); prev=dt
