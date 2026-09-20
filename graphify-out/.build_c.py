import json,re
from pathlib import Path
root=Path.cwd(); records=json.loads(Path('graphify-out/.texts_c.json').read_text()); coverage=[]
def norm(s):return re.sub('[^a-z0-9]','_',s.lower())
class Graph:
 def __init__(self):self.nodes=[];self.edges=[];self.by={}
 def node(self,f,label,loc,typ='concept',**kw):
  i=norm(str(Path(f).relative_to(root).with_suffix('')))+'_'+norm(label)
  if i not in self.by:
   n=dict(id=i,label=label,file_type=typ,source_file=f,source_location=loc,source_url=None,captured_at=None,author=None,contributor=None,**kw);self.nodes.append(n);self.by[i]=n
  return i
 def edge(self,a,b,f,loc,rel='references',inf=False):self.edges.append(dict(source=a,target=b,relation=rel,confidence='INFERRED' if inf else 'EXTRACTED',confidence_score=.85 if inf else 1.,source_file=f,source_location=loc,weight=1.))
 def doc(self,f,label,concepts,loc,**kw):
  a=self.node(f,label,loc,'paper' if f.endswith('.pdf') else 'document',**kw)
  for c in concepts:self.edge(a,self.node(f,c,loc),f,loc)
  return a
 def save(self,n):
  assert len(self.by)==len(self.nodes)
  assert all(e['source'] in self.by and e['target'] in self.by for e in self.edges)
  Path(f'graphify-out/.graphify_chunk_{n:02}.json').write_text(json.dumps(dict(nodes=self.nodes,edges=self.edges,hyperedges=[],input_tokens=0,output_tokens=0),ensure_ascii=False,indent=2))
