import pickle, collections, statistics as st, json, math
from common import *
D=pickle.load(open('rows.pkl','rb')); rows=D['rows']
nat=[r for r in rows if r['generation_mode']=='NATURAL_EOS']
md=[]
def scv(v):
    if len(v)<2: return None
    m=sum(v)/len(v); var=sum((x-m)**2 for x in v)/(len(v)-1)
    return var/m**2
def f(x,d=3): return 'n/a' if x is None else f'{x:.{d}f}'
# table 1: counts
md.append('| model | split | stage set | mark (max_tokens) | n | n capped (actual==max) | n natural (actual<max) | finish=length | finish=stop | other/None | disagreements | actual>max |')
md.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
groups=collections.defaultdict(list)
for r in nat: groups[(r['model_id'],r['split'],r['l_bin'],r['output_tokens_max'])].append(r)
def line(label,rs):
    mx=rs[0]['output_tokens_max'] if len({r['output_tokens_max'] for r in rs})==1 else 'all'
    cap=sum(1 for r in rs if r['output_tokens_actual']==r['output_tokens_max'])
    nat_=sum(1 for r in rs if r['output_tokens_actual']<r['output_tokens_max'])
    over=sum(1 for r in rs if r['output_tokens_actual']>r['output_tokens_max'])
    fr=collections.Counter(r['finish_reason'] for r in rs)
    dis=sum(1 for r in rs if (r['finish_reason']=='length' and r['output_tokens_actual']<r['output_tokens_max']) or (r['finish_reason']=='stop' and r['output_tokens_actual']>=r['output_tokens_max']))
    oth=sum(v for k,v in fr.items() if k not in('length','stop'))
    return f"| {label} | {len(rs)} | {cap} | {nat_} | {fr.get('length',0)} | {fr.get('stop',0)} | {oth} | {dis} | {over} |", dict(n=len(rs),cap=cap,nat=nat_,length=fr.get('length',0),stop=fr.get('stop',0),dis=dis)
res={}
for model in ('main7b','external3b'):
    for split in ('TRAIN','SELECTION'):
        rs_all=[r for r in nat if r['model_id']==model and r['split']==split]
        if not rs_all: continue
        stages=sorted({r['stage'] for r in rs_all})
        for mark,mt in ((64,32),(256,128),(1024,256),(4096,512)):
            rs=[r for r in rs_all if r['l_bin']==mark]
            l,d=line(f"{model} | {split} | {','.join(stages)} | {mark} ({mt})",rs); md.append(l); res[f'{model}/{split}/{mark}']=d
        l,d=line(f"{model} | {split} | {','.join(stages)} | ALL marks",rs_all); md.append(l); res[f'{model}/{split}/ALL']=d
for model in ('main7b','external3b'):
    rs=[r for r in nat if r['model_id']==model]
    l,d=line(f"{model} | TRAIN+SELECTION | all | ALL",rs); md.append(l)
rs=nat
l,d=line("both | both | all | ALL",rs); md.append(l)
open('d1_counts.md','w').write('\n'.join(md))
# stop with actual==max? and length with actual<max
print('stop & actual==max', sum(1 for r in nat if r['finish_reason']=='stop' and r['output_tokens_actual']==r['output_tokens_max']))
print('length & actual<max', sum(1 for r in nat if r['finish_reason']=='length' and r['output_tokens_actual']<r['output_tokens_max']))
print('finish none', sum(1 for r in nat if r['finish_reason'] is None))
print('\n'.join(md))
# per-run share capped
byrun=collections.defaultdict(list)
for r in nat: byrun[r['run_id']].append(r)
md2=['| run | split | n | capped | share capped |','|---|---|---|---|---|']
for k,v in sorted(byrun.items()):
    c=sum(1 for r in v if r['output_tokens_actual']==r['output_tokens_max'])
    md2.append(f"| {short(k)} | {v[0]['split']} | {len(v)} | {c} | {c/len(v):.3f} |")
open('d1_byrun.md','w').write('\n'.join(md2)); print('\n'.join(md2))
# natural-stop output length distribution
ns=[r for r in nat if r['output_tokens_actual']<r['output_tokens_max']]
for mark in (64,256,1024,4096):
    v=[r['output_tokens_actual']/r['output_tokens_max'] for r in ns if r['l_bin']==mark]
    print(mark,len(v), 'median frac of cap among natural stops', st.median(v) if v else None)