g=Graph()
papers={
'043':('Stationary M/M/1 distribution with stopping arrival intensity',['Markov arrival intensity','Random environment','Gambler ruin','Discrete Dirichlet problem','Initial state dependent stationary distribution']),
'044':('Multichannel queueing systems in random environments',['Heterogeneous servers','Regenerative arrivals','System failure and reconstruction','Necessary and sufficient ergodicity condition']),
'045':('Queue optimization with an identical standby server',['Waiting time controlled standby server','Waiting cost','Depreciation cost']),
'046':('Retrial queues with returning requests in semi-Markov environments',['Semi-Markov environment','Retrial orbit','Returning requests','Asymptotic analysis','Diffusion approximation']),
'047':('Negative binomial approximation for state-dependent MAP queues',['State-dependent MAP arrivals','Infinite server queue','Negative binomial approximation','Moment matching','Simulation validation']),
'049':('Cyclic control of conflicting flows',['Controlled Markov reward chain','Dynamic state durations','Conflicting arrival flows','Long-run holding cost']),
'053':('Two-phase queue with unreliable servers',['Finite intermediate buffer','Random environment','Ergodicity condition','Exponential traffic coefficient asymptotics']),
'055':('Stable operating time of unstable multiple-access networks',['Retrial source','Random environment','Global process approximation','Mean stable operating time']),
'066':('Unstable multiple-access networks with semi-Markov retrials',['Semi-Markov environment','Retrial source','Asymptotic mean','Global process approximation']),
'070':('Queue with nonpreemptive priority discipline',['Nonpreemptive priority']),
'073':('Two-phase unreliable queue under heavy traffic',['Finite intermediate buffer','Synchronous failure and recovery','Ergodicity condition','Heavy traffic']),
'074':('Heterogeneous queue with Markov renewal arrivals',['Markov renewal arrivals','Arrival-state dependent exponential service','Infinite server queue','Gaussian approximation']),
'075':('Multi-arrival heterogeneous resource queue in Markov environment',['MMPP arrivals','Random resource volume','Infinite server queue','Two-dimensional Gaussian approximation']),
'085':('Selective state probability functions for Markov processes',['Transition intensity matrix','Input-output operators','Stationary regime onset','Erlang pseudo-states','Repair intensity'])}
ids={}
for r in records:
 f=r['file'];p=Path(f)
 if p.name.startswith('CYB-'):
  k=p.stem[4:];label,cs=papers[k];ids[k]=g.doc(f,label,cs,'PDF page 1')
  coverage.append(dict(source_file=f,status='partial',pages_total=r['pages'],coverage='PDF page 1 abstract and introduction only; body and bibliography not exhaustively analyzed' if k!='070' else 'PDF page 1 title only; body text encoding corrupt; visual recovery pending'))
 elif 'texts' in r:
  label='LLM inference stochastic performance and reliability survey '+('2026-09-14' if p.name=='main.pdf' else '2026-09-09')
  g.doc(f,label,['Systematic scoping review','Token-dependent service time','Continuous batching','KV-cache constraints','State-conditioned performability','Bounded workflow composition','Conditional service distribution predictive validation'],'PDF pages 1-2',rationale='Analytical transfer requires explicit measurement boundaries, arrivals, batching, resource states and dependence; gaps are bounded by documented search.')
  coverage.append(dict(source_file=f,status='partial',pages_total=r['pages'],coverage='PDF pages 1-2 abstracts and start of contents only'))
 else:
  choices={
 'journal/README.md':('Provisional CRM journal target',['Computer Research and Modeling','Mathematical modeling scope','Russian and English metadata','Supervisor journal confirmation','Author-year conversion deferred']),
 'crm-presubmission-inquiry-ru.md':('CRM presubmission inquiry draft',['Computer Research and Modeling','PRISMA-ScR','Review scope and length inquiry']),
 'supervisor-package-draft/README.md':('Supervisor discussion package 2026-09-09',['Working survey draft','Supervisor summary','Research gaps and questions','Remaining database coverage limitations']),
 'gaps-and-questions-ru.md':('Bounded research gaps for three papers',['Conditional service distribution predictive validation','State-conditioned performability','Bounded workflow composition','Continuous batching','Dependence sensitivity analysis']),
 'remaining-limitations.md':('Supervisor package limitations 2026-09-09',['IEEE ACM Web of Science export gaps','85 CyberLeninka pending candidates','Eight failed search routes','Evidence grading is not formal risk of bias']),
 'summary-ru.md':('Supervisor survey summary 2026-09-09',['Systematic scoping review','Conditional service distribution predictive validation','State-conditioned performability','Bounded workflow composition','Zotero BibLaTeX CSV traceability'])}
  label,cs=next(v for k,v in choices.items() if f.endswith(k));g.doc(f,label,cs,'Full document');coverage.append(dict(source_file=f,status='complete',coverage='Full markdown document'))
for a,b in [('043','044'),('046','066'),('055','066'),('053','073'),('074','075')]:g.edge(ids[a],ids[b],g.by[ids[a]]['source_file'],'PDF page 1 abstracts','semantically_similar_to',True)
g.save(6)
# Chunk 7: explicitly extract planned architecture, not implemented code.
g=Graph();fs=Path('graphify-out/.task_7.txt').read_text().split('Files (chunk 7 of 7):\n')[1].split('\n\nRules:')[0].splitlines()
f=fs[0];a=g.doc(f,'Systematic scoping review protocol',['RQ1 service process','RQ2 queueing and batching','RQ3 degradation and recovery','RQ4 workflow composition','SO1 evidence validation and gaps','PRISMA-ScR','Core LLM layer since 2022','Foundational methods layer','Zotero','Claim ledger','Literature matrix','Human screening decisions','Evidence grades A B C U'],'Sections 1-14',rationale='AI summaries are not evidence; verified claims require original sources, and novelty claims require full text and contradictory searches.')
f=fs[1];g.doc(f,'Generated LaTeX tables',['Literature matrix','Reproducible table generation'],'Lines 1-3',rationale='Avoid maintaining identical data manually in both CSV and LaTeX.')
f=fs[2];readme=g.doc(f,'Paper 1 project',['Approved research design','Unfrozen experimental protocol','Immutable raw measurements','Script-reproduced results','Survey as prior-art resource'],'Lines 1-58',rationale='README reports implementation and experiments not started; planned scientific claims are not established results.')
f=fs[4];design=g.doc(f,'Approved Paper 1 research design',['Conditional service-time distribution','Oracle model','Online model','Output-length leakage prevention','M/G/1 analytical baseline','FCFS discrete-event simulation','Measured continuous-batching reference','Model A request-level distribution','Model B iteration-level model','Model C phase-state model','MLX-LM Mac pilot','vLLM NVIDIA main experiments','Open-loop Poisson arrivals','Bursty held-out arrivals','External validation','Server latency W plus S','Deadline completion probability','LogNormal Gamma Weibull candidates','Run-level data splits','CRPS and calibration','p95 p99 tail error','Predeclared escalation gates','Immutable data manifests'],'Sections 1-23',rationale='Escalate model complexity only when repeated held-out inadequacy is supported by residual diagnostics; M/G/1 is a baseline, not a faithful continuous-batching model.')
g.edge(readme,design,fs[2],'Authoritative documents')
f=fs[3];plan=g.doc(f,'WP0 WP1 implementation plan',['Frozen protocol contract','Normalized request run iteration records','Pydantic validation','PyArrow schemas','Clock-safe latency derivation','SHA-256 immutable run bundles','Deterministic Poisson schedules','OpenAI-compatible streaming backend','vLLM telemetry qualification','Open-loop asynchronous runner','Atomic Parquet storage','E0 instrumentation qualification','WP0 WP1 readiness validator','PILOT_ONLY','QUALIFIED_MAIN'],'Goal, Architecture, Global Constraints; Tasks 1-12 and Acceptance Criteria',rationale='This document is a future implementation plan; qualified server metrics are required before scientific main-platform experiments.')
g.edge(plan,design,f,'Spec reference')
# Map explicit planned interfaces and dependencies without claiming existing code.
locs={'Frozen protocol contract':'Task 2','Normalized request run iteration records':'Task 3','PyArrow schemas':'Task 3','Clock-safe latency derivation':'Task 4','SHA-256 immutable run bundles':'Task 5','Deterministic Poisson schedules':'Task 6','OpenAI-compatible streaming backend':'Task 7','vLLM telemetry qualification':'Task 8','Open-loop asynchronous runner':'Task 9','Atomic Parquet storage':'Task 10','E0 instrumentation qualification':'Task 11','WP0 WP1 readiness validator':'Task 12'}
for source,targets in {
 'Clock-safe latency derivation':['Normalized request run iteration records'],
 'OpenAI-compatible streaming backend':['Deterministic Poisson schedules'],
 'vLLM telemetry qualification':['OpenAI-compatible streaming backend'],
 'Open-loop asynchronous runner':['Deterministic Poisson schedules','OpenAI-compatible streaming backend','vLLM telemetry qualification','Clock-safe latency derivation'],
 'Atomic Parquet storage':['Normalized request run iteration records','PyArrow schemas','SHA-256 immutable run bundles'],
 'E0 instrumentation qualification':['Frozen protocol contract','Open-loop asynchronous runner','Atomic Parquet storage','vLLM telemetry qualification'],
 'WP0 WP1 readiness validator':['E0 instrumentation qualification','Frozen protocol contract','Atomic Parquet storage']}.items():
 for target in targets:g.edge(g.node(f,source,locs[source]),g.node(f,target,locs[target]),f,locs[source],'references')
g.save(7)
for f in fs:
 if '/plans/' in f:coverage.append(dict(source_file=f,status='partial',coverage='Lines 1-116; task headings and interface declarations for Tasks 2-12; acceptance criteria lines 986-1013. Embedded detailed implementation/test bodies not exhaustively analyzed.'))
 else:coverage.append(dict(source_file=f,status='complete',coverage='Full markdown content reviewed; extraction summarizes major scientific concepts and decisions.'))
Path('graphify-out/.coverage_c.json').write_text(json.dumps(coverage,ensure_ascii=False,indent=2))
print('Saved chunks 6 and 7; coverage entries',len(coverage))
